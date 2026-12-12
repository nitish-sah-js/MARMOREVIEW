"""The Depth Anything 3 geometry (`MARBLE_GEOMETRY=da3`): its depth turned into the
room's points, and the switch that picks it. No model is loaded."""
import numpy as np
import pytest

from app.pipeline import depth


def test_metric_depth_uses_the_focal_at_the_networks_resolution():
    """DA3-Metric's depth is focal * output / 300 with the focal in pixels of the image
    it saw (504 px), not of the photo: on a real room the photo's focal gave 6.3 m, the
    network's 1.98 m, and MoGe 1.95 m."""
    out = np.full((50, 40), 3.0, np.float32)  # the network's raw output
    pts, valid = depth.da3_points(out, focal_px=800.0, width=400, height=500, stride=10)
    # 800 px on a 400 px wide photo is 80 px on the 40 px wide output: 80 * 3 / 300 m
    assert np.allclose(pts[..., 2], 800.0)  # mm
    assert valid.all()


def test_points_are_on_the_photos_pixel_grid():
    """points[i, j] belongs to photo pixel (j * stride, i * stride), as MoGe's do."""
    w, h, f, stride = 400, 300, 350.0, 8
    out = np.full((30, 40), 300.0 / (f * 40 / w), np.float32)  # 1 m everywhere
    pts, _ = depth.da3_points(out, focal_px=f, width=w, height=h, stride=stride)
    assert pts.shape == (len(range(0, h, stride)), len(range(0, w, stride)), 3)
    i, j = 5, 30
    u, v = j * stride, i * stride
    assert pts[i, j, 0] == pytest.approx((u - (w - 1) / 2) * 1000.0 / f, rel=1e-4)
    assert pts[i, j, 1] == pytest.approx((v - (h - 1) / 2) * 1000.0 / f, rel=1e-4)


def test_a_slanted_floor_stays_a_plane():
    """Depth that is a plane in the network's image is a plane in the points."""
    w, h, f = 320, 240, 300.0
    pw, ph = 160, 120
    fp = f * pw / w
    ys, xs = np.mgrid[0:ph, 0:pw].astype(np.float64)
    # the plane y = 1.5 m (a floor 1.5 m below the camera): z = 1.5 * f / (v - cy)
    v = ys - (ph - 1) / 2
    z = np.where(v > 5, 1.5 * fp / np.maximum(v, 1e-6), np.nan)
    out = (z * 300.0 / fp).astype(np.float32)
    pts, valid = depth.da3_points(out, focal_px=f, width=w, height=h, stride=4)
    floor = pts[valid & (np.arange(pts.shape[0])[:, None] * 4 > h * 0.7)]
    assert len(floor) > 100
    assert np.allclose(floor[:, 1], 1500.0, rtol=0.03)


def test_invalid_depth_is_not_valid():
    out = np.full((20, 20), 2.0, np.float32)
    out[:5] = np.nan
    out[5:8] = 0.0
    _, valid = depth.da3_points(out, focal_px=200.0, width=200, height=200, stride=10)
    assert not valid[:3].any() and valid[-5:].all()


@pytest.fixture
def fresh(monkeypatch):
    monkeypatch.setattr(depth, "_estimator", None)
    monkeypatch.setattr(depth, "_failed", False)


def test_the_switch_picks_depth_anything_3(monkeypatch, fresh):
    made = []

    class FakeDa3:
        name = "da3"

        def __init__(self):
            made.append("da3")

    monkeypatch.setenv("MARBLE_GEOMETRY", "da3")
    monkeypatch.setattr(depth, "Da3Estimator", FakeDa3)
    monkeypatch.setattr(depth, "MogeEstimator", lambda: pytest.fail("MoGe loaded"))
    assert depth.get_estimator().name == "da3" and made == ["da3"]


def test_moge_stays_the_default(monkeypatch, fresh):
    monkeypatch.delenv("MARBLE_GEOMETRY", raising=False)
    monkeypatch.setattr(depth, "Da3Estimator", lambda: pytest.fail("DA3 loaded"))
    monkeypatch.setattr(depth, "MogeEstimator", lambda: type("M", (), {"name": "moge2"})())
    assert depth.get_estimator().name == "moge2"


def test_the_model_ids_are_the_apache_licensed_ones():
    """DA3-Large / Giant / Nested are CC BY-NC 4.0; Metric-Large and Base are Apache-2.0."""
    assert depth.DA3_METRIC_ID == "depth-anything/DA3METRIC-LARGE"
    assert depth.DA3_FOCAL_ID == "depth-anything/DA3-BASE"
