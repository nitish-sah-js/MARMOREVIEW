"""Room scan: labelled + measured room -> editable surfaces with installer grid origins."""
import cv2
import numpy as np
import pytest

from app import storage
from app.pipeline import geometry, layout, render, scan
from app.pipeline.labels import WALL
from app.pipeline.texture import build_texture

from . import synthetic as syn
from .synthetic import Scene

COUNTER = (-1500.0, 1500.0, 2600.0, 3200.0, 500.0)
SIDE_X = -2000.0


@pytest.fixture(scope="module")
def room():
    s = Scene(yaw_deg=30, side_wall_x=SIDE_X, counter=COUNTER,
              obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0))
    return s, scan.scan_room(s.image, s.labels, s.geometry(stride=4), s.f)


def test_scan_room_scene(room):
    s, result = room
    assert result.status == "ok"
    by_id = {x.id: x for x in result.surfaces}
    assert {"floor", "wall-1", "wall-2", "counter-1"} <= set(by_id)
    assert "ceiling" not in by_id
    assert by_id["floor"].label == "Floor" and by_id["floor"].kind == "floor"
    assert by_id["wall-1"].label == "Wall 1" and by_id["wall-2"].label == "Wall 2"
    assert by_id["counter-1"].label == "Countertop 1" and by_id["counter-1"].kind == "countertop"
    assert "counter-1-edge" in by_id  # the counter's front faces the camera
    assert by_id["counter-1-edge"].kind == "counter_edge"
    h, w = s.labels.shape
    for x in result.surfaces:
        # a countertop's edge is a slab 40 mm thick: a few pixels wide in the photo
        min_edge = geometry.MIN_EDGE_QUAD_PX if x.kind == "counter_edge" else geometry.MIN_QUAD_EDGE_PX
        assert geometry.quad_is_valid(x.plane.quad, min_edge), x.id
        q = x.plane.quad
        assert (q >= 0).all() and (q[:, 0] <= w).all() and (q[:, 1] <= h).all(), x.id
        assert x.alpha.dtype == np.float32 and x.alpha.shape == (h, w)
        assert x.alpha.max() > 0.5
        assert len(x.offset_mm) == 2
    # Wall 1 is the side wall on the left.
    assert by_id["wall-1"].alpha.nonzero()[1].mean() < by_id["wall-2"].alpha.nonzero()[1].mean()


def test_scan_unavailable_inputs():
    s = Scene()
    assert scan.scan_room(s.image, None, s.geometry(), s.f).status == "unavailable"
    assert scan.scan_room(s.image, s.labels, None, s.f).status == "unavailable"


def _seam_x(s: Scene, y: float) -> float:
    """Image x of the left wall / back wall corner line at image row y (ground truth)."""
    pts = []
    for yr in (-500.0, 1400.0):
        q = s.K @ s.R @ np.array([SIDE_X, yr, 5000.0])
        pts.append(q[:2] / q[2])
    (x0, y0), (x1, y1) = pts
    return x0 + (y - y0) * (x1 - x0) / (y1 - y0)


def _plain_texture(tile_mm=450.0, grout_mm=20.0):
    slab = np.full((450, 450, 3), 220, np.uint8)
    return build_texture(slab, tile_mm, tile_mm, "straight", grout_mm, (20, 20, 20))


@pytest.mark.parametrize("wall_id", ["wall-1", "wall-2"])
def test_offset_puts_joint_on_corner(room, wall_id):
    s, result = room
    surf = next(x for x in result.surfaces if x.id == wall_id)
    tex = _plain_texture()
    h, w = s.labels.shape
    out, valid, _ = render.sample_plane(surf.plane, tex, (h, w), (0, 0, w, h), 0.0, surf.offset_mm)
    grey = out.mean(-1)
    # Rows where both walls are visible next to the corner.
    both = (s.labels == WALL)
    checked = 0
    for y in range(5, 180, 10):
        xs = _seam_x(s, y)
        x0 = int(round(xs))
        if not (40 <= x0 < w - 40 and both[y, x0 - 10] and both[y, x0 + 10]):
            continue
        window = np.arange(x0 - 15, x0 + 16)
        assert valid[y, window].all()
        if np.median(grey[y, window]) < 120:
            continue  # on a horizontal joint
        # Centre of the joint: darkness-weighted mean around the darkest pixel.
        k = int(np.argmin(grey[y, window]))
        near = window[max(0, k - 3): k + 4]
        dark = grey[y, window].max() - grey[y, near]
        xm = float((near * dark).sum() / dark.sum())
        assert abs(xm - xs) <= 1.0, (wall_id, y, xm, xs)
        checked += 1
    assert checked >= 3


def test_floor_grid_starts_at_corner_along_wall(room):
    s, result = room
    by_id = {x.id: x for x in result.surfaces}
    floor = by_id["floor"]
    # The largest wall is the side wall (x = SIDE_X); its base line runs along room z.
    assert by_id["wall-1"].alpha.sum() > by_id["wall-2"].alpha.sum()

    def px(H, uv):
        q = H @ [uv[0], uv[1], 1.0]
        return q[:2] / q[2]

    def truth(X):
        q = s.K @ s.R @ np.asarray(X, float)
        return q[:2] / q[2]

    H = floor.plane.homography()
    du, dv = floor.offset_mm
    corner = truth([SIDE_X, s.cam_h, 5000.0])
    assert np.linalg.norm(px(H, (du, dv)) - corner) < 1.0
    # Rows run along the base line: the grid's u axis from the corner stays on it.
    a, b = corner, truth([SIDE_X, s.cam_h, 3000.0])
    n = np.array([b[1] - a[1], a[0] - b[0]]) / np.linalg.norm(b - a)
    for step in (-800.0, -400.0, 400.0, 800.0):
        assert abs((px(H, (du + step, dv)) - a) @ n) < 1.0


def test_render_offset_default_unchanged():
    img, mask = syn.make_room()
    plane = geometry.Plane(np.array([[300.0, 420], [700, 420], [820, 700], [180, 700]]), 2000.0, 2500.0)
    tex = build_texture(syn.make_marble(), 600, 600, "straight", 3.0, (200, 200, 200))
    base = render.render_surface(img, mask, plane, tex, "polished")
    assert np.array_equal(base, render.render_surface(img, mask, plane, tex, "polished", 0.0, (0.0, 0.0)))
    # Shifting by exactly one texture period (4 slabs, each with its own flip / gain)
    # along u lands on the same pattern.
    pitch = tex.image.shape[1] / tex.px_per_mm
    shifted = render.render_surface(img, mask, plane, tex, "polished", 0.0, (pitch, 0.0))
    assert np.abs(shifted.astype(int) - base.astype(int)).max() <= 1
    # ...and a fraction of it does not.
    other = render.render_surface(img, mask, plane, tex, "polished", 0.0, (pitch / 3, 0.0))
    assert np.abs(other.astype(int) - base.astype(int)).max() > 10


@pytest.mark.parametrize("bad", ["off_screen", "twisted"])
def test_unusable_quad_is_dropped(monkeypatch, bad):
    """A plane whose quad /api/render would reject (off screen, or invalid after the
    shrink loop gives up) is not listed; the remaining walls are renumbered."""
    s = Scene(yaw_deg=30, side_wall_x=SIDE_X)
    original = scan.plane_from_fit
    calls = {"wall": 0}

    def fake(image, mask, surface, f, normal, distance, **kw):
        plane = original(image, mask, surface, f, normal, distance, **kw)
        if surface == "wall":
            calls["wall"] += 1
            if calls["wall"] == 1 and plane is not None:  # the left (side) wall
                q = plane.quad.copy()
                q = q - [5000.0, 0] if bad == "off_screen" else q[[0, 2, 1, 3]]
                plane = geometry.Plane(q, plane.width_mm, plane.height_mm, plane.source, plane.focal_px)
        return plane

    monkeypatch.setattr(scan, "plane_from_fit", fake)
    result = scan.scan_room(s.image, s.labels, s.geometry(stride=4), s.f)
    walls = [x for x in result.surfaces if x.kind == "wall"]
    assert [x.id for x in walls] == ["wall-1"] and walls[0].label == "Wall 1"
    # The survivor is the back wall (right of the dropped side wall).
    assert walls[0].alpha.nonzero()[1].mean() > s.w / 2
    for x in result.surfaces:
        assert geometry.quad_is_valid(x.plane.quad)


def test_save_load_roundtrip(room, tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "ROOT", tmp_path)
    _, result = room
    assert scan.load_scan("nope") is None
    scan.save_scan("r1", result)
    back = scan.load_scan("r1")
    assert back.status == "ok"
    assert [x.id for x in back.surfaces] == [x.id for x in result.surfaces]
    for a, b in zip(result.surfaces, back.surfaces):
        assert (a.kind, a.label) == (b.kind, b.label)
        assert np.allclose(a.plane.quad, b.plane.quad)
        assert (a.plane.width_mm, a.plane.height_mm) == (b.plane.width_mm, b.plane.height_mm)
        assert tuple(a.offset_mm) == tuple(b.offset_mm)
        assert np.abs(a.alpha - b.alpha).max() <= 0.5 / 255 + 1e-6
    assert np.array_equal(back.labels, result.labels)
    assert scan.scan_block(back) == scan.scan_block(result)
    # Stored alphas are named by the API's (final) surface ids, nothing else.
    ids = {x["id"] for x in scan.scan_block(result)["surfaces"]}
    stored = {p.stem for p in (tmp_path / "scans" / "r1").glob("*.png")} - {"labels"}
    assert stored == ids


# ---------------------------------------------------------------- label specks


def _tile_centres(s: Scene, n: int, min_y: int = 380, apart: int = 80) -> list[tuple[int, int]]:
    """Pixels at the centre of `n` different floor tiles (each speck stays on one tile colour)."""
    P = s.points @ s.R  # room frame
    fx = np.abs((P[..., 0] / s.tile) % 1 - 0.5)
    fz = np.abs((P[..., 2] / s.tile) % 1 - 0.5)
    ys, xs = np.nonzero((s.labels == syn.FLOOR) & (fx < 0.02) & (fz < 0.02))
    out: list[tuple[int, int]] = []
    for y, x in zip(ys, xs):
        if y >= min_y and all((y - b) ** 2 + (x - a) ** 2 >= apart ** 2 for a, b in out):
            out.append((int(x), int(y)))
    return out[:n]


def test_label_specks_on_open_floor_are_tiled():
    """SegFormer marks small blobs of a tiled floor (dark tiles) as OBJECT ("rug"); they
    lie on the floor plane, look like the floor around them and are surrounded by it, so
    the floor must cover them instead of leaving holes showing the old floor."""
    s = Scene()
    labels = s.labels.copy()
    specks = np.zeros(labels.shape, np.uint8)
    centres = _tile_centres(s, 5)
    assert len(centres) == 5
    for c in centres:
        cv2.circle(specks, c, 7, 1, -1)
    specks = specks.astype(bool)
    assert (s.labels[specks] == syn.FLOOR).all()
    labels[specks] = syn.OBJECT
    result = scan.scan_room(s.image, labels, s.geometry(stride=4), s.f)
    floor = next(x for x in result.surfaces if x.id == "floor")
    assert floor.alpha[specks].min() > 0.99
    assert not (result.labels == syn.OBJECT).any()  # stored cleaned: manual surfaces agree


def test_small_real_objects_stay_cut_out():
    """Small enough to be a speck, but a box standing on the floor (off the plane) and a
    flat mat of another colour (on the plane) are real: no floor on them."""
    s = Scene(obj=(300.0, 450.0, 2600.0, 2750.0, 1150.0), rug=(-400.0, 0.0, 2600.0, 2900.0))
    result = scan.scan_room(s.image, s.labels, s.geometry(stride=4), s.f)
    floor = next(x for x in result.surfaces if x.id == "floor")
    _, comp, stats, _ = cv2.connectedComponentsWithStats((s.labels == syn.OBJECT).astype(np.uint8))
    assert len(stats) == 3  # background, box, mat
    for i in (1, 2):
        assert stats[i, cv2.CC_STAT_AREA] < 0.005 * s.labels.size
        assert floor.alpha[comp == i].max() == 0


# Specks tested at the layout level: (labels, planes) in, cleaned labels out.


def _floor_planes(s: Scene, geo):
    return [p for p in layout.fit_room_planes(s.labels, geo) if p.id == "floor"]


def _speck(s: Scene, centre, r: int) -> np.ndarray:
    m = np.zeros(s.labels.shape, np.uint8)
    cv2.circle(m, centre, r, 1, -1)
    return m.astype(bool)


def _absorbed(s: Scene, labels, geo, image=None) -> np.ndarray:
    """Pixels relabelled from OBJECT to FLOOR."""
    out, _ = layout.absorb_floor_specks(s.image if image is None else image, labels, _floor_planes(s, geo), geo)
    return (labels == syn.OBJECT) & (out == syn.FLOOR)


def test_floor_coloured_box_is_kept_by_the_plane_test(monkeypatch):
    """A small box standing on the floor, painted exactly like the floor around it: only
    the plane test can tell it from a label speck, and it does."""
    s = Scene(obj=(300.0, 450.0, 2600.0, 2750.0, 1150.0))
    box = s.labels == syn.OBJECT
    assert 0 < box.sum() < layout.SPECK_MAX_FRAC * box.size
    ring = cv2.dilate(box.astype(np.uint8), np.ones((11, 11), np.uint8)).astype(bool) & (s.labels == syn.FLOOR)
    edge = cv2.dilate(box.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & ~box
    assert (s.labels[edge] == syn.FLOOR).all()  # enclosed by floor label
    lab = np.median(cv2.cvtColor(s.image, cv2.COLOR_BGR2LAB)[ring], 0)  # the ring's colour as the test sees it
    image = s.image.copy()
    image[box] = cv2.cvtColor(np.rint(lab).astype(np.uint8)[None, None], cv2.COLOR_LAB2BGR)[0, 0]
    geo = s.geometry(stride=4)
    assert not _absorbed(s, s.labels, geo, image).any()
    monkeypatch.setattr(layout, "SPECK_ON_PLANE", 0.0)  # without the plane test it would be floor
    assert _absorbed(s, s.labels, geo, image).sum() == box.sum()


def test_speck_touching_wall_or_other_is_kept():
    s = Scene()
    geo = s.geometry(stride=4)
    (x, y), = _tile_centres(s, 1)
    for code in (syn.WALL, 0):  # 0 = OTHER
        labels = s.labels.copy()
        speck = _speck(s, (x, y), 7)
        labels[speck] = syn.OBJECT
        labels[y - 9: y + 10, x + 8: x + 12] = code  # a strip of another label right next to it
        assert _absorbed(s, labels, geo).sum() == 0, code
        assert _absorbed(s, np.where(labels == code, syn.FLOOR, labels).astype(np.uint8), geo).sum() == speck.sum()


def test_speck_without_valid_points_is_kept():
    s = Scene()
    (x, y), = _tile_centres(s, 1)
    labels = s.labels.copy()
    speck = _speck(s, (x, y), 7)
    labels[speck] = syn.OBJECT
    geo = s.geometry(stride=4)
    assert _absorbed(s, labels, geo).sum() == speck.sum()
    gy, gx = np.nonzero(speck)
    geo.valid[np.rint(gy / 4).astype(int), np.rint(gx / 4).astype(int)] = False
    assert _absorbed(s, labels, geo).sum() == 0


def _lab_dist(a, b) -> float:
    lab = cv2.cvtColor(np.array([[a, b]], np.uint8), cv2.COLOR_BGR2LAB).astype(float)[0]
    return float(np.linalg.norm(lab[0] - lab[1]))


@pytest.mark.parametrize("dl, absorbed", [(2.0, True), (9.0, False)])
def test_speck_too_small_for_the_plane_test_needs_a_closer_colour(dl, absorbed):
    """A 3x3 speck covers a single grid point at stride 4: the plane test cannot reject
    anything there, so only a near-invisible speck (within SPECK_MAX_DCOLOR_FEW_POINTS)
    is taken as floor."""
    s = Scene()
    (x, y), = _tile_centres(s, 1)
    x, y = 4 * round(x / 4), 4 * round(y / 4)
    labels = s.labels.copy()
    speck = np.zeros(labels.shape, bool)
    speck[y - 1: y + 2, x - 1: x + 2] = True
    labels[speck] = syn.OBJECT
    ring = cv2.dilate(speck.astype(np.uint8), np.ones((11, 11), np.uint8)).astype(bool) & ~speck
    floor = np.median(s.image[ring], 0).astype(np.uint8)
    lab = cv2.cvtColor(floor[None, None], cv2.COLOR_BGR2LAB).astype(float)
    lab[..., 0] += dl
    colour = cv2.cvtColor(np.clip(np.rint(lab), 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)[0, 0]
    d = _lab_dist(floor, colour)
    assert (d < layout.SPECK_MAX_DCOLOR_FEW_POINTS) == absorbed and d < layout.SPECK_MAX_DCOLOR, d
    image = s.image.copy()
    image[speck] = colour
    assert _absorbed(s, labels, s.geometry(stride=4), image).any() == absorbed


def _v_dir(s: Scene, plane: geometry.Plane) -> np.ndarray:
    """Unit 3D direction (camera frame) of the plane's v axis, from its homography."""
    d = np.linalg.inv(s.K) @ plane.homography()[:, 1]
    return d / np.linalg.norm(d)


@pytest.mark.parametrize("ceiling", [True, False])
def test_walls_stand_upright_without_a_floor(ceiling):
    """Photo of an upper corner (no floor): the walls' tile columns follow gravity, taken
    from the ceiling, or else from the corner line of two walls, not from line fitting."""
    s = Scene(pitch_deg=-20, roll_deg=3, yaw_deg=35, side_wall_x=-2000.0,
              ceiling_y=-1300.0 if ceiling else None)
    labels = s.labels.copy()
    labels[labels == syn.FLOOR] = 0  # no floor in the photo
    image = s.image.copy()
    image[labels == WALL] = (200, 212, 222)  # plain painted walls: no tile lines to measure
    result = scan.scan_room(image, labels, s.geometry(stride=4), s.f)
    walls = [x for x in result.surfaces if x.kind == "wall"]
    assert len(walls) == 2
    for x in walls:
        angle = np.degrees(np.arccos(min(1.0, abs(float(_v_dir(s, x.plane) @ s.down)))))
        assert angle < 1.0, (x.id, angle)
