"""The reference renders: the render path must not change by accident.

The slab-edge work changes `render.py` and the geometry that feeds it. The
reference images in `tests/reference/` are the ordinary render; the folders next
to it hold the same scenes as each variant of `render_cases.VARIANTS` renders
them (a profile, a thick slab with an overhang, the rollback with the edge off). A change that is meant to
alter the output shows up here at once, with the number of pixels that moved.

Freeze them again (after a deliberate change) with:

    cd backend && .venv/Scripts/python scripts/freeze_reference.py --update
"""
from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.pipeline import config, render, straighten
from app.pipeline.geometry import Plane
from app.pipeline.texture import build_texture

from .render_cases import CASES, VARIANTS, render_case

REFERENCE_DIR = Path(__file__).resolve().parent / "reference"
SWITCHES = ("MARBLE_SLAB_EDGE", "MARBLE_GLOSS", "MARBLE_SHADING_MODE", "MARBLE_MIP", "MARBLE_FLOOR_RECLAIM",
            "MARBLE_WALL_MERGE_GUARD", "MARBLE_SKIRTING", "MARBLE_BENT_WALL_MERGE", "MARBLE_WALL_TOPS",
            "MARBLE_SEAM_ENDS")


@pytest.fixture(autouse=True)
def default_switches(monkeypatch):
    """The references show the default behaviour, so the switches must be clear."""
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)


def _reference(name: str) -> np.ndarray | None:
    path = REFERENCE_DIR / f"{name}.png"
    if not path.exists():
        return None
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def _assert_matches_reference(name: str, want: np.ndarray, got: np.ndarray, label: str):
    assert got.shape == want.shape, f"{label}: the render changed size"
    diff = np.abs(got.astype(np.int16) - want.astype(np.int16))
    if diff.max():
        moved = int((diff.max(axis=2) > 0).sum())
        pytest.fail(
            f"{label}: the render differs from the reference in {moved} px "
            f"(max {diff.max()}). If the change is deliberate, re-freeze with "
            f"scripts/freeze_reference.py --update."
        )


@pytest.mark.parametrize("name", sorted(CASES))
def test_render_matches_the_reference(name):
    """The default render is the one that was frozen."""
    want = _reference(name)
    if want is None:
        pytest.skip(f"no reference image for {name} (run scripts/freeze_reference.py)")
    got, _ = render_case(name)
    _assert_matches_reference(name, want, got, name)


@pytest.mark.parametrize("variant", sorted(v for v in VARIANTS if v != "default"))
@pytest.mark.parametrize("name", sorted(CASES))
def test_slab_edge_matches_the_reference(name, variant, monkeypatch):
    """The slab edge has its own references: its tone, corner, profile, thickness
    and overhang matter."""
    path = REFERENCE_DIR / variant / f"{name}.png"
    want = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR) if path.exists() else None
    if want is None:
        pytest.skip(f"no {variant} reference for {name} (run scripts/freeze_reference.py --update)")
    kwargs, slab_edge = VARIANTS[variant]
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on" if slab_edge else "off")
    got, _ = render_case(name, **kwargs)
    _assert_matches_reference(name, want, got, f"{variant}/{name}")


def _checker(size: int = 512, period: int = 16) -> np.ndarray:
    """A checker with sharp edges: the sampling's sharpness is measurable on it."""
    ys, xs = np.mgrid[0:size, 0:size]
    on = ((xs // period) + (ys // period)) % 2 == 0
    img = np.where(on, 230, 40).astype(np.uint8)
    return np.dstack([img, img, img])


def _plane(quad) -> Plane:
    """A plane with the given quad, 1000 x 750 mm."""
    return Plane(np.array(quad, np.float64), 1000.0, 750.0)


def test_aniso_is_identical_on_a_fronto_parallel_surface(monkeypatch):
    """A surface square to the camera has no anisotropy: aniso must not change it."""
    texture = build_texture(_checker(), 200.0, 200.0, "continuous", 0.0, (0, 0, 0))
    # The quad covers the whole picture, so every pixel of it is on the surface
    # (outside the quad the plane's coordinates are meaningless).
    plane = _plane([(0, 0), (800, 0), (800, 600), (0, 600)])
    shape = (600, 800)
    monkeypatch.setenv("MARBLE_MIP", "tri")
    tri, _, _ = render.sample_plane(plane, texture, shape, (0, 0, 800, 600))
    monkeypatch.setenv("MARBLE_MIP", "aniso")
    aniso, _, _ = render.sample_plane(plane, texture, shape, (0, 0, 800, 600))
    assert np.abs(tri.astype(np.float32) - aniso.astype(np.float32)).max() < 1e-4


def test_aniso_keeps_more_detail_on_a_grazing_surface(monkeypatch):
    """Seen at a grazing angle, the isotropic sampler blurs across the surface;
    the anisotropic one must keep more of the pattern's energy there."""
    texture = build_texture(_checker(), 200.0, 200.0, "continuous", 0.0, (0, 0, 0))
    # A surface receding steeply: its rows map to long stretches of the texture.
    plane = _plane([(100, 80), (500, 80), (900, 560), (100, 560)])
    shape = (600, 800)
    monkeypatch.setenv("MARBLE_MIP", "tri")
    tri, _, _ = render.sample_plane(plane, texture, shape, (0, 0, 800, 600))
    monkeypatch.setenv("MARBLE_MIP", "aniso")
    aniso, _, _ = render.sample_plane(plane, texture, shape, (0, 0, 800, 600))
    energy = lambda img: float(np.abs(cv2.Laplacian(img[..., 0], cv2.CV_32F)).mean())
    assert energy(aniso) > energy(tri)


def test_gloss_off_removes_the_reflection(monkeypatch):
    """MARBLE_GLOSS=off must change a polished surface's render."""
    img, _ = render_case("kitchen")
    monkeypatch.setenv("MARBLE_GLOSS", "off")
    off, _ = render_case("kitchen")
    assert not np.array_equal(img, off)


def test_flat_shading_changes_the_render(monkeypatch):
    """MARBLE_SHADING_MODE=flat lights the tile evenly: the render must change."""
    img, _ = render_case("kitchen")
    monkeypatch.setenv("MARBLE_SHADING_MODE", "flat")
    flat, _ = render_case("kitchen")
    assert not np.array_equal(img, flat)


def test_switches_read_the_environment(monkeypatch):
    assert config.slab_edge_enabled() is True
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "off")
    assert config.slab_edge_enabled() is False
    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on")
    assert config.slab_edge_enabled() is True
    assert config.gloss_multiplier() == 1.0
    monkeypatch.setenv("MARBLE_GLOSS", "off")
    assert config.gloss_multiplier() == 0.0
    monkeypatch.setenv("MARBLE_GLOSS", "0.5")
    assert config.gloss_multiplier() == 0.5
    monkeypatch.setenv("MARBLE_SHADING_MODE", "lowfreq")
    assert config.shading_mode() == "lowfreq"
    # the anisotropic sampler is the default (it is a pure quality change)
    assert config.mip_mode() == "aniso"
    monkeypatch.setenv("MARBLE_MIP", "tri")
    assert config.mip_mode() == "tri"
    # a nonsense value falls back to the default
    monkeypatch.setenv("MARBLE_MIP", "sideways")
    assert config.mip_mode() == "aniso"
    monkeypatch.setenv("MARBLE_SHADING_MODE", "sideways")
    assert config.shading_mode() == "full"
