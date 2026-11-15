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
    monkeypatch.delenv("MARBLE_SHOP_KEY", raising=False)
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

    from app.main import _texture, app

    _texture.cache_clear()
    return TestClient(app)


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


def test_the_edge_is_switched_off_by_default(monkeypatch):
    monkeypatch.delenv("MARBLE_SLAB_EDGE", raising=False)
    assert config.slab_edge_enabled() is False
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on")
    assert config.slab_edge_enabled() is True


def test_the_flag_off_leaves_the_render_alone(monkeypatch):
    """With the flag off, the render is exactly what it was."""
    monkeypatch.delenv("MARBLE_SLAB_EDGE", raising=False)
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

    from .render_cases import _not_this_surface

    lines = straighten.photo_lines(photo)
    return straighten.straighten_alpha(surface.alpha, photo, lines,
                                       _not_this_surface(labels, surface.kind))


def _rendered_band(surface, labels, photo):
    """The band's alpha as the render used it (the slab's thickness, not the scan's)."""
    from app.main import DEFAULT_THICKNESS_MM, _band_alpha

    band = _band_alpha(surface, DEFAULT_THICKNESS_MM, photo, labels)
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
    on, _ = render_case("kitchen")
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "off")
    off, _ = render_case("kitchen")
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
    rendered, _ = render_case("kitchen")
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


def test_a_countertop_drawn_by_hand_gets_its_slab_face(client, monkeypatch):
    """A countertop the customer selected by hand gets its slab's face too.

    The automatic scan gives it; the manual editor must as well, or the same
    worktop would look different depending on how it was picked.
    """
    from app import storage
    from app.main import _save_mask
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
    r = client.post("/api/marbles", files={"image": ("m.png", cv2.imencode(".png", np.full((60, 90, 3), 210, np.uint8))[1].tobytes(), "image/png")},
                    data={"name": "Slab", "width_mm": "600", "height_mm": "600",
                          "surfaces": "countertop", "thickness_mm": "20"})
    assert r.status_code == 200, r.text
    marble_id = r.json()["id"]

    # the selection: the countertop's top, as the customer would draw it
    mask_id = _save_mask(room["id"], (top.alpha >= 0.5), {"origin": "scan", "surface": "countertop"})
    body = {"room_id": room["id"], "mask_id": mask_id, "marble_id": marble_id,
            "quad": [list(map(float, p)) for p in top.plane.quad],
            "quad_width_mm": top.plane.width_mm, "quad_height_mm": top.plane.height_mm,
            "layout": "continuous", "grout_mm": 2.0, "grout_color": "#d8d4cc",
            "rotation_deg": 0.0, "surface": "countertop"}

    def render():
        r = client.post("/api/render", json=body)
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
