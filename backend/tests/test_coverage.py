"""Surface alphas: straight plane seams and conservative object edges, on ray-cast scenes."""
import time

import cv2
import numpy as np
import pytest

from app.pipeline import coverage, scan
from app.pipeline.depth import RoomGeometry
from app.pipeline.labels import CEILING, COUNTERTOP, FLOOR, OBJECT, WALL
from app.pipeline.layout import ScanPlane

from .synthetic import Scene

SHELL = ("floor", "wall", "ceiling")


def _truth_planes(s: Scene, side_wall_x=None, ceiling_y=None, counter=None) -> list[ScanPlane]:
    """The scene's true planes (room frame -> camera frame); a plane's support is the
    pixels of its label whose true 3D point lies on it."""
    def plane(id_, kind, n_room, d, code):
        n = s.R @ np.asarray(n_room, float)
        with np.errstate(invalid="ignore"):
            on = np.abs(s.points @ n - d) < 1e-3 * np.linalg.norm(s.points, axis=-1)
        return ScanPlane(id_, kind, n, float(d), (s.labels == code) & on)

    planes = [plane("floor", "floor", [0, 1, 0], s.cam_h, FLOOR)]
    if ceiling_y is not None:
        planes.append(plane("ceiling", "ceiling", [0, -1, 0], -ceiling_y, CEILING))
    if side_wall_x is not None:
        planes.append(plane("wall-1", "wall", [-1, 0, 0], -side_wall_x, WALL))
    planes.append(plane(f"wall-{len([p for p in planes if p.kind == 'wall']) + 1}", "wall", [0, 0, 1], 5000.0, WALL))
    if counter is not None:
        x0, x1, z0, z1, top = counter
        planes.append(plane("counter-1", "countertop", [0, 1, 0], top, COUNTERTOP))
        planes.append(plane("counter-1-edge", "counter_edge", [0, 0, 1], z0, COUNTERTOP))
    return planes


def _line_rms(xs, ys) -> float:
    """RMS perpendicular residual of points to their total-least-squares line."""
    pts = np.column_stack([xs, ys]).astype(np.float64)
    c = pts - pts.mean(0)
    n = np.linalg.svd(c, full_matrices=False)[2][-1]
    return float(np.sqrt(np.mean((c @ n) ** 2)))


# Seams with and without the depth gate (true points, and points bent by ±3 % of depth).
GATES = [None, dict(), dict(smooth=0.03)]
GATE_IDS = ["no-gate", "gate", "gate-noisy"]


def _geo(s: Scene, gate):
    return None if gate is None else s.geometry(stride=4, **gate)


@pytest.mark.parametrize("gate", GATES, ids=GATE_IDS)
def test_wall_seam_is_straight(gate):
    s = Scene(yaw_deg=30, side_wall_x=-2000.0)
    alphas = coverage.surface_alphas(s.image, s.labels, _truth_planes(s, side_wall_x=-2000.0), s.f, _geo(s, gate))
    a1, a2 = alphas["wall-1"], alphas["wall-2"]
    seam = (a1 > 0.05) & (a1 < 0.95) & (a2 > 0.05) & (a1 + a2 > 0.9)
    ys, xs = np.nonzero(seam)
    assert len(ys) > 50
    assert _line_rms(xs, ys) < 0.5

    # Every row the seam crosses (the two walls within 4 px of each other) has a seam pixel.
    touch = cv2.dilate((a1 >= 0.95).astype(np.uint8), np.ones((1, 9), np.uint8)).astype(bool) & (a2 >= 0.95)
    rows = np.nonzero(touch.any(1))[0]
    rows = rows[(rows > rows.min() + 2) & (rows < rows.max() - 2)]
    assert len(rows) > 50
    assert np.isin(rows, ys).all()


def test_no_alpha_on_objects():
    counter = (-1500.0, 1500.0, 2600.0, 3200.0, 500.0)
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, counter=counter, rug=(-600.0, 600.0, 1800.0, 2400.0),
              obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0))
    alphas = coverage.surface_alphas(s.image, s.labels, _truth_planes(s, side_wall_x=-2000.0, counter=counter), s.f)
    obj = s.labels == OBJECT
    assert obj.sum() > 1000
    for id_, a in alphas.items():
        assert a.dtype == np.float32 and a.shape == s.labels.shape
        assert a.min() >= 0 and a.max() <= 1
        assert a[obj].max() == 0, id_
    # Shell surfaces stay off the counter too, and the counter is covered.
    ctr = s.labels == COUNTERTOP
    for id_ in ("floor", "wall-1", "wall-2"):
        assert alphas[id_][ctr].max() == 0
    inner = cv2.erode(ctr.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    inner &= ~cv2.dilate(obj.astype(np.uint8), np.ones((25, 25), np.uint8)).astype(bool)
    total = alphas["counter-1"] + alphas["counter-1-edge"]
    assert np.allclose(total[inner], 1.0, atol=1e-6)
    # the top gets the slab's top, the edge gets the slab's edge
    top_face = s.part == Scene.C_TOP
    edge_face = s.part == Scene.C_SLAB
    assert alphas["counter-1"][top_face].max() == 1
    assert alphas["counter-1-edge"][edge_face].max() == 1
    # When unsure the pixel goes to the object: no counter alpha outside its label.
    assert total[~ctr].max() == 0


def test_rug_stays_on_top():
    s = Scene(rug=(-600.0, 600.0, 2600.0, 3600.0))
    alphas = coverage.surface_alphas(s.image, s.labels, _truth_planes(s), s.f)
    rug = s.labels == OBJECT
    assert rug.sum() > 1000
    assert alphas["floor"][rug].max() == 0
    # Only a thin safety margin around it is lost.
    ring = cv2.dilate(rug.astype(np.uint8), np.ones((31, 31), np.uint8)).astype(bool)
    near = cv2.dilate(rug.astype(np.uint8), np.ones((25, 25), np.uint8)).astype(bool)
    assert (alphas["floor"][ring & ~near] == 1).all()


def test_a_countertop_face_does_not_swallow_the_top_behind_it():
    """A vertical face fitted edge-on can intersect a ray behind the top.

    Its geometric band owns only the face. The rest of the labelled region stays
    with the top, so the far arm of an L-shaped worktop is not lost.
    """
    shape = (200, 400)
    labels = np.full(shape, COUNTERTOP, np.uint8)
    support = np.ones(shape, bool)
    band = np.zeros(shape, bool)
    band[100:120] = True
    top_owned = np.zeros(shape, bool)
    top_owned[:100] = True
    planes = [
        ScanPlane("counter-1", "countertop", np.array([0.0, 1.0, 0.0]), 1000.0, support,
                  own=top_owned),
        ScanPlane("counter-1-edge", "counter_edge", np.array([0.0, 0.0, 1.0]), 2000.0,
                  support, own=band),
    ]

    alphas = coverage.surface_alphas(np.zeros((*shape, 3), np.uint8), labels, planes, f=500.0)

    assert alphas["counter-1"][50, 200] == 1.0
    assert alphas["counter-1-edge"][50, 200] == 0.0
    assert alphas["counter-1"][110, 200] == 0.0
    assert alphas["counter-1-edge"][110, 200] == 1.0


def test_alphas_partition():
    counter = (-1500.0, 1500.0, 2600.0, 3200.0, 500.0)
    s = Scene(pitch_deg=5, yaw_deg=30, side_wall_x=-2000.0, ceiling_y=-1300.0, counter=counter)
    planes = _truth_planes(s, side_wall_x=-2000.0, ceiling_y=-1300.0, counter=counter)
    alphas = coverage.surface_alphas(s.image, s.labels, planes, s.f)
    assert (s.labels == CEILING).any()
    shell = sum(alphas[p.id] for p in planes if p.kind in SHELL)
    assert shell.max() <= 1 + 1e-6
    # Inside a labelled region away from seams the true surface is fully covered.
    floor_inner = cv2.erode((s.labels == FLOOR).astype(np.uint8), np.ones((25, 25), np.uint8)).astype(bool)
    assert (alphas["floor"][floor_inner] == 1).all()
    assert alphas["ceiling"].max() == 1


@pytest.mark.parametrize("gate", GATES, ids=GATE_IDS)
def test_noisy_labels_dont_bend_seam(gate):
    s = Scene()
    geo = _geo(s, gate)
    planes = _truth_planes(s)
    noisy = s.labels.copy()
    grow = cv2.dilate((s.labels == WALL).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)))
    noisy[grow.astype(bool) & (s.labels == FLOOR)] = WALL
    assert (noisy != s.labels).sum() > 5000

    def seam(labels):
        alphas = coverage.surface_alphas(s.image, labels, planes, s.f, geo)
        fl, wl = alphas["floor"], alphas["wall-1"]
        ys, xs = np.nonzero((fl > 0.05) & (fl < 0.95) & (wl > 0.05))
        return xs, ys

    xs, ys = seam(noisy)
    assert len(xs) > 200
    assert _line_rms(xs, ys) < 0.5
    cx, cy = seam(s.labels)
    # Same line as with clean labels: fit y = a x + b on both.
    a, b = np.polyfit(xs, ys, 1)
    ca, cb = np.polyfit(cx, cy, 1)
    x = np.array([0, s.w - 1])
    assert np.abs((a * x + b) - (ca * x + cb)).max() < 0.5


def test_absent_label_gets_no_pixels():
    s = Scene()  # no ceiling in view or in the labels
    planes = _truth_planes(s) + [ScanPlane("ceiling", "ceiling", s.R @ [0.0, -1, 0], 1300.0,
                                           np.zeros(s.labels.shape, bool))]
    alphas = coverage.surface_alphas(s.image, s.labels, planes, s.f)
    assert alphas["ceiling"].max() == 0
    # Pixels no plane can own (labelled OTHER, far from any surface label) stay empty.
    labels = s.labels.copy()
    labels[:, : s.w // 3] = 0
    alphas = coverage.surface_alphas(s.image, labels, planes, s.f)
    far = np.zeros(labels.shape, bool)
    far[:, : s.w // 3 - coverage.SEAM_BAND_PX - 2] = True
    for a in alphas.values():
        assert a[far].max() == 0


def test_wall_without_plane_is_left_out():
    s = Scene(yaw_deg=30, side_wall_x=-2000.0)
    planes = [p for p in _truth_planes(s, side_wall_x=-2000.0) if p.id != "wall-1"]  # side wall not fitted
    back = next(p for p in planes if p.id == "wall-2")
    assert back.support.any() and (back.support != (s.labels == WALL)).any()
    alphas = coverage.surface_alphas(s.image, s.labels, planes, s.f)
    dist = cv2.distanceTransform((~back.support).astype(np.uint8), cv2.DIST_L2, 3)
    other_wall = (s.labels == WALL) & ~back.support & (dist > coverage.SEAM_BAND_PX)
    assert other_wall.sum() > 1000
    assert alphas["wall-2"][other_wall].max() == 0
    # The floor does not creep up the unfitted wall either (no fitted wall near its base).
    unfitted = (s.labels == WALL) & (dist > coverage.SEAM_BAND_PX)
    assert alphas["floor"][unfitted].max() == 0
    assert alphas["wall-2"][back.support].max() == 1


def test_object_alpha_is_conservative():
    s = Scene(obj=(-1200.0, -400.0, 3000.0, 3600.0, 600.0))
    a = coverage.object_alpha(s.image, s.labels, {OBJECT})
    obj = s.labels == OBJECT
    assert a.dtype == np.float32 and a.shape == obj.shape
    assert (a[obj] == 1).all()
    # The safety margin: every pixel within SAFETY_PX of the object is fully covered.
    near = cv2.dilate(obj.astype(np.uint8), np.ones((2 * coverage.SAFETY_PX + 1,) * 2, np.uint8)).astype(bool)
    assert (a[near] > 0.99).all()
    far = ~cv2.dilate(obj.astype(np.uint8), np.ones((25, 25), np.uint8)).astype(bool)
    assert a[far].max() == 0


def test_speed_full_resolution():
    counter = (-1500.0, 1500.0, 2600.0, 3200.0, 500.0)
    s = Scene(f=1200.0, size=(1600, 1200), pitch_deg=10, yaw_deg=30, side_wall_x=-2000.0, ceiling_y=-1300.0,
              counter=counter, obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0), rug=(-600.0, 600.0, 1800.0, 2400.0))
    planes = _truth_planes(s, side_wall_x=-2000.0, ceiling_y=-1300.0, counter=counter)
    coverage.surface_alphas(s.image, s.labels, planes, s.f)  # warm-up
    t0 = time.perf_counter()
    alphas = coverage.surface_alphas(s.image, s.labels, planes, s.f)
    dt = time.perf_counter() - t0
    print(f"\nsurface_alphas 1600x1200, {len(planes)} planes: {dt:.3f} s")
    assert set(alphas) == {p.id for p in planes}
    assert dt < 2.0


# ---------------------------------------------------------------- depth gate
# Labels miss parts of objects; a pixel may only carry a surface's tile if its 3D point
# lies on that surface's plane. Things standing in front of a surface are hundreds of mm
# off it; the gate's tolerance (3-4 % of the plane's distance) survives monocular noise.

GATE_OFF = 0.04  # no tile on points this far off the plane (fraction of its distance)
BOX = (-1200.0, -400.0, 3000.0, 3600.0, 600.0)  # a cabinet standing on the floor


def _height(s: Scene) -> np.ndarray:
    """Height of every pixel's 3D point above the floor (mm)."""
    return s.cam_h - (s.points @ s.R)[..., 1]


def test_gate_box_half_labelled_floor():
    """The labeller missed the lower half of a cabinet (labelled floor): no floor tile on
    any part of it that stands more than GATE_OFF of the camera height above the floor."""
    s = Scene(obj=BOX)
    box = s.labels == OBJECT
    labels = s.labels.copy()
    lower = box & ((s.points @ s.R)[..., 1] > (BOX[4] + s.cam_h) / 2)
    labels[lower] = FLOOR
    planes = _truth_planes(s)
    up = box & (_height(s) > GATE_OFF * s.cam_h)
    ungated = coverage.surface_alphas(s.image, labels, planes, s.f)
    assert (ungated["floor"][up] > 0).sum() > 500  # the labels alone put tile on it
    alphas = coverage.surface_alphas(s.image, labels, planes, s.f, s.geometry(stride=4))
    for id_, a in alphas.items():
        assert a[up].max() == 0, (id_, int((a[up] > 0).sum()))
    # The floor around it is still tiled (at most a point-grid stride of it lost).
    floor_inner = cv2.erode((s.labels == FLOOR).astype(np.uint8), np.ones((25, 25), np.uint8)).astype(bool)
    near = cv2.dilate(box.astype(np.uint8), np.ones((2 * 11 + 1,) * 2, np.uint8)).astype(bool)
    assert (alphas["floor"][floor_inner & ~near] == 1).all()


def test_gate_edge_follows_the_object():
    """A cabinet the labeller missed entirely: where the gate removes it, the new edge
    follows the photo (no point-grid staircase): tile on no part of it, full tile from
    3 px off it."""
    s = Scene(obj=BOX)
    box = s.labels == OBJECT
    labels = s.labels.copy()
    labels[box] = FLOOR
    alphas = coverage.surface_alphas(s.image, labels, _truth_planes(s), s.f, s.geometry(stride=4))
    a = alphas["floor"]
    up = box & (_height(s) > GATE_OFF * s.cam_h)
    assert a[up].max() == 0, int((a[up] > 0).sum())
    d = cv2.distanceTransform((~box).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    wall = cv2.dilate((s.labels == WALL).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    zone = (s.labels == FLOOR) & ~wall & (d >= 3) & (d <= 20)
    assert zone.sum() > 300
    assert (a[zone] > 0.99).mean() > 0.99, int((a[zone] <= 0.99).sum())


def test_gate_counter_labelled_wall():
    """A counter in front of the wall, labelled wall: no wall tile on it, no floor tile
    on it above the gate's tolerance."""
    counter = (-1500.0, 1500.0, 2600.0, 3200.0, 500.0)
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, counter=counter)
    ctr = s.labels == COUNTERTOP
    labels = s.labels.copy()
    labels[ctr] = WALL
    planes = _truth_planes(s, side_wall_x=-2000.0)
    ungated = coverage.surface_alphas(s.image, labels, planes, s.f)
    assert (ungated["wall-2"][ctr] > 0).sum() > 500
    alphas = coverage.surface_alphas(s.image, labels, planes, s.f, s.geometry(stride=4))
    for id_ in ("wall-1", "wall-2"):
        assert alphas[id_][ctr].max() == 0, (id_, int((alphas[id_][ctr] > 0).sum()))
    up = ctr & (_height(s) > GATE_OFF * s.cam_h)
    assert alphas["floor"][up].max() == 0


def _open_surface(s: Scene) -> np.ndarray:
    """True floor / wall pixels more than 8 px from anything that is not floor or wall."""
    shell = np.isin(s.labels, (FLOOR, WALL))
    return cv2.distanceTransform(shell.astype(np.uint8), cv2.DIST_L2, 3) > 8


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_gate_keeps_noisy_open_surfaces(seed):
    """Smooth ±3 % depth errors and 2 % of the points invalid (isolated): the gate must
    not punch holes in open floor / walls."""
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, obj=BOX, rug=(-600.0, 600.0, 1800.0, 2400.0))
    geo = s.geometry(stride=4, smooth=0.03, seed=seed)
    rng = np.random.default_rng(seed)
    geo.valid &= rng.random(geo.valid.shape) > 0.02
    open_ = _open_surface(s)
    # With the true planes (the full ±3 % off them)...
    alphas = coverage.surface_alphas(s.image, s.labels, _truth_planes(s, side_wall_x=-2000.0), s.f, geo)
    total = sum(alphas.values())
    assert (total[open_] >= 0.99).mean() >= 0.99, float((total[open_] >= 0.99).mean())
    # ...and through the scan, with the planes fitted to the noisy points.
    result = scan.scan_room(s.image, s.labels, geo, s.f)
    total = sum(x.alpha for x in result.surfaces if x.kind in ("floor", "wall"))
    assert (total[open_] >= 0.99).mean() >= 0.99, float((total[open_] >= 0.99).mean())


def test_gate_without_points_is_conservative():
    """A large patch without valid points (MoGe gave up there) carries no evidence: no
    tile on it (isolated invalid points, above, leave no hole)."""
    s = Scene()
    geo = s.geometry(stride=4)
    gy, gx = slice(110, 140), slice(100, 140)  # 30 x 40 grid points of open floor
    assert (s.labels[gy.start * 4: gy.stop * 4, gx.start * 4: gx.stop * 4] == FLOOR).all()
    geo.valid[gy, gx] = False
    alphas = coverage.surface_alphas(s.image, s.labels, _truth_planes(s), s.f, geo)
    inner = np.zeros(s.labels.shape, bool)
    inner[(gy.start + 2) * 4: (gy.stop - 2) * 4, (gx.start + 2) * 4: (gx.stop - 2) * 4] = True
    assert alphas["floor"][inner].max() == 0


def test_gate_snap_never_gives_back_off_plane_pixels():
    """A cabinet the labeller missed that looks exactly like the floor behind it: the
    photo cannot tell it apart, so snapping must not hand its outer ring back to the
    floor. No tile on it beyond 1 px of its true outline (above the gate's ramp)."""
    s = Scene(obj=BOX)
    box = s.labels == OBJECT
    image = s.image.copy()
    image[box] = Scene().image[box]  # the floor continues across the cabinet
    labels = s.labels.copy()
    labels[box] = FLOOR
    alphas = coverage.surface_alphas(image, labels, _truth_planes(s), s.f, s.geometry(stride=4))
    a = alphas["floor"]
    inside = cv2.distanceTransform(box.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE) > 1
    deep = inside & (_height(s) > 2 * GATE_OFF * s.cam_h)  # beyond the ramp, not just the gate's tolerance
    assert deep.sum() > 500
    assert a[deep].max() == 0, int((a[deep] > 0).sum())


def test_gate_snap_is_capped(monkeypatch):
    """GrabCut runs on at most MAX_SNAPPED clear regions (the largest), never on one
    above SNAP_MAX_FRAC of the image; those keep the soft gate."""
    h, w = 600, 600
    gate = np.ones((h, w), np.float32)
    res = np.zeros((h, w), np.float32)
    small = []
    for i in range(40):  # 40 small objects, growing in size
        y, x = 20 + (i // 8) * 60, 20 + (i % 8) * 60
        n = 10 + i // 4
        small.append((y, x, n))
    for y, x, n in small:
        gate[y:y + n, x:x + n], res[y:y + n, x:x + n] = 0, 1
    gate[350:470, 100:250], res[350:470, 100:250] = 0, 1  # 5 % of the image
    rois, areas = [], []

    def fake_grabcut(image, roi, sure, maybe, prior, upscale):
        rois.append(roi)
        areas.append(int(prior.sum()))
        return prior.copy()

    monkeypatch.setattr(coverage, "_grabcut", fake_grabcut)
    image = np.full((h, w, 3), 128, np.uint8)
    out = coverage._snap_gate(image, gate, res, np.ones((h, w), bool), 0.03, 4)
    assert len(rois) == coverage.MAX_SNAPPED
    assert all((x1 - x0) * (y1 - y0) < 0.05 * h * w for x0, y0, x1, y1 in rois)
    # The largest small objects were snapped; the big one kept its gate.
    assert min(areas) == 12 * 12  # the 8 smallest (10 and 11 px wide) are left out
    assert (out[350:470, 100:250] == gate[350:470, 100:250]).all()
    assert (out[340:350, 100:250] == 1).all()


def test_pixel_off_a_front_plane_goes_to_the_plane_it_is_on():
    # The kitchen corner: a spurious wall plane (a cabinet face) 500 mm in front of the
    # side wall, whose support reaches a strip of the back wall. The strip's points are
    # on the back wall: the front plane must not take the strip (and lose it to its gate).
    s = Scene(yaw_deg=30, side_wall_x=-2000.0)
    planes = _truth_planes(s, side_wall_x=-2000.0)
    back = next(p for p in planes if p.id == "wall-2")
    xs = np.nonzero(back.support)[1]
    strip = back.support & (np.arange(s.w)[None, :] < np.percentile(xs, 25))
    n = s.R @ np.array([-1.0, 0, 0])
    planes.append(ScanPlane("wall-3", "wall", n, 1500.0, strip))
    geo = s.geometry(stride=4)
    ungated = coverage.surface_alphas(s.image, s.labels, planes, s.f)
    assert (ungated["wall-3"][strip] > 0.5).mean() > 0.5  # the front plane is first hit there

    alphas = coverage.surface_alphas(s.image, s.labels, planes, s.f, geo)
    inner = cv2.erode(strip.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    # Where the two planes cross, points are within the gate of both: a seam, first hit.
    cutoff = (1 + coverage.GATE_RAMP) * coverage.GATE_TOL_FRAC
    off_front = inner & (np.abs(s.points @ n - 1500.0) / 1500.0 > cutoff * 1.2)
    assert off_front.sum() > 0.5 * inner.sum()
    assert (alphas["wall-2"][off_front] > 0.99).mean() > 0.98
    assert ((alphas["wall-2"] + alphas["wall-3"])[inner] > 0.9).mean() > 0.95  # no hole



# Edge refine (MARBLE_EDGE_REFINE): object edges follow the photo, slivers go.
EDGE_OBJ = (-1200.0, -400.0, 3000.0, 3600.0, 600.0)


def _ring(mask: np.ndarray, r: int) -> np.ndarray:
    return cv2.dilate(mask.astype(np.uint8), np.ones((2 * r + 1,) * 2, np.uint8)).astype(bool) & ~mask


def _shell_total(alphas) -> np.ndarray:
    return alphas["floor"] + alphas["wall-1"]


def test_edge_refine_shrinks_halo(monkeypatch):
    s = Scene(obj=EDGE_OBJ)
    planes = _truth_planes(s)
    obj = s.labels == OBJECT
    monkeypatch.setenv("MARBLE_EDGE_REFINE", "off")
    old = _shell_total(coverage.surface_alphas(s.image, s.labels, planes, s.f))
    monkeypatch.setenv("MARBLE_EDGE_REFINE", "on")
    alphas = coverage.surface_alphas(s.image, s.labels, planes, s.f)
    new = _shell_total(alphas)
    for a in alphas.values():
        assert a[obj].max() == 0  # still no tile on the object
    ring = _ring(obj, 2)
    lost_old, lost_new = float((1 - old[ring]).sum()), float((1 - new[ring]).sum())
    assert lost_old > 0
    # Low-contrast stretches of the outline stay object (the filter cannot tell there).
    assert lost_new < 0.9 * lost_old, (lost_old, lost_new)
    # Away from the object nothing changes.
    far = ~cv2.dilate(obj.astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)
    assert np.array_equal(old[far], new[far])


def test_edge_refine_off_keeps_safety_margin(monkeypatch):
    monkeypatch.setenv("MARBLE_EDGE_REFINE", "off")
    s = Scene(obj=EDGE_OBJ)
    total = _shell_total(coverage.surface_alphas(s.image, s.labels, _truth_planes(s), s.f))
    assert total[_ring(s.labels == OBJECT, coverage.SAFETY_PX)].max() == 0


def test_edge_refine_covers_label_slit(monkeypatch):
    # The labeller leaves a 4 px WALL slit into the object; the photo shows object there.
    s = Scene(obj=EDGE_OBJ)
    ys, xs = np.nonzero(s.labels == OBJECT)
    cx, y0 = int(np.median(xs)), int(ys.min())
    labels = s.labels.copy()
    slit = np.zeros_like(labels, bool)
    slit[y0:y0 + 40, cx - 2:cx + 2] = True
    slit &= s.labels == OBJECT
    labels[slit] = WALL
    planes = _truth_planes(s)
    monkeypatch.setenv("MARBLE_EDGE_REFINE", "off")
    old = _shell_total(coverage.surface_alphas(s.image, labels, planes, s.f))
    monkeypatch.setenv("MARBLE_EDGE_REFINE", "on")
    new = _shell_total(coverage.surface_alphas(s.image, labels, planes, s.f))
    inside = slit.copy()
    inside[: y0 + 3] = False  # its mouth is on the real outline: a soft edge there is right
    assert old[inside].max() > 0.2  # the old cut leaves tile in the slit
    assert new[inside].max() < 0.05


def test_remove_slivers():
    labels = np.full((120, 160), WALL, np.uint8)
    labels[40:80, 40:120] = OBJECT
    labels[40:70, 79:81] = WALL  # a 2 px notch into the object
    labels[50:53, 100:103] = WALL  # a 3x3 hole inside it
    alpha = (labels == WALL).astype(np.float32)
    out = coverage.remove_slivers(alpha, labels)
    assert out[40:70, 79:81].max() == 0
    assert out[50:53, 100:103].max() == 0
    far = ~cv2.dilate((labels == OBJECT).astype(np.uint8), np.ones((11, 11), np.uint8)).astype(bool)
    assert np.array_equal(out[far], alpha[far])
    assert (out <= alpha).all()


# ---------------------------------------------------------------- where a surface ends
# MARBLE_SEAM_ENDS (the room of 2026-12-06, 99b6d728df2044fc): near a seam the planes decide
# who owns a pixel, and a plane is infinite. Past a wall's end (a doorway, a half wall's end)
# the floor seen beside it, just behind the wall's plane, is hit "through" the wall first and
# lies within the wall's own depth tolerance: a tab of wall tile on the floor at every wall
# end (bare photo once that wall is not laid).


def _wall_that_ends():
    """A floor 1.3 m under the camera and a wall 4 m away that exists only left of the photo's
    middle (a doorway to its right, the floor running on through it). True labels and points."""
    from app.pipeline.depth import RoomGeometry

    h, w, f = 480, 640, 500.0
    ys, xs = np.mgrid[0:h, 0:w]
    rx, ry = (xs - w / 2) / f, (ys - h / 2) / f
    with np.errstate(divide="ignore"):
        floor_z = np.where(ry > 0, 1300.0 / np.maximum(ry, 1e-9), np.inf)
    wall = (xs < w / 2) & (floor_z > 4000.0)
    floor = ~wall & (floor_z < 12000.0)
    labels = np.zeros((h, w), np.uint8)
    labels[wall], labels[floor] = WALL, FLOOR
    z = np.where(wall, 4000.0, np.where(floor, floor_z, 0.0))
    points = np.stack([rx * z, ry * z, z], -1).astype(np.float32)
    geo = RoomGeometry(points[::4, ::4].copy(), (wall | floor)[::4, ::4].copy(), 4, f)
    rng = np.random.default_rng(0)
    image = np.clip(np.where(wall, 150, 110)[..., None] + rng.normal(0, 4, (h, w, 3)), 0, 255).astype(np.uint8)
    planes = [ScanPlane("floor", "floor", np.array([0.0, 1.0, 0.0]), 1300.0, floor, 0.015),
              ScanPlane("wall-1", "wall", np.array([0.0, 0.0, 1.0]), 4000.0, wall, 0.015)]
    past_the_end = floor & (xs >= w // 2 + 4)  # the floor seen through the doorway
    beside_the_wall = xs < w // 2 - 40  # the real seam, away from the wall's end
    return image, labels, planes, f, geo, past_the_end, beside_the_wall


@pytest.mark.parametrize("value", [None, "off", "", "maybe"])
def test_a_wall_takes_the_floor_past_its_end_today(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("MARBLE_SEAM_ENDS", raising=False)
    else:
        monkeypatch.setenv("MARBLE_SEAM_ENDS", value)
    image, labels, planes, f, geo, past, _ = _wall_that_ends()
    alphas = coverage.surface_alphas(image, labels, planes, f, geo)
    assert ((alphas["wall-1"] > 0.5) & past).sum() > 60  # the tab of wall tile on the floor


def test_a_wall_ends_where_it_ends(monkeypatch):
    image, labels, planes, f, geo, past, beside = _wall_that_ends()
    monkeypatch.delenv("MARBLE_SEAM_ENDS", raising=False)
    today = coverage.surface_alphas(image, labels, planes, f, geo)
    monkeypatch.setenv("MARBLE_SEAM_ENDS", "on")
    alphas = coverage.surface_alphas(image, labels, planes, f, geo)
    assert not ((alphas["wall-1"] > 0.05) & past).any()
    tab = (today["wall-1"] > 0.5) & past
    assert (alphas["floor"][tab] > 0.95).all()  # the floor has it
    # the seam beside the wall itself is the planes' line, as today
    for k in ("floor", "wall-1"):
        assert np.array_equal(alphas[k][beside], today[k][beside])


@pytest.mark.parametrize("gate", GATES, ids=GATE_IDS)
@pytest.mark.parametrize("name", ["test_wall_seam_is_straight", "test_noisy_labels_dont_bend_seam"])
def test_the_seams_hold_with_seam_ends_on(monkeypatch, name, gate):
    monkeypatch.setenv("MARBLE_SEAM_ENDS", "on")
    globals()[name](gate)


@pytest.mark.parametrize("name", ["test_no_alpha_on_objects", "test_alphas_partition", "test_rug_stays_on_top",
                                  "test_pixel_off_a_front_plane_goes_to_the_plane_it_is_on",
                                  "test_wall_without_plane_is_left_out", "test_absent_label_gets_no_pixels"])
def test_the_coverage_rules_hold_with_seam_ends_on(monkeypatch, name):
    monkeypatch.setenv("MARBLE_SEAM_ENDS", "on")
    globals()[name]()


def test_seam_ends_leaves_the_ceiling_alone():
    # A beam along a wall's top that the label model calls "ceiling" (a9cb3d3b...): the wall
    # keeps it as today, whatever lies across the seam; and the ceiling's own claim is as it was.
    from app.pipeline.geometry import intrinsics

    h, w = 120, 160
    labels = np.full((h, w), CEILING, np.uint8)
    labels[80:] = WALL
    labels[:, 100:] = FLOOR
    support = np.zeros((h, w), bool)
    support[80:, :20] = True  # the wall's own pixels: far to the side of most of the band
    wall = ScanPlane("wall-1", "wall", np.array([0.0, 0.0, 1.0]), 4000.0, support, 0.015)
    ceiling = ScanPlane("ceiling", "ceiling", np.array([0.0, -1.0, 0.0]), 1200.0, labels == CEILING, 0.015)
    floor = ScanPlane("floor", "floor", np.array([0.0, 1.0, 0.0]), 1300.0, labels == FLOOR, 0.015)
    everywhere = [np.ones((h, w), bool) for _ in range(3)]
    out = coverage._across_seams([wall, ceiling, floor], everywhere, labels, intrinsics(200.0, w, h))
    assert out[0][labels == CEILING].all()  # the wall on ceiling-labelled pixels: as before
    assert out[1].all()  # the ceiling: as before
    assert not out[0][labels == FLOOR].all()  # while on floor-labelled pixels the wall is held to its extent


def _stepped_wall():
    """One wall 4 m away, straight ahead, all of it labelled wall: a pilaster 250 mm proud
    (columns 150-180) and, beside it, 6 px of depth between the two (the depth model's ramp
    at a step: 200 mm off the plane, on neither)."""
    h, w, stride = 200, 300, 4
    z = np.full((h // stride, w // stride), 4000.0, np.float32)
    z[:, 150 // stride:180 // stride] = 3750.0
    z[:, 144 // stride:148 // stride] = 3800.0
    pts = np.dstack([np.zeros_like(z), np.zeros_like(z), z])
    geo = RoomGeometry(pts, np.ones(z.shape, bool), stride, 300.0)
    labels = np.full((h, w), WALL, np.uint8)
    proud = np.zeros((h, w), bool)
    proud[:, 150:180] = True
    step = np.zeros((h, w), bool)
    step[:, 144:150] = True
    wall = ScanPlane("wall-1", "wall", np.array([0.0, 0.0, 1.0]), 4000.0, ~step, 0.015, proud=proud)
    return np.full((h, w, 3), 128, np.uint8), labels, geo, wall, step


def test_the_step_beside_a_pilaster_is_its_walls(monkeypatch):
    # A real room: 2 px of photo, floor to ceiling, between a tiled wall and the pilaster.
    image, labels, geo, wall, step = _stepped_wall()
    alpha = coverage.surface_alphas(image, labels, [wall], geo.focal_px, geo)["wall-1"]
    assert alpha[step].min() > 0.97 and alpha.max() <= 1.0 + 1e-6
    monkeypatch.setattr(coverage, "PROUD_CLOSE_PX", 0)  # without it the depth gate leaves the step bare
    alpha = coverage.surface_alphas(image, labels, [wall], geo.focal_px, geo)["wall-1"]
    assert alpha[step].mean() < 0.5

