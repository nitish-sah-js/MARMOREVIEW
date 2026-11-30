"""The band of doubt around an object, re-toned from the old surface to the new tile.

The scan errs towards objects: it leaves a few pixels of the old surface between the tile and
every object's outline (the safety ring), and the object's own outer pixels may still be wall
or floor. In the room view that rim keeps the old photo's colour, a pale halo around every object
once the tile is dark. Deciding which of those pixels are tile and which are object is exactly
what the scan could not do, so this module does not decide it. It keeps every pixel's own detail
(its photo minus the old surface around it) and lays it on the new tile's tone instead:

    out = new + (photo - old) * gain

`old` and `new` are the local means of the photo and of the render over the pixels that are
surely tiled (a short Gaussian reach, a wider one where little tile is near). `gain` is the ratio
of the two tones, bounded, so a light tile on a dark wall keeps its structure without blowing
up. A pixel that really is the object keeps most of its own contrast; a pixel that is old
surface takes the tile's tone and the room's light, which the render already carries.

Two parts get this: the ring (old surface between the tile and the object, fully) and the first
few untiled pixels inside the object, fading out with their distance from the ring (tile the
customer laid over an object is never doubt). Only the laid side
of an object is touched: the band grows from surely tiled pixels, through pixels of the surfaces
in `codes`, and never across the object. A worktop that is not laid, or a wall that is bare,
has no tile near its objects and keeps its photo.

The numbers come from the prototype on render `fabbbbdc2ec54707.jpg`
(`docs/superpowers/specs/2026-11-30-doubt-band-retone-design.md`). `config.band_enabled`
is off by default (on real rooms it roughens edges that were clean, `docs/acceptance-edges.md`);
`MARBLE_BAND=on` turns it on.
"""
from __future__ import annotations

import cv2
import numpy as np

from .labels import COUNTERTOP, FLOOR, OBJECT, WALL

# The label code of each kind of scan surface, for the callers that know surfaces, not codes.
KIND_CODE: dict[str, int] = {"floor": FLOOR, "wall": WALL, "countertop": COUNTERTOP, "counter_edge": COUNTERTOP}

# How far from the tile, in px, the old surface left by the scan's safety ring is looked for.
# The prototype's rims were 2-4 px; 6 covers them with room to spare.
RING_PX = 6
# How far into the object, in px, the re-toning reaches before it has faded out. The object's
# outer pixels are the ones the scan was unsure of; the prototype's soft edge was about 3 px.
INSIDE_PX = 3.0
# The Gaussian reach, in px, of the local mean of the surely tiled pixels around a pixel.
SIGMA_PX = 3.0
# The wider reach, in px, used where the short one finds too little tile (a thin object's far side).
SIGMA_WIDE_PX = 8.0
# The share of surely tiled pixels the short reach needs to be trusted; below it the wide one is used.
MIN_SHARE = 0.05
# The same for the wide reach; below it no tile is near and the pixel keeps the render as it is.
MIN_SHARE_WIDE = 0.02
# Added to both tones before their ratio, in levels, so a black wall does not give an endless gain.
GAIN_FLOOR = 4.0
# The most the old surface's detail is multiplied by (a light tile on a dark wall).
GAIN_MAX = 2.0


def _local(img: np.ndarray, mask: np.ndarray, sigma: float) -> tuple[np.ndarray, np.ndarray]:
    """The image's local mean over `mask` only, and the share of `mask` in that neighbourhood."""
    m = mask.astype(np.float32)
    n = cv2.GaussianBlur(m, (0, 0), sigma)
    return cv2.GaussianBlur(img * m[..., None], (0, 0), sigma) / np.maximum(n, 1e-4)[..., None], n


def doubt_band(labels: np.ndarray, tiled: np.ndarray, codes: set[int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The band of doubt: `(ring, weight, sure)`.

    `sure` is what is surely tiled (the tile's mask, eroded by a pixel, not an object). `ring` is the
    old surface of `codes` within `RING_PX` of the object that the tile did not reach, connected to
    `sure`. `weight` (float32, 0..1) is non-zero only on OBJECT pixels that are not tiled, within
    `INSIDE_PX` of the ring, falling off with that distance.
    """
    obj = labels == OBJECT
    k3 = np.ones((3, 3), np.uint8)
    sure = cv2.erode(tiled.astype(np.uint8), k3).astype(bool) & ~obj
    open_ = ~obj & np.isin(labels, list(codes))
    reach = sure.copy()
    for _ in range(RING_PX + 2):  # from the tile towards the object, never across it
        reach = (cv2.dilate(reach.astype(np.uint8), k3).astype(bool) & open_) | reach
    d_out = cv2.distanceTransform((~obj).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    ring = reach & ~sure & (d_out <= RING_PX)
    weight = np.zeros(labels.shape, np.float32)
    if ring.any():  # into the object from the laid side only: by the distance to the ring, not to any outline
        d_ring = cv2.distanceTransform((~ring).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        inner = obj & ~tiled.astype(bool) & (d_ring <= INSIDE_PX + 0.5)
        weight[inner] = np.clip(1.0 - (d_ring[inner] - 0.5) / INSIDE_PX, 0.0, 1.0)
    return ring, weight, sure


def retone(
    render_bgr: np.ndarray,
    photo_bgr: np.ndarray,
    labels: np.ndarray | None,
    tiled: np.ndarray,
    codes: set[int],
) -> np.ndarray:
    """The render with the band of doubt re-toned to the tile (uint8, the render's size).

    `labels` is the scan's label map, `tiled` the mask of the pixels the tile was laid on, `codes` the
    label codes of the surfaces being tiled. Returns `render_bgr` itself when there is nothing to do.
    """
    if (labels is None or not codes or not tiled.any() or labels.shape != tiled.shape
            or render_bgr.shape[:2] != tiled.shape or photo_bgr.shape[:2] != tiled.shape):
        return render_bgr
    ring, weight, sure = doubt_band(labels, tiled, codes)
    if not ring.any():
        return render_bgr
    photo, render = photo_bgr.astype(np.float32), render_bgr.astype(np.float32)
    old, n = _local(photo, sure, SIGMA_PX)
    new, _ = _local(render, sure, SIGMA_PX)
    old_wide, n_wide = _local(photo, sure, SIGMA_WIDE_PX)
    new_wide, _ = _local(render, sure, SIGMA_WIDE_PX)
    thin = n < MIN_SHARE  # too little sure tile close by: look further
    old[thin], new[thin] = old_wide[thin], new_wide[thin]
    known = (n >= MIN_SHARE) | (n_wide >= MIN_SHARE_WIDE)
    gain = np.clip((new + GAIN_FLOOR) / (old + GAIN_FLOOR), 0.0, GAIN_MAX)
    toned = np.clip(new + (photo - old) * gain, 0, 255)
    out = render.copy()
    r = ring & known
    out[r] = toned[r]
    i = (weight > 0) & known
    out[i] = (1 - weight[i, None]) * render[i] + weight[i, None] * toned[i]
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)
