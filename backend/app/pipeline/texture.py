"""Build a periodic (wrap-around) floor/wall texture from a single marble slab photo.

The returned texture repeats seamlessly in both directions, so the renderer can
sample it with modulo coordinates over an infinite plane.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

LAYOUTS = ("straight", "staggered", "continuous")

# Upper bound on texture pixels per slab side, keeps memory sane for big slabs.
MAX_SLAB_PX = 1024


@dataclass
class TiledTexture:
    image: np.ndarray  # BGR uint8, periodic
    px_per_mm: float


def crop_to_aspect(img: np.ndarray, aspect: float) -> np.ndarray:
    """Center-crop `img` to width/height == aspect."""
    h, w = img.shape[:2]
    if w / h > aspect:
        new_w = max(1, round(h * aspect))
        x0 = (w - new_w) // 2
        return img[:, x0 : x0 + new_w]
    new_h = max(1, round(w / aspect))
    y0 = (h - new_h) // 2
    return img[y0 : y0 + new_h]


def make_seamless(img: np.ndarray, blend_frac: float = 0.15) -> np.ndarray:
    """Cross-fade opposite edges so the image tiles without visible seams.

    The output is smaller than the input by the blend band in each axis.
    """
    out = img.astype(np.float32)
    for axis in (1, 0):
        n = out.shape[axis]
        b = max(2, int(n * blend_frac))
        head = np.take(out, range(b), axis=axis)
        tail = np.take(out, range(n - b, n), axis=axis)
        body = np.take(out, range(b, n - b), axis=axis)
        shape = [1, 1, 1]
        shape[axis] = b
        a = np.linspace(0.0, 1.0, b, dtype=np.float32).reshape(shape)
        # Start of the tile fades in from the tail, so the last body pixel
        # continues into the first blended pixel when wrapped.
        seam = tail * (1 - a) + head * a
        out = np.concatenate([seam, body], axis=axis)
    return np.clip(out, 0, 255).astype(np.uint8)


def _slab_variant(slab: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Random flip + tiny brightness shift, mimics natural slab-to-slab variation."""
    v = slab
    if rng.random() < 0.5:
        v = cv2.flip(v, 1)
    if rng.random() < 0.5:
        v = cv2.flip(v, 0)
    gain = 1.0 + rng.uniform(-0.03, 0.03)
    return np.clip(v.astype(np.float32) * gain, 0, 255).astype(np.uint8)


def build_texture(
    marble: np.ndarray,
    slab_w_mm: float,
    slab_h_mm: float,
    layout: str = "straight",
    grout_mm: float = 2.0,
    grout_color: tuple[int, int, int] = (200, 200, 200),
    repeats: int = 4,
    seed: int = 7,
) -> TiledTexture:
    """Tile the slab photo at real-world scale.

    grout_color is BGR. `repeats` slabs per axis form one period (random
    variation needs more than one slab per period to not look repetitive).
    """
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {LAYOUTS}")
    if slab_w_mm <= 0 or slab_h_mm <= 0:
        raise ValueError("slab size must be positive")

    slab = crop_to_aspect(marble, slab_w_mm / slab_h_mm)
    px_per_mm = min(slab.shape[1] / slab_w_mm, MAX_SLAB_PX / max(slab_w_mm, slab_h_mm))
    sw = max(8, round(slab_w_mm * px_per_mm))
    sh = max(8, round(slab_h_mm * px_per_mm))
    px_per_mm = sw / slab_w_mm
    slab = cv2.resize(slab, (sw, sh), interpolation=cv2.INTER_AREA)

    if layout == "continuous":
        seamless = make_seamless(slab)
        # Restore the real-world scale lost to the blend band.
        seamless = cv2.resize(seamless, (sw, sh), interpolation=cv2.INTER_LINEAR)
        return TiledTexture(seamless, px_per_mm)

    rng = np.random.default_rng(seed)
    rows = repeats if layout == "straight" else max(2, repeats - repeats % 2)
    tex = np.empty((sh * rows, sw * repeats, 3), np.uint8)
    for r in range(rows):
        row = np.concatenate([_slab_variant(slab, rng) for _ in range(repeats)], axis=1)
        if layout == "staggered" and r % 2 == 1:
            row = np.roll(row, sw // 2, axis=1)
        tex[r * sh : (r + 1) * sh] = row

    gpx = grout_mm * px_per_mm
    if gpx > 0.05:
        _draw_grout(tex, sw, sh, layout, gpx, grout_color)
    return TiledTexture(tex, px_per_mm)


def _draw_grout(tex, sw, sh, layout, gpx, color):
    """Paint grout joints with sub-pixel width by alpha-blending a coverage mask."""
    h, w = tex.shape[:2]
    half = gpx / 2

    def coverage(coord: np.ndarray, period: int) -> np.ndarray:
        # Distance of each pixel center to the nearest joint (joint at 0 mod period).
        d = np.abs(((coord + 0.5) % period + period / 2) % period - period / 2)
        return np.clip(half + 0.5 - d, 0.0, 1.0)

    ys = np.arange(h, dtype=np.float32)[:, None]
    xs = np.arange(w, dtype=np.float32)[None, :]
    horiz = coverage(ys, sh) * np.ones((1, w), np.float32)
    if layout == "staggered":
        row = (ys // sh).astype(np.int32)
        shift = np.where(row % 2 == 1, sw // 2, 0)
        vert = coverage(xs - shift, sw)
    else:
        vert = coverage(xs, sw) * np.ones((h, 1), np.float32)
    a = np.maximum(horiz, vert)[..., None]
    tex[:] = (tex * (1 - a) + np.array(color, np.float32) * a).astype(np.uint8)
