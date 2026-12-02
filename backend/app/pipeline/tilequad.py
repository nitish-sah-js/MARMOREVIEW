"""The tile in a seller's photo: where it is, and the photo cut to it and straightened.

A seller photographs a tile lying on a table or a floor, at an angle. The tile's four
corners (normalised 0..1 of the upright photo, top-left, top-right, bottom-right,
bottom-left) say where it is; `rectify` cuts the photo to them and flattens it to the
tile's own proportions. Nothing here recolours the tile: a document scanner whitens the
page, and that would change the stone's real colour.
"""
from __future__ import annotations

import cv2
import numpy as np

from . import geometry

# The photo is read at most this large to find the tile (the model does not need more).
MAX_DETECT_SIDE = 1600
# ...and at most this large to cut it out, so the tile alone still fills a product's size.
MAX_SCAN_SIDE = 4096
# The preview the seller sees before saving.
PREVIEW_SIDE = 1024
# The quad is drawn in by this much of itself: a sliver of table at the edge is worse
# than a sliver of tile lost.
INSET = 0.003

# Corners a little outside the photo (a finger past the edge) are taken, then clipped.
_SLACK = 0.02
# The tile must cover at least this much of the photo.
_MIN_AREA = 0.01


def whole_photo() -> np.ndarray:
    """The corners of the whole photo."""
    return np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])


def order_corners(points) -> np.ndarray:
    """Four points as top-left, top-right, bottom-right, bottom-left (clockwise on screen)."""
    pts = np.asarray(points, np.float64).reshape(4, 2)
    centre = pts.mean(0)
    # y runs down, so a growing angle goes clockwise on screen
    pts = pts[np.argsort(np.arctan2(pts[:, 1] - centre[1], pts[:, 0] - centre[0]))]
    first = int(np.argmin(pts.sum(1)))
    return np.roll(pts, -first, axis=0)


def _area(quad: np.ndarray) -> float:
    x, y = quad[:, 0], quad[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _convex(quad: np.ndarray) -> bool:
    turns = []
    for i in range(4):
        a, b, c = quad[i], quad[(i + 1) % 4], quad[(i + 2) % 4]
        turns.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    return all(t > 0 for t in turns) or all(t < 0 for t in turns)


def check_corners(corners) -> np.ndarray:
    """The four corners a seller sent, checked and put in order; ValueError with a sentence if not."""
    if not isinstance(corners, (list, tuple, np.ndarray)) or len(corners) != 4:
        raise ValueError("there must be four corners")
    try:
        pts = np.array([[float(v) for v in p] for p in corners], np.float64)
    except (TypeError, ValueError):
        raise ValueError("each corner must be two numbers") from None
    if pts.shape != (4, 2) or not np.isfinite(pts).all():
        raise ValueError("each corner must be two numbers")
    if (pts < -_SLACK).any() or (pts > 1 + _SLACK).any():
        raise ValueError("the corners must be inside the photo")
    quad = order_corners(np.clip(pts, 0.0, 1.0))
    if not _convex(quad) or abs(_area(quad)) < _MIN_AREA:
        raise ValueError("the four corners must enclose the tile")
    if not geometry.quad_is_valid(quad * 1000.0):
        raise ValueError("the four corners must enclose the tile")
    return quad


def rectify(image_bgr: np.ndarray, corners, aspect: float, max_side: int, inset: float = INSET) -> np.ndarray:
    """The tile alone: the quad `corners` of the photo, flattened to `aspect` (width / height).

    The longer of each pair of opposite sides sets the size, so no side is stored with
    fewer pixels than the photo had; the result is then shrunk to `max_side`. The quad is
    drawn in by `inset` of itself first: a sliver of table at the edge is worse than a
    sliver of tile lost."""
    h, w = image_bgr.shape[:2]
    quad = np.asarray(corners, np.float64) * [w, h]
    centre = quad.mean(0)
    quad = centre + (quad - centre) * (1.0 - 2.0 * inset)

    def side(a: int, b: int) -> float:
        return float(np.linalg.norm(quad[a] - quad[b]))

    out_w, out_h = max(side(0, 1), side(3, 2)), max(side(0, 3), side(1, 2))
    if out_w / max(out_h, 1e-6) > aspect:
        out_h = out_w / aspect
    else:
        out_w = out_h * aspect
    # an absurd aspect must not ask for a gigantic image
    over = max(out_w, out_h) / (2.0 * max_side)
    if over > 1:
        out_w, out_h = out_w / over, out_h / over
    out_w, out_h = max(2, round(out_w)), max(2, round(out_h))
    target = np.float32([[0, 0], [out_w, 0], [out_w, out_h], [0, out_h]])
    H = cv2.getPerspectiveTransform(np.float32(quad), target)
    flat = cv2.warpPerspective(image_bgr, H, (out_w, out_h), flags=cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_REPLICATE)
    scale = max_side / max(out_w, out_h)
    if scale < 1:  # INTER_AREA: shrinking with the warp's own filter would alias the veins
        flat = cv2.resize(flat, (max(1, round(out_w * scale)), max(1, round(out_h * scale))),
                          interpolation=cv2.INTER_AREA)
    return flat
