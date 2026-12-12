import numpy as np
import pytest

from app.pipeline import geometry
from app.pipeline.render import render_surface
from app.pipeline.texture import build_texture, make_seamless

from . import synthetic as syn


# ------------------------------------------------------------------ texture


def test_straight_texture_is_real_world_scale():
    tex = build_texture(syn.make_marble(), 600, 300, "straight", grout_mm=0, repeats=4)
    h, w = tex.image.shape[:2]
    assert w == pytest.approx(4 * 600 * tex.px_per_mm, abs=1)
    assert h == pytest.approx(4 * 300 * tex.px_per_mm, abs=1)


def test_grout_painted_on_joints():
    tex = build_texture(syn.make_marble(), 600, 600, "straight", grout_mm=6, grout_color=(10, 20, 30))
    assert tuple(tex.image[5, 0]) == (10, 20, 30)  # joint at x=0
    mid = round(300 * tex.px_per_mm)
    assert tuple(tex.image[mid, mid]) != (10, 20, 30)


def test_staggered_period_is_two_rows():
    tex = build_texture(syn.make_marble(), 600, 600, "staggered", repeats=3)
    assert tex.image.shape[0] % 2 == 0


def test_seamless_wraps_smoothly():
    img = syn.make_marble(size=256)
    s = make_seamless(img).astype(np.float32)
    wrap = np.abs(s[:, 0] - s[:, -1]).mean()
    inner = np.abs(s[:, 1:] - s[:, :-1]).mean()
    assert wrap < 3 * inner + 1


def test_continuous_texture_has_no_joints():
    """A continuous slab is one seamless sheet: no grout is painted on it.

    The browser's grid preview mirrors this (homography.gridSegments draws no
    joints for a continuous layout), so both are pinned here.
    """
    marble = syn.make_marble()
    straight = build_texture(marble, 600, 600, "straight", grout_mm=8, grout_color=(0, 0, 0))
    cont = build_texture(marble, 600, 600, "continuous", grout_mm=8, grout_color=(0, 0, 0))
    # The straight layout paints its joints in the grout colour...
    assert (straight.image == 0).all(axis=2).any(), "the straight layout has no grout"
    # ...a continuous slab has none at all.
    assert not (cont.image == 0).all(axis=2).any(), "the continuous layout painted grout"


def test_staggered_texture_shifts_every_other_row():
    """The odd rows of a staggered layout are half a tile in (the browser draws
    the same joints: homography.gridSegments)."""
    side = 512
    slab = np.full((side, side, 3), 210, np.uint8)
    tex = build_texture(slab, 600, 600, "staggered", grout_mm=8, grout_color=(0, 0, 0))
    img, px = tex.image, tex.px_per_mm

    def joint_at(u_mm: float, v_mm: float) -> bool:
        tx = int((u_mm * px) % img.shape[1])
        ty = int((v_mm * px) % img.shape[0])
        return bool(img[ty, tx].max() < 120)

    assert joint_at(0, 300) and joint_at(600, 300), "the first row's joints are on the tile's edge"
    assert joint_at(300, 900) and not joint_at(0, 900), "the second row is half a tile in"


# ------------------------------------------------------------------ geometry


def test_rectangle_aspect_recovered_from_perspective():
    Hm = syn.floor_homography()
    rect = np.array([[-1000, -4000, 1], [1000, -4000, 1], [1000, -3000, 1], [-1000, -3000, 1]])
    q = rect @ Hm.T
    quad = q[:, :2] / q[:, 2:]
    assert geometry.rectangle_aspect(quad, syn.F, syn.W, syn.H) == pytest.approx(2.0, rel=0.02)


def test_horizontal_plane_horizon():
    Hm = syn.floor_homography()
    far = Hm @ [0, -1e7, 1]
    assert far[1] / far[2] == pytest.approx(syn.HORIZON_Y, abs=1)


def test_vanishing_point_on_synthetic_floor():
    img, mask = syn.make_room()
    vp = geometry.detect_vanishing_point(img)
    assert vp is not None
    assert vp[0] == pytest.approx(syn.VP_X, abs=25)
    assert vp[1] == pytest.approx(syn.HORIZON_Y, abs=15)


def test_auto_floor_plane_matches_true_perspective():
    img, mask = syn.make_room()
    plane = geometry.auto_plane(img, mask, "floor", syn.F)
    # Auto quad corners must lie on the true floor and keep the true tile shape:
    # map them back to the true floor plane and check it is a rectangle.
    inv = np.linalg.inv(syn.floor_homography())
    q = np.column_stack([plane.quad, np.ones(4)]) @ inv.T
    uv = q[:, :2] / q[:, 2:]
    widths = np.linalg.norm(uv[1] - uv[0]), np.linalg.norm(uv[2] - uv[3])
    heights = np.linalg.norm(uv[3] - uv[0]), np.linalg.norm(uv[2] - uv[1])
    assert widths[0] == pytest.approx(widths[1], rel=0.05)
    assert heights[0] == pytest.approx(heights[1], rel=0.05)
    assert plane.width_mm == pytest.approx(widths[0], rel=0.05)
    assert plane.height_mm == pytest.approx(heights[0], rel=0.05)


def test_wall_plane_is_fronto_parallel_box():
    mask = np.zeros((400, 600), bool)
    mask[50:300, 100:500] = True
    plane = geometry.auto_plane(np.zeros((400, 600, 3), np.uint8), mask, "wall", 450)
    assert plane.width_mm / plane.height_mm == pytest.approx(400 / 250, rel=0.05)


# ------------------------------------------------------------------ render


def test_render_only_changes_masked_surface():
    img, mask = syn.make_room()
    plane = geometry.auto_plane(img, mask, "floor", syn.F)
    tex = build_texture(syn.make_marble(), 800, 800, "straight")
    out = render_surface(img, mask, plane, tex, "polished")
    assert out.shape == img.shape
    near = np.zeros_like(mask)
    ys, xs = np.nonzero(mask)
    near[max(0, ys.min() - 3):, :] = True
    outside = ~near
    assert np.array_equal(out[outside], img[outside])
    sofa = (slice(440, 590), slice(130, 370))
    assert np.abs(out[sofa].astype(int) - img[sofa]).max() <= 2
    assert np.abs(out[mask].astype(int) - img[mask]).mean() > 20


# ------------------------------------------------------------------ segmentation


def test_pick_surface_prefers_whole_floor_over_single_tile():
    from app.pipeline.segment import pick_surface_mask

    masks = np.zeros((3, 100, 100), bool)
    masks[0, 80:90, 40:50] = True  # one tile, very confident
    masks[1, 70:100, 20:80] = True
    masks[2, 50:100, :] = True  # whole floor, low confidence
    assert np.array_equal(pick_surface_mask(masks, np.array([0.98, 0.26, 0.06])), masks[2])
    masks[2, :, :] = True  # whole photo: reject
    assert np.array_equal(pick_surface_mask(masks, np.array([0.98, 0.26, 0.06])), masks[1])
