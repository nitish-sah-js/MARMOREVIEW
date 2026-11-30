"""Mapping model against ray-cast scenes with known camera and room geometry."""
import numpy as np
import pytest

from app.pipeline import geometry

from .synthetic import Scene


def _angle_deg(a, b):
    return np.degrees(np.arccos(np.clip(abs(np.dot(a, b)) / np.linalg.norm(a) / np.linalg.norm(b), -1, 1)))


def _assert_floor_rectangle(scene: Scene, plane: geometry.Plane, rel: float):
    """The quad must be the image of a real rectangle of plane.width_mm x plane.height_mm."""
    uv = scene.to_floor(plane.quad)
    widths = np.linalg.norm(uv[1] - uv[0]), np.linalg.norm(uv[2] - uv[3])
    heights = np.linalg.norm(uv[3] - uv[0]), np.linalg.norm(uv[2] - uv[1])
    assert widths[0] == pytest.approx(widths[1], rel=rel)
    assert heights[0] == pytest.approx(heights[1], rel=rel)
    assert plane.width_mm == pytest.approx(widths[0], rel=rel)
    assert plane.height_mm == pytest.approx(heights[0], rel=rel)


@pytest.mark.parametrize("roll", [-6.0, 0.0, 5.0])
def test_vanishing_points_recover_pitch_and_roll(roll):
    s = Scene(pitch_deg=28, roll_deg=roll, yaw_deg=15)
    cam = geometry.estimate_camera(s.image, s.floor, "floor", s.f)
    assert cam.source == "vanishing"
    assert _angle_deg(cam.down, s.down) < 1.0


def test_focal_from_vanishing_points_without_exif():
    s = Scene(f=1000.0, pitch_deg=30, roll_deg=3, yaw_deg=20)
    cam = geometry.estimate_camera(s.image, s.floor, "floor", geometry.default_focal(s.w, s.h), focal_known=False)
    assert cam.focal_from_vp
    assert cam.f == pytest.approx(1000.0, rel=0.1)


def test_auto_floor_with_roll_is_true_rectangle():
    s = Scene(pitch_deg=25, roll_deg=5, yaw_deg=20)
    plane = geometry.auto_plane(s.image, s.floor, "floor", s.f)
    assert plane.source == "vanishing"
    assert geometry.quad_is_valid(plane.quad)
    _assert_floor_rectangle(s, plane, rel=0.05)


def test_auto_wall_recovers_angled_wall():
    s = Scene(pitch_deg=5, roll_deg=0, yaw_deg=25, wall_z=3500)
    plane = geometry.auto_plane(s.image, s.wall, "wall", s.f)
    assert geometry.quad_is_valid(plane.quad)
    K = geometry.intrinsics(s.f, s.w, s.h)
    # The quad's homography must describe a plane parallel to the true wall.
    M = np.linalg.inv(K) @ plane.homography()
    normal = np.cross(M[:, 0], M[:, 1])
    assert _angle_deg(normal, s.wall_normal) < 3.0


@pytest.mark.parametrize("cam_h", [1000.0, 1400.0, 1700.0])
def test_plane_from_points_gets_true_scale(cam_h):
    s = Scene(cam_h=cam_h, pitch_deg=30, roll_deg=4, yaw_deg=10)
    rng = np.random.default_rng(1)
    pts = s.points[s.floor]
    pts = pts * (1 + rng.normal(0, 0.004, (len(pts), 1)))  # depth noise
    plane = geometry.auto_plane(s.image, s.floor, "floor", s.f, points=pts)
    assert plane.source == "points"
    _assert_floor_rectangle(s, plane, rel=0.03)


def test_plane_from_points_rejects_wrong_surface():
    s = Scene(pitch_deg=5, yaw_deg=25, wall_z=3500)
    # Points of a vertical wall cannot be a floor: falls back to vanishing points.
    plane = geometry.auto_plane(s.image, s.wall, "floor", s.f, points=s.points[s.wall])
    assert plane.source != "points"


def test_fit_plane_ignores_outliers():
    rng = np.random.default_rng(0)
    xz = rng.uniform(-2000, 2000, (3000, 2))
    pts = np.column_stack([xz[:, 0], np.full(3000, 1400.0), xz[:, 1] + 3000])
    pts[:600] = rng.uniform(-2000, 4000, (600, 3))  # furniture / bad depth
    normal, distance, inliers = geometry.fit_plane(pts)
    assert _angle_deg(normal, [0, 1, 0]) < 0.5
    assert distance == pytest.approx(1400, rel=0.01)
    assert inliers == pytest.approx(0.8, abs=0.03)


def test_quad_validation():
    good = [[0, 0], [10, 0], [10, 10], [0, 10]]
    assert geometry.quad_is_valid(good)
    assert not geometry.quad_is_valid([[0, 0], [10, 10], [10, 0], [0, 10]])  # crossed
    assert not geometry.quad_is_valid(good[::-1])  # mirrored
    assert not geometry.quad_is_valid([[0, 0], [10, 0], [2, 2], [0, 10]])  # concave
    assert not geometry.quad_is_valid([[0, 0], [100, 0], [100, 100], [99, 98]])  # sliver corner
    assert not geometry.quad_is_valid([[0, 0], [100, 0], [100, 100], [96, 100]])  # tiny edge
    assert geometry.quad_is_valid([[300, 100], [700, 160], [900, 700], [100, 690]])  # strong perspective


def test_a_thin_edge_on_worktop_gets_a_usable_quad():
    """A worktop seen nearly edge-on in a small photo is a strip a few pixels tall.

    The quad is only where the tile grid is placed (the alpha decides where the tile
    goes), so it may reach beyond the strip; it used to shrink until it was a 28 x 2 px
    sliver that `quad_is_valid` rejected, and the scan dropped the countertop."""
    h = w = 554
    mask = np.zeros((h, w), bool)
    mask[320:326, 40:460] = True  # 6 px tall, on a level plane 362 mm below the camera
    plane = geometry.plane_from_fit(np.zeros((h, w, 3), np.uint8), mask, "countertop", 500.0,
                                    np.array([0.0, 1.0, 0.0]), 362.0, grid_dir=np.array([0.0, 0.0, 1.0]))
    assert plane is not None
    q = plane.quad
    assert geometry.quad_is_valid(q)
    assert (q >= 0).all() and (q[:, 0] <= w).all() and (q[:, 1] <= h).all()
    # the tile grid still sits on the strip
    assert q[:, 0].min() < 250 < q[:, 0].max() and q[:, 1].min() <= 326 and q[:, 1].max() >= 320


def test_a_box_top_near_the_camera_gets_a_quad_when_asked():
    """The top of a box the customer clads can be a hand's width below the camera, and
    its side steeper than any wall: `plausible=False` places the grid anyway."""
    h = w = 554
    mask = np.zeros((h, w), bool)
    mask[320:360, 140:420] = True
    args = (np.zeros((h, w, 3), np.uint8), mask, "countertop", 500.0, np.array([0.0, 1.0, 0.0]), 150.0)
    kw = {"grid_dir": np.array([0.0, 0.0, 1.0])}
    assert geometry.plane_from_fit(*args, **kw) is None  # 150 mm below: not a room's floor
    plane = geometry.plane_from_fit(*args, plausible=False, **kw)
    assert plane is not None and geometry.quad_is_valid(plane.quad)
    steep = np.array([0.0, -0.7, 0.714])
    steep /= np.linalg.norm(steep)
    wall_args = (np.zeros((h, w, 3), np.uint8), mask, "wall", 500.0, steep, 900.0)
    down = np.array([0.0, 1.0, 0.0])
    assert geometry.plane_from_fit(*wall_args, down=down) is None
    assert geometry.plane_from_fit(*wall_args, down=down, plausible=False) is not None
