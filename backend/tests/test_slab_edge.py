"""The slab's edge: straight, the right thickness, and lit so that it reads.

Three things are checked here, on the ray-cast scene whose geometry is known:

- the **seam** (where the top's plane meets the front face's) is a straight line
  and the band below it is the slab's thickness - the wobbly line along a
  worktop was the band drifting away from the seam;
- the **band** does not spill onto the furniture;
- the **light** on the band: it is darker than the top it belongs to, the top
  corner catches the light, the slab casts a shadow on the base below, and
  nothing changes while the slab edge is switched off.
"""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.pipeline import config, scan
from app.pipeline.labels import COUNTERTOP

from .render_cases import render_case

COUNTER = (-1500.0, 1500.0, 2600.0, 3200.0, 500.0)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """The API, with the models off (the scan is stubbed where it is needed)."""
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    monkeypatch.setenv("MARBLE_PBKDF2_ROUNDS", "10000")
    from app import models, storage
    from app.pipeline import depth, intrinsic, labels, segment

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    monkeypatch.setattr(segment, "_segmenter", None)
    monkeypatch.setattr(depth, "_estimator", None)
    monkeypatch.setattr(depth, "_failed", False)
    monkeypatch.setattr(labels, "_labeler", None)
    monkeypatch.setattr(labels, "_failed", False)
    monkeypatch.setattr(intrinsic, "_decomposer", None)
    monkeypatch.setattr(intrinsic, "_failed", False)
    from fastapi.testclient import TestClient

    from app.main import app
    from app.products import product_texture

    product_texture.cache_clear()
    return TestClient(app)


@pytest.fixture()
def seller_client(client):
    """A signed-in seller: a client of its own, on the same database."""
    from app.main import app
    from tests.people import seller

    return seller(app, "seller@example.com")


@pytest.fixture(scope="module")
def kitchen():
    from .synthetic import Scene

    s = Scene(yaw_deg=30, side_wall_x=-2000.0, counter=COUNTER,
              obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0), size=(800, 600))
    result = scan.scan_room(s.image, s.labels, s.geometry(stride=4), s.f, refiner=None)
    return s, result


def _line_residual(xs: np.ndarray, ys: np.ndarray) -> float:
    """The RMS distance of the points to their best line."""
    if len(xs) < 3:
        return 0.0
    c = np.array([xs.mean(), ys.mean()])
    p = np.column_stack([xs - c[0], ys - c[1]])
    _, _, vt = np.linalg.svd(p, full_matrices=False)
    d = vt[0]
    r = p @ np.array([-d[1], d[0]])
    return float(np.sqrt((r ** 2).mean()))


def _band_edges(mask: np.ndarray):
    cols = np.nonzero(mask.any(axis=0))[0]
    first = np.argmax(mask[:, cols], axis=0).astype(float)
    last = mask.shape[0] - 1 - np.argmax(mask[::-1][:, cols], axis=0)
    return cols, first, last.astype(float)


def test_the_seam_is_a_straight_line(kitchen):
    """The band's top edge is the seam: it must be one line."""
    s, result = kitchen
    edges = [x for x in result.surfaces if x.kind == "counter_edge"]
    assert edges, "the scene has no countertop's front edge"
    for edge in edges:
        cols, first, last = _band_edges(edge.alpha >= 0.5)
        assert len(cols) > 30
        assert _line_residual(cols.astype(float), first) <= 0.5, edge.id
        # the band is a strip, not a blob
        assert np.median(last - first + 1) >= 2


def test_the_band_is_anti_aliased_without_changing_its_footprint(kitchen):
    """The rendered face has fractional coverage, but the same seam and thickness."""
    from app.pipeline import slab_edge

    s, result = kitchen
    edge = next(x for x in result.surfaces if x.kind == "counter_edge")
    g = edge.edge
    cols = slab_edge.columns_from_ranges(g["col_ranges"])
    args = (np.array(g["top_normal"]), g["top_distance"], np.array(g["face_normal"]),
            g["face_distance"], cols, s.image.shape[:2], g["focal_px"],
            s.image.shape[1] / 2, s.image.shape[0] / 2, np.array(g["down"]))
    mask = slab_edge.band_mask(*args, 20.0)
    alpha = slab_edge.band_alpha(*args, 20.0)
    assert np.array_equal(mask, alpha >= 0.5)
    assert ((alpha > 0.0) & (alpha < 1.0)).any(), "the slab face has hard, jagged edges"
    assert alpha.min() >= 0.0 and alpha.max() <= 1.0

    # The first column of an arm must not smear the whole face: only its top
    # and bottom boundaries may have fractional coverage there.
    wide = slab_edge.band_alpha(*args, 60.0)
    first = int(cols.min())
    fractional = ((wide[:, first] > 0.0) & (wide[:, first] < 1.0)).sum()
    assert fractional <= 3, "the anti-aliased transition was widened at the arm's end"


def test_the_band_is_the_slab_thickness(kitchen):
    """The band is the slab's thickness (40 mm in the scene), not the cabinet."""
    s, result = kitchen
    for edge in [x for x in result.surfaces if x.kind == "counter_edge"]:
        mask = edge.alpha >= 0.5
        # the band must not reach the cabinet below (labelled OBJECT)
        spill = (mask & (s.labels != COUNTERTOP)).sum()
        assert spill <= 0.005 * mask.sum(), edge.id
        # and it must not reach the top's own surface (the labeller's "counter")
        assert mask.sum() < (s.labels == COUNTERTOP).sum()


def test_the_edge_is_switched_on_by_default(monkeypatch):
    monkeypatch.delenv("MARBLE_SLAB_EDGE", raising=False)
    assert config.slab_edge_enabled() is True
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "off")
    assert config.slab_edge_enabled() is False
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on")
    assert config.slab_edge_enabled() is True


def test_the_flag_off_leaves_the_render_alone(monkeypatch):
    """With the flag off, the slab-edge lighting does nothing."""
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "off")
    off, _ = render_case("kitchen")
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on")
    on, _ = render_case("kitchen")
    assert not np.array_equal(off, on), "the slab edge changed nothing"


def _band_and_top(rendered):
    """The rendered band and the top it belongs to (from the scan's alphas)."""
    from .render_cases import CASES  # noqa: F401  (the cases share the scene)
    return None


def _straightened_band(surface, labels, photo):
    """The band's alpha as the render sees it (straightened at render time)."""
    from app.pipeline import straighten

    from app.services import drawing

    lines = straighten.photo_lines(photo)
    return straighten.straighten_alpha(surface.alpha, photo, lines,
                                       drawing.not_this_surface(labels, surface.kind))


def _rendered_band(surface, labels, photo):
    """The band's alpha as the render used it (the slab's thickness, not the scan's)."""
    from app.products import DEFAULT_THICKNESS_MM
    from app.services import drawing

    band = drawing.band_alpha(surface, DEFAULT_THICKNESS_MM, photo, labels)
    assert band is not None
    return band


def test_the_band_is_lit_at_the_top_s_level(monkeypatch):
    """A face is a shade darker than the surface it belongs to.

    The lighting is compared, not the result: the band's own light in the photo
    (a bright slab edge on a dark top) must not show through - the face is lit
    like the top, a shade darker.
    """
    from .render_cases import scene_for

    s = scene_for("kitchen")
    result = scan.scan_room(s.image, s.labels, s.geometry(stride=4), s.f, refiner=None)
    top = next(x for x in result.surfaces if x.kind == "countertop")
    edge = next(x for x in result.surfaces if x.kind == "counter_edge")
    tm, bm = top.alpha >= 0.5, _rendered_band(edge, result.labels, s.image) >= 0.5
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on")
    on, _ = render_case("kitchen", edge_profile="eased")
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "off")
    off, _ = render_case("kitchen", edge_profile="eased")
    gray_on = cv2.cvtColor(on, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gray_off = cv2.cvtColor(off, cv2.COLOR_BGR2GRAY).astype(np.float32)
    # the band is lit at the top's level (its own tone in the photo does not
    # matter), so it is the top that says how bright it is
    top_level = float(np.median(gray_on[tm]))
    band_level = float(np.median(gray_on[bm]))
    band_before = float(np.median(gray_off[bm]))
    assert band_level < band_before, "the band did not get darker"
    assert band_level == pytest.approx(top_level * config.EDGE_BAND_TONE, rel=0.15)


def test_the_corner_catches_the_light_and_the_slab_casts_a_shadow(monkeypatch):
    """The corner's highlight, the hairline under the slab, the shadow below it."""
    from .render_cases import scene_for

    s = scene_for("kitchen")
    result = scan.scan_room(s.image, s.labels, s.geometry(stride=4), s.f, refiner=None)
    edge = next(x for x in result.surfaces if x.kind == "counter_edge")
    alpha = _straightened_band(edge, result.labels, s.image)
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on")
    rendered, _ = render_case("kitchen", edge_profile="eased")
    gray = cv2.cvtColor(rendered, cv2.COLOR_BGR2GRAY).astype(np.float32)
    mask = _rendered_band(edge, result.labels, s.image) >= 0.5
    cols, first, last = _band_edges(mask)
    c = int(cols[len(cols) // 2])
    rows = np.nonzero(mask[:, c])[0]
    top_row, bot_row = int(rows.min()), int(rows.max())
    band = gray[top_row:bot_row + 1, c]
    # the top of the face is brighter than the face itself (the corner catches the light)
    assert band[0] > np.median(band[1:]), "no highlight on the corner"
    # the slab's own hairline is darker than the face
    assert band[-1] < np.median(band[:-1]), "no hairline under the slab"
    # the shadow below: the rows under the slab are darker than they were, and it fades
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "off")
    plain, _ = render_case("kitchen")
    gray_plain = cv2.cvtColor(plain, cv2.COLOR_BGR2GRAY).astype(np.float32)
    below = gray[bot_row + 1:bot_row + 12, c]
    below_plain = gray_plain[bot_row + 1:bot_row + 12, c]
    assert below[0] < below_plain[0] - 5, "no shadow under the slab"
    assert below[-1] > below[0], "the shadow does not fade away"


def test_the_shadow_never_darkens_a_tiled_surface(monkeypatch):
    """The shadow falls on what is below the slab, not on a tiled floor or wall."""
    from .render_cases import scene_for

    s = scene_for("kitchen")
    result = scan.scan_room(s.image, s.labels, s.geometry(stride=4), s.f, refiner=None)
    edge = next(x for x in result.surfaces if x.kind == "counter_edge")
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on")
    rendered, _ = render_case("kitchen")
    gray = cv2.cvtColor(rendered, cv2.COLOR_BGR2GRAY).astype(np.float32)
    tiled = np.zeros(gray.shape, bool)
    for x in result.surfaces:
        tiled |= x.alpha >= 0.5
    cols, first, last = _band_edges(edge.alpha >= 0.5)
    c = int(cols[len(cols) // 2])
    bot_row = int(np.nonzero((edge.alpha >= 0.5)[:, c])[0].max())
    for y in range(bot_row + 1, min(gray.shape[0], bot_row + 12)):
        assert not tiled[y, c], "the shadow falls on a tiled surface"


# ------------------------------------------------------------------ by hand


def test_the_corner_between_two_faces_is_where_they_meet():
    """Two vertical faces and a horizontal top meet in one point.

    The corner is where the faces and the top meet - and whether it is an inside
    corner (the material wraps around it) or an outside one is decided by the
    material, not by the faces' normals (at a right angle their dot product is
    zero either way).
    """
    from app.pipeline import slab_edge

    f = 1000.0
    cx, cy = 400.0, 300.0
    shape = (1200, 1600)
    # the top's plane: 900 mm below the camera
    top_n, top_d = np.array([0.0, 1.0, 0.0]), 900.0
    # face A: the plane z = 2000; face B: the plane x = 1500
    face_a = (np.array([0.0, 0.0, 1.0]), 2000.0)
    face_b = (np.array([-1.0, 0.0, 0.0]), -1500.0)
    corner = slab_edge.corner_between(face_a, face_b, top_n, top_d, f, cx, cy, None)
    assert corner is not None
    # the corner is at (1500, 900, 2000) in the camera frame
    x, y = corner["point"]
    assert x == pytest.approx(f * 1500 / 2000 + cx, abs=0.5)
    assert y == pytest.approx(f * 900 / 2000 + cy, abs=0.5)

    def material(behind_a: bool, behind_b: bool) -> np.ndarray:
        """The material on the top's plane: behind the first face, behind the
        second, or both. The faces' outward normals point towards the camera."""
        h, w = shape
        ys, xs = np.mgrid[0:h, 0:w]
        rays = np.stack([(xs - cx) / f, (ys - cy) / f, np.ones_like(xs, dtype=float)], -1)
        cos = rays @ top_n
        with np.errstate(divide="ignore", invalid="ignore"):
            pts = rays * np.where(np.abs(cos) > 1e-9, top_d / np.where(cos == 0, 1, cos), 0.0)[..., None]
        # behind a face: on the far side from the camera
        a = pts @ np.array([0.0, 0.0, -1.0]) + 2000.0
        b = pts @ np.array([-1.0, 0.0, 0.0]) + 1500.0
        if behind_a and behind_b:
            return (a < 0) & (b < 0)
        if behind_a:
            return (a < 0) & (b >= 0)
        if behind_b:
            return (a >= 0) & (b < 0)
        return (a >= 0) & (b >= 0)

    # the material wraps around the corner (behind either face): an inside corner
    inside = slab_edge.corner_between(face_a, face_b, top_n, top_d, f, cx, cy,
                                       material(True, True) | material(True, False))
    assert inside["inside"] is True
    # the material is only the wedge behind both faces: an outside corner
    outside = slab_edge.corner_between(face_a, face_b, top_n, top_d, f, cx, cy,
                                        material(True, True))
    assert outside["inside"] is False


def test_the_overhang_deepens_the_shadow():
    """How far the slab reaches over its base decides how deep its shadow is."""
    from app.pipeline import render

    band = np.zeros((200, 300), bool)
    band[100:112, 40:260] = True
    img = np.full((200, 300, 3), 180, np.uint8)
    mm_per_px = np.full((200, 300), 3.0, np.float32)
    shallow = cv2.cvtColor(render.edge_lighting(img, band, mm_per_px, overhang_mm=0.0),
                            cv2.COLOR_BGR2GRAY).astype(float)
    deep = cv2.cvtColor(render.edge_lighting(img, band, mm_per_px, overhang_mm=40.0),
                         cv2.COLOR_BGR2GRAY).astype(float)
    # the shadow reaches further down with a bigger overhang
    assert deep[118, 150] < shallow[118, 150], "the overhang does not deepen the shadow"
    assert deep[125, 150] < 180, "the shadow reaches too far"
    # and the slab's own face is the same either way
    assert deep[105, 150] == shallow[105, 150]


def test_the_profile_is_in_the_slabs_light():
    """The profile is a cross-section (`slab_edge.slab_face`): its light reaches
    the render as the tone map. The profile's name alone paints nothing (the old
    one-pixel highlight was cancelled by the face's own tone and never showed)."""
    from app.pipeline import render

    band = np.zeros((200, 300), bool)
    band[100:112, 40:260] = True
    img = np.full((200, 300, 3), 180, np.uint8)
    mm_per_px = np.full((200, 300), 3.0, np.float32)
    square = render.edge_lighting(img, band, mm_per_px, profile="square")
    named = render.edge_lighting(img, band, mm_per_px, profile="half_bullnose")
    assert np.array_equal(square, named)
    tone = np.ones((200, 300), np.float32)
    tone[100:104, 40:260] = 1.3  # a rounded corner catching the light
    lit = cv2.cvtColor(render.edge_lighting(img, band, mm_per_px, tone=tone), cv2.COLOR_BGR2GRAY).astype(float)
    flat = cv2.cvtColor(square, cv2.COLOR_BGR2GRAY).astype(float)
    assert lit[101, 150] > flat[101, 150] + 30
    assert lit[106, 150] == flat[106, 150]


def test_the_corner_is_drawn_once_and_dark():
    """An inside corner gets a crease, an outside one a lit corner.

    The line is placed from the band's own outline, so it sits on the face and
    not somewhere else.
    """
    from app.pipeline import render

    band = np.zeros((200, 300), bool)
    band[100:112, 40:260] = True  # the band: 12 rows tall
    img = np.full((200, 300, 3), 180, np.uint8)
    mm_per_px = np.full((200, 300), 3.0, np.float32)
    corner = {"point": (150.0, 100.0), "inside": True}
    out = render.edge_lighting(img, band, mm_per_px, corners=[corner])
    gray = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY).astype(float)
    # the crease: the corner's column is darker than its neighbours
    assert gray[104, 150] < gray[104, 149] - 5, "no crease at the corner"
    assert gray[104, 151] > gray[104, 150], "the crease is more than one column"
    # an outside corner is lit instead
    out = render.edge_lighting(img, band, mm_per_px, corners=[{"point": (150.0, 100.0), "inside": False}])
    gray = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY).astype(float)
    assert gray[104, 150] > gray[104, 149] + 5, "no lit corner"
    # and without a corner, the band's middle is untouched by it
    out = render.edge_lighting(img, band, mm_per_px, corners=[])
    gray = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY).astype(float)
    assert abs(gray[104, 150] - 180) < 1

def test_a_countertop_drawn_by_hand_gets_its_slab_face(client, seller_client, monkeypatch):
    """A countertop the customer selected by hand gets its slab's face too.

    The automatic scan gives it; the manual editor must as well, or the same
    worktop would look different depending on how it was picked.
    """
    from app import storage
    from app.services.selections import save_mask
    from app.pipeline import scan as scan_mod

    from . import synthetic as syn

    class _StubLabeler:
        name = "stub"

        def __init__(self, labels):
            self.labels = labels

        def label(self, image_bgr):
            return self.labels

    class _StubEstimator:
        name = "stub"

        def __init__(self, geo):
            self.geo = geo

        def estimate(self, image_bgr, focal_px=None):
            return self.geo

    from app.pipeline import depth, labels

    s = syn.Scene(yaw_deg=30, side_wall_x=-2000.0,
                  counter=(-1500.0, 1500.0, 2600.0, 3200.0, 500.0))
    monkeypatch.setattr(labels, "get_labeler", lambda: _StubLabeler(s.labels))
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator(s.geometry(stride=4)))
    png = cv2.imencode(".png", s.image)[1].tobytes()
    r = client.post("/api/rooms", files={"image": ("r.png", png, "image/png")})
    assert r.status_code == 200, r.text
    room = r.json()
    room_scan = scan_mod.load_scan(room["id"])
    top = next(x for x in room_scan.surfaces if x.kind == "countertop")

    # a marble for the countertop
    r = seller_client.post("/api/marbles", files={"image": ("m.png", cv2.imencode(".png", np.full((60, 90, 3), 210, np.uint8))[1].tobytes(), "image/png")},
                           data={"name": "Slab", "width_mm": "600", "height_mm": "600",
                                 "surfaces": "countertop", "thickness_mm": "20"})
    assert r.status_code == 200, r.text
    marble_id = r.json()["id"]

    # the selection: the countertop's top, as the customer would draw it
    mask_id = save_mask(room["id"], (top.alpha >= 0.5), {"origin": "scan", "surface": "countertop"})
    body = {"room_id": room["id"], "mask_id": mask_id, "marble_id": marble_id,
            "quad": [list(map(float, p)) for p in top.plane.quad],
            "quad_width_mm": top.plane.width_mm, "quad_height_mm": top.plane.height_mm,
            "layout": "continuous", "grout_mm": 2.0, "grout_color": "#d8d4cc",
            "rotation_deg": 0.0, "surface": "countertop"}

    def render():
        r = seller_client.post("/api/render", json=body)
        assert r.status_code == 200, r.text
        name = r.json()["image_url"].rsplit("/", 1)[1]
        return cv2.imdecode(np.fromfile(str(storage.root() / "renders" / name), np.uint8),
                            cv2.IMREAD_COLOR)

    # the slab's edge (the ground truth): the pixels below the top's front edge
    slab = (s.part == s.C_SLAB)
    assert slab.any()

    # the top's own outline already reaches the seam, so the band is what the
    # slab edge adds: the face below it
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "off")
    plain = render()
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on")
    out = render()
    band = np.abs(out.astype(int) - plain.astype(int)).max(axis=2) > 8
    assert (band & slab).sum() > 0.3 * slab.sum(), "the slab's face was not tiled"

    # the manual render uses the selected product's profile too
    r = seller_client.put(f"/api/marbles/{marble_id}", json={"edge_profile": "eased"})
    assert r.status_code == 200, r.text
    eased = render()
    assert not np.array_equal(out, eased), "the manual render ignored the product's edge profile"
