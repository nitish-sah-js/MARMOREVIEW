"""The sharpness metric: it has to mean what it says, or the experiment means nothing.

The metric compares the render with the *same texture* resampled to the density
the surface is rendered at (see `pipeline/sharpness.py`). Three things are
pinned here:

- on a texture that is rendered as it is, the ratio is 1 (the metric does not
  invent or lose detail on its own);
- a blur lowers the ratio, and a bigger blur lowers it more (the metric is
  ordered by the blur, so a difference between two renders means a difference
  in sharpness);
- the plane a homography describes can be read back out of it (the metric's
  depth split, and the manual editor's slab edge, both need it).
"""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.pipeline import geometry, render, sharpness
from app.pipeline.geometry import Plane
from app.pipeline.texture import build_texture


def _checker(size: int = 512, period: int = 16) -> np.ndarray:
    ys, xs = np.mgrid[0:size, 0:size]
    on = ((xs // period) + (ys // period)) % 2 == 0
    img = np.where(on, 230, 40).astype(np.uint8)
    return np.dstack([img, img, img])


def _fronto_parallel() -> tuple[Plane, tuple[int, int, int, int], tuple[int, int]]:
    """A plane square to the camera, covering the whole picture."""
    shape = (600, 800)
    quad = [(0, 0), (800, 0), (800, 600), (0, 600)]
    return Plane(np.array(quad, np.float64), 1000.0, 750.0, "quad", 1000.0), shape, (0, 0, 800, 600)


def _texture() -> "object":
    return build_texture(_checker(), 200.0, 200.0, "continuous", 0.0, (0, 0, 0))


def test_the_metric_is_one_on_an_unblurred_texture():
    """The render is the texture itself: the ratio must be 1."""
    plane, shape, bbox = _fronto_parallel()
    texture = _texture()
    sampled, _, _ = render.sample_plane(plane, texture, shape, bbox, mip="aniso")
    mask = np.ones(shape, bool)
    report = sharpness.measure(sampled, mask, plane, texture, bbox)
    assert report["regions"]["near"]["ratio"] == pytest.approx(1.0, abs=0.05)
    assert report["regions"]["far"]["ratio"] == pytest.approx(1.0, abs=0.05)


def test_the_metric_is_ordered_by_the_blur():
    """A bigger blur must lower the ratio, and lower it every time."""
    plane, shape, bbox = _fronto_parallel()
    texture = _texture()
    sampled, _, _ = render.sample_plane(plane, texture, shape, bbox, mip="aniso")
    mask = np.ones(shape, bool)
    ratios = []
    for sigma in (0.0, 0.6, 1.2, 2.4):
        blurred = cv2.GaussianBlur(sampled, (0, 0), sigma) if sigma else sampled
        report = sharpness.measure(blurred, mask, plane, texture, bbox)
        ratios.append(report["regions"]["near"]["ratio"])
    assert ratios[0] == pytest.approx(1.0, abs=0.05)
    for a, b in zip(ratios, ratios[1:]):
        assert b < a, ratios


def test_the_metric_sees_a_sharpening():
    """The other way round: a sharpened texture must score higher."""
    plane, shape, bbox = _fronto_parallel()
    texture = _texture()
    sampled, _, _ = render.sample_plane(plane, texture, shape, bbox, mip="aniso")
    mask = np.ones(shape, bool)
    blurred = cv2.GaussianBlur(sampled, (0, 0), 1.0)
    sharp = cv2.addWeighted(sampled, 1.6, blurred, -0.6, 0)
    low = sharpness.measure(blurred, mask, plane, texture, bbox)["regions"]["near"]["ratio"]
    high = sharpness.measure(sharp, mask, plane, texture, bbox)["regions"]["near"]["ratio"]
    assert high > low


def test_the_depth_map_splits_the_surface():
    """With a depth map, the surface's pixels are split by their distance."""
    plane, shape, bbox = _fronto_parallel()
    texture = _texture()
    depth = np.zeros(shape, np.float32)
    depth[300:, :] = 3000.0   # the far half
    depth[:300, :] = 1000.0   # the near half
    mask = np.ones(shape, bool)
    report = sharpness.measure(np.zeros((*shape, 3), np.uint8), mask, plane, texture, bbox,
                               depth=depth)
    # the near third must be the top of the picture (the small depth)
    assert report["regions"]["near"]["pixels"] > 0
    thirds = sharpness._thirds(plane, mask, texture, bbox, 3, depth)
    # the picture is 600 rows: 300 near (the top), 300 far (the bottom); the
    # thirds are 200 rows each, so the near one is the top 200 and the far one
    # the bottom 200.
    assert thirds[0][:200].all() and not thirds[0][200:].any()
    assert thirds[2][400:].all() and not thirds[2][:400].any()
