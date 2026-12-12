"""Intrinsic-decomposition shading: the module (no model is ever loaded) and its use in render."""
import threading

import numpy as np
import pytest

from app.pipeline import intrinsic
from app.pipeline.geometry import Plane
from app.pipeline.render import SRGB_GAMMA, render_surface
from app.pipeline.texture import TiledTexture

H, W = 300, 400


def _flat_scene(room_value=150):
    """A uniform room, a mask over most of it, a fronto-parallel plane at 1 mm per pixel
    and a uniform grey tile: the rendered tile's brightness is the lighting alone."""
    room = np.full((H, W, 3), room_value, np.uint8)
    mask = np.zeros((H, W), bool)
    mask[20:280, 20:380] = True
    plane = Plane(np.array([[20, 20], [380, 20], [380, 280], [20, 280]], np.float64), 360.0, 260.0)
    tex = TiledTexture(np.full((32, 32, 3), 180, np.uint8), px_per_mm=0.1)
    return room, mask, plane, tex


def _lum(img):
    return img.astype(np.float32).mean(-1)


def test_render_prints_shading_band_on_tile():
    room, mask, plane, tex = _flat_scene()
    shading = np.ones((H, W), np.float32)
    shading[130:170] = 0.3  # a shadow across the surface
    out = _lum(render_surface(room, mask, plane, tex, "matte", shading=shading))
    band, lit = out[140:160, 40:360].mean(), out[40:100, 40:360].mean()
    # Linear shading 0.3 is ~0.58 in sRGB.
    assert 0.45 < band / lit < 0.7
    plain = _lum(render_surface(room, mask, plane, tex, "matte"))
    assert plain[140:160, 40:360].mean() == pytest.approx(plain[40:100, 40:360].mean(), rel=0.02)


def test_render_shading_hides_old_surface_pattern():
    """The old surface (dark left half, bright right half) leaks through the blurred
    luminance; a flat decomposed shading keeps it off the new tile."""
    room, mask, plane, tex = _flat_scene()
    room[:, : W // 2] = 50
    room[:, W // 2:] = 210
    left, right = (slice(40, 260), slice(40, 180)), (slice(40, 260), slice(220, 360))

    old = _lum(render_surface(room, mask, plane, tex, "matte"))
    assert old[left].mean() / old[right].mean() < 0.85  # the old path leaks

    flat = np.ones((H, W), np.float32)
    new = _lum(render_surface(room, mask, plane, tex, "matte", shading=flat))
    assert new[left].mean() == pytest.approx(new[right].mean(), rel=0.01)
    assert new[25:275, 25:375].std() < 1.5


def test_thin_lines_in_shading_dropped_wide_shadow_kept():
    """Old grout lines the decomposition took for shading (5 mm) stay off the tile; a
    60 mm shadow keeps its depth."""
    room, mask, plane, tex = _flat_scene()
    shading = np.ones((H, W), np.float32)
    for x in range(40, 360, 50):
        shading[:, x:x + 5] = 0.4  # dark vertical grout lines
    shading[200:260] = 0.3  # shadow band
    out = _lum(render_surface(room, mask, plane, tex, "matte", shading=shading))
    lit = out[40:180, 30:370]
    assert lit.std() / lit.mean() < 0.01
    assert out[215:245, 30:370].mean() / lit.mean() == pytest.approx(0.3 ** (1 / SRGB_GAMMA), abs=0.04)


def test_shading_normalised_per_surface():
    """Only relative lighting within the surface matters: a surface whose shading is
    uniformly dark renders like a uniformly lit one."""
    room, mask, plane, tex = _flat_scene()
    a = render_surface(room, mask, plane, tex, "matte", shading=np.full((H, W), 0.2, np.float32))
    b = render_surface(room, mask, plane, tex, "matte", shading=np.full((H, W), 1.0, np.float32))
    assert np.abs(a.astype(int) - b).max() <= 1


def test_shading_factor_is_clipped():
    room, mask, plane, tex = _flat_scene()
    shading = np.ones((H, W), np.float32)
    shading[130:170] = 1e-4  # pitch black
    out = _lum(render_surface(room, mask, plane, tex, "matte", shading=shading))
    lit = out[40:100, 40:360].mean()
    assert out[145:155, 40:360].mean() / lit == pytest.approx(0.3, abs=0.03)


def test_cast_shadow_kept_and_checkerboard_dropped_with_ideal_shading():
    """Scene floor: checkerboard tiles and a cast shadow (light x 0.5). With its true
    shading the new tile shows the shadow at full depth and no checkerboard."""
    from . import synthetic as syn

    k = 0.5
    s = syn.Scene(shadow=(-400.0, 600.0, 2400.0, 3200.0, k))
    room_xz = np.array([[-1500.0, 4500.0], [1500.0, 4500.0], [1500.0, 1800.0], [-1500.0, 1800.0]])
    q = np.column_stack([room_xz, np.ones(4)]) @ s.floor_homography().T
    plane = Plane(q[:, :2] / q[:, 2:], 3000.0, 2700.0)
    tex = TiledTexture(np.full((32, 32, 3), 180, np.uint8), px_per_mm=0.1)
    linear = s.light ** SRGB_GAMMA  # the scene darkens sRGB values: linear light is that ^2.2
    out = _lum(render_surface(s.image, s.floor, plane, tex, "matte", shading=linear.astype(np.float32)))

    pts = s.points @ s.R  # room frame
    X, Z = pts[..., 0], pts[..., 2]
    floor = s.floor & (np.abs(X) < 1400) & (Z > 1900) & (Z < 4400)
    core = floor & (X > -300) & (X < 500) & (Z > 2500) & (Z < 3100)
    lit = floor & (s.light == 1.0)
    assert out[core].mean() / out[lit].mean() == pytest.approx(k, abs=0.04)
    checker = ((np.floor(X / s.tile) + np.floor(Z / s.tile)) % 2).astype(bool)
    assert abs(out[lit & checker].mean() - out[lit & ~checker].mean()) < 1.0


# ---------------------------------------------------------------- module


def test_decomposer_off(monkeypatch):
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    monkeypatch.setattr(intrinsic, "_decomposer", None)
    monkeypatch.setattr(intrinsic, "_failed", False)
    assert intrinsic.get_decomposer() is None


def test_marigold_is_on_by_default(monkeypatch):
    """The lighting model is on by default, and it is Marigold."""
    monkeypatch.delenv("MARBLE_INTRINSIC", raising=False)
    monkeypatch.setattr(intrinsic, "_decomposer", None)
    monkeypatch.setattr(intrinsic, "_failed", False)
    monkeypatch.setattr(intrinsic, "MarigoldDecomposer", lambda: "marigold")
    assert intrinsic.enabled() is True
    assert intrinsic.get_decomposer() == "marigold"


def test_another_models_cache_is_ignored(tmp_path, monkeypatch):
    """A map from before the model was recorded (an earlier model's) is ignored."""
    from app import storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setenv("MARBLE_INTRINSIC", "auto")
    intrinsic.save_shading("abc", np.ones((10, 12), np.float32))
    assert intrinsic.cached_model("abc") == "marigold"
    assert intrinsic.load_shading("abc") is not None and intrinsic.shading_key("abc") is not None

    (tmp_path / "scans" / "abc" / "shading.json").write_text('{"model": "intrinsic-v2"}', encoding="utf-8")
    assert intrinsic.load_shading("abc") is None and intrinsic.shading_key("abc") is None

    (tmp_path / "scans" / "abc" / "shading.json").unlink()  # a cache from before the record
    assert intrinsic.cached_model("abc") is None
    assert intrinsic.load_shading("abc") is None


def test_shading_cache_roundtrip(tmp_path, monkeypatch):
    from app import storage

    monkeypatch.setenv("MARBLE_INTRINSIC", "auto")
    monkeypatch.setattr(storage, "ROOT", tmp_path)
    assert intrinsic.load_shading("abc") is None
    s = np.linspace(0.2, 2.0, 12 * 10, dtype=np.float32).reshape(12, 10)
    intrinsic.save_shading("abc", s)
    assert intrinsic.shading_path("abc") == tmp_path / "scans" / "abc" / "shading.npy"
    got = intrinsic.load_shading("abc")
    assert got.dtype == np.float32 and got.shape == s.shape
    assert np.allclose(got, s, rtol=2e-3)


def test_off_ignores_cached_model_shading(tmp_path, monkeypatch):
    from app import storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setenv("MARBLE_INTRINSIC", "auto")
    intrinsic.save_shading("abc", np.ones((10, 12), np.float32))
    assert intrinsic.load_shading("abc") is not None
    assert intrinsic.shading_key("abc") is not None

    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    assert intrinsic.load_shading("abc") is None
    assert intrinsic.shading_key("abc") is None


def test_shading_map_cached_per_surface_and_key(monkeypatch):
    from app.pipeline import render

    monkeypatch.setattr(render, "_shading_cache", render.OrderedDict())
    calls = []
    original = render.decomposed_shading_map

    def counting(*a, **kw):
        calls.append(1)
        return original(*a, **kw)

    monkeypatch.setattr(render, "decomposed_shading_map", counting)
    room, mask, plane, tex = _flat_scene()
    shading = np.ones((H, W), np.float32)
    shading[130:170] = 0.3
    first = render_surface(room, mask, plane, tex, "matte", shading=shading, shading_key=("r", 1))
    again = render_surface(room, mask, plane, tex, "matte", 30.0, (5.0, 0.0), shading=shading, shading_key=("r", 1))
    assert len(calls) == 1  # a tile switch (rotation, offset, product) reuses the lighting
    assert np.array_equal(first, render_surface(room, mask, plane, tex, "matte", shading=shading))
    assert len(calls) == 2  # no key: no cache
    render_surface(room, mask, plane, tex, "matte", shading=shading, grout_mm=6.0, shading_key=("r", 1))
    render_surface(room, mask, plane, tex, "matte", shading=shading, shading_key=("r", 2))
    other = mask.copy()
    other[20:40] = False
    render_surface(room, other, plane, tex, "matte", shading=shading, shading_key=("r", 1))
    assert len(calls) == 5  # grout width, shading version and surface are all part of the key
    assert again.shape == first.shape


# ------------------------------------------------------------------ objects tiled over


def _board_scene():
    """The flat scene with a bright board lying on the surface (the user tiled over it):
    the decomposition takes part of its brightness for light, the photo shows it white."""
    room, mask, plane, tex = _flat_scene()
    board = np.zeros((H, W), bool)
    board[100:200, 120:280] = True
    room[board] = 245
    shading = np.ones((H, W), np.float32)
    shading[board] = 2.0
    return room, mask, plane, tex, board, shading


@pytest.mark.parametrize("decomposed", [True, False])
def test_object_tiled_over_does_not_show_through(decomposed):
    room, mask, plane, tex, board, shading = _board_scene()
    kw = {"shading": shading} if decomposed else {}
    ghost = _lum(render_surface(room, mask, plane, tex, "matte", **kw))
    on, around = ghost[130:170, 160:240].mean(), ghost[40:80, 40:360].mean()
    assert on / around > 1.04  # without telling: the board's brightness lights the tile
    out = _lum(render_surface(room, mask, plane, tex, "matte", covered=board, **kw))
    on, around = out[130:170, 160:240].mean(), out[40:80, 40:360].mean()
    assert on / around == pytest.approx(1.0, abs=0.03)
    edge = out[100:200, 115:125].mean() / around  # no seam where the board's outline was
    assert edge == pytest.approx(1.0, abs=0.04)


def test_covered_fill_follows_the_light_around():
    # A shadow on one side of the board continues under it smoothly, a lit side stays lit.
    room, mask, plane, tex, board, shading = _board_scene()
    shading[:, :150] *= 0.4
    out = _lum(render_surface(room, mask, plane, tex, "matte", shading=shading, covered=board))
    dark, lit = out[40:80, 40:120].mean(), out[40:80, 300:360].mean()
    under_left, under_right = out[140:160, 125:140].mean(), out[140:160, 260:275].mean()
    assert under_left < 0.8 * under_right
    assert abs(under_left - dark) < abs(under_left - lit)
    assert abs(under_right - lit) < abs(under_right - dark)


def test_covered_is_part_of_the_lighting_cache_key():
    room, mask, plane, tex, board, shading = _board_scene()
    a = render_surface(room, mask, plane, tex, "matte", shading=shading, shading_key=("b", 1))
    b = render_surface(room, mask, plane, tex, "matte", shading=shading, shading_key=("b", 1), covered=board)
    assert not np.array_equal(a, b)


def test_covered_object_takes_its_rim_and_cast_shadow_along():
    # The board's cast shadow lies just outside its label; tiled over, it must not print.
    room, mask, plane, tex, board, shading = _board_scene()
    shading[200:203, 120:280] = 0.5
    out = _lum(render_surface(room, mask, plane, tex, "matte", shading=shading, covered=board))
    around = out[40:80, 40:360].mean()
    assert out[200:203, 140:260].mean() / around == pytest.approx(1.0, abs=0.04)


def test_an_object_that_is_most_of_the_surface_keeps_its_own_light():
    # Cladding a box: the customer added the object itself, so its faces and edges
    # (one side in shade) must light the tile; filling from the rim flattened it.
    room, mask, plane, tex, _, shading = _board_scene()
    box = mask.copy()
    box[:, :8] = box[:, -8:] = box[:8, :] = box[-8:, :] = False  # all but a thin rim
    shade = box.copy()
    shade[:, 200:] = False  # the box's side face, in shade; the rim around stays lit
    shading[shade] *= 0.4
    out = _lum(render_surface(room, mask, plane, tex, "matte", shading=shading, covered=box))
    assert out[100:200, 60:160].mean() < 0.8 * out[100:200, 240:340].mean()


def _two_faces():
    """Two faces of one clad object side by side: the left one in shade (0.4 of the light)."""
    room, mask, plane, tex = _flat_scene()
    left, right = mask.copy(), mask.copy()
    left[:, 200:] = False
    right[:, :200] = False
    shading = np.ones((H, W), np.float32)
    shading[left] = 0.4
    return room, mask, left, right, plane, tex, shading


@pytest.mark.parametrize("decomposed", [True, False])
def test_faces_of_one_object_share_one_light_reference(decomposed):
    # Each face alone is lit relative to its own median, so a face in shade comes out as
    # bright as the front; with the object as the reference it stays darker.
    room, mask, left, right, plane, tex, shading = _two_faces()
    if not decomposed:  # the photo's own light: the shaded face is darker in the photo
        room = room.astype(np.float32)
        room[left] *= 0.4
        room = room.astype(np.uint8)
    kw = {"shading": shading} if decomposed else {}
    alone_l = _lum(render_surface(room, left, plane, tex, "matte", **kw))[60:240, 60:160].mean()
    alone_r = _lum(render_surface(room, right, plane, tex, "matte", **kw))[60:240, 240:340].mean()
    assert alone_l / alone_r == pytest.approx(1.0, abs=0.05)
    ref_l = _lum(render_surface(room, left, plane, tex, "matte", light_ref=mask, **kw))[60:240, 60:160].mean()
    ref_r = _lum(render_surface(room, right, plane, tex, "matte", light_ref=mask, **kw))[60:240, 240:340].mean()
    expected = 0.4 ** (1 / 2.2) if decomposed else 0.4 ** 0.8
    assert ref_l / ref_r == pytest.approx(expected, abs=0.06)


def test_the_light_reference_is_part_of_the_lighting_cache_key():
    room, mask, left, _, plane, tex, shading = _two_faces()
    a = render_surface(room, left, plane, tex, "matte", shading=shading, shading_key=("r", 1))
    b = render_surface(room, left, plane, tex, "matte", shading=shading, shading_key=("r", 1), light_ref=mask)
    assert not np.array_equal(a, b)


def test_a_glossy_face_of_a_clad_object_has_no_mirror_image():
    # A glossy tile mirrors the photo beyond the surface's far edge (right for a floor).
    # On a face of a clad object that is the bare wall above the object: it bleached the
    # face. `reflect=False` leaves it out.
    room, mask, plane, tex = _flat_scene(room_value=40)
    room[:20] = 250  # bright, bare wall above the face
    with_mirror = _lum(render_surface(room, mask, plane, tex, "polished"))
    without = _lum(render_surface(room, mask, plane, tex, "polished", reflect=False))
    matte = _lum(render_surface(room, mask, plane, tex, "matte"))
    top = (slice(22, 40), slice(60, 340))
    assert with_mirror[top].mean() > without[top].mean() + 3
    assert np.array_equal(without, matte)


class _FakeMarigold:
    """Stands in for diffusers' MarigoldIntrinsicsPipeline (no download)."""

    target_properties = {"target_names": ["albedo", "shading", "residual"]}

    def __call__(self, rgb, generator=None, output_type="np"):
        h, w = rgb.shape[:2]
        pred = np.zeros((3, h // 2, w // 2, 3), np.float32)
        pred[1] = 0.4  # the shading target, up to scale
        pred[1, :, : w // 4] = 0.2  # the left half is in shadow
        pred[0] = 9.0  # albedo and residual must not be mistaken for the light
        pred[2] = 9.0

        class Out:
            prediction = pred
        return Out()


def test_marigold_shading_full_size_and_normalised():
    d = intrinsic.MarigoldDecomposer(pipe=_FakeMarigold())
    img = np.full((40, 60, 3), 128, np.uint8)
    shd = d.shading(img)
    assert shd.shape == (40, 60) and shd.dtype == np.float32
    assert (shd > 0).all()
    assert np.median(shd) == pytest.approx(1.0, abs=0.01)
    assert shd[:, :10].mean() < shd[:, -10:].mean()  # the shadow is kept, from the shading target
