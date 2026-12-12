"""The tile in a seller's photo: where it is, and the photo cut to it and straightened.

A seller photographs a tile lying on a table or a floor, at an angle. The tile's four
corners (normalised 0..1 of the upright photo, top-left, top-right, bottom-right,
bottom-left) say where it is; `rectify` cuts the photo to them and flattens it to the
tile's own proportions. Nothing here recolours the tile: a document scanner whitens the
page, and that would change the stone's real colour.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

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

# A candidate must cover at least this much of the photo to be the tile...
MIN_AREA_FRAC = 0.05
# ...and one that covers this much is the whole photo: there is no background to remove.
FULL_FRAC = 0.92
# How well a mask must agree with the quadrilateral fitted to it (intersection over union).
# Set from docs/acceptance-tile-scan.md: SAM's mask of the real tile agreed at 0.992 to
# 0.998; its masks of the tile with the table around it at 0.71 to 0.89.
MIN_FILL = 0.95
# An edge whose step from tile to background is wider than this (px, see `edge_blur`) is
# blurred. Set from docs/acceptance-tile-scan.md: sharp photos read 0.8 to 2.1, photos
# blurred by sigma 2.5 and 4 read 5.9 and 6.1.
BLUR_WARN_PX = 4.0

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


# ------------------------------------------------------------------ finding the tile


def _crossing(a, b):
    """Where two lines (point, direction) meet; None when they are parallel."""
    (p, d), (q, e) = a, b
    m = np.array([[d[0], -e[0]], [d[1], -e[1]]], np.float64)
    if abs(np.linalg.det(m)) < 1e-9:
        return None
    s, _ = np.linalg.solve(m, np.asarray(q, np.float64) - np.asarray(p, np.float64))
    return np.asarray(p, np.float64) + s * np.asarray(d, np.float64)


def _agreement(mask: np.ndarray, quad: np.ndarray) -> float:
    """Intersection over union of a mask and a filled quadrilateral."""
    filled = np.zeros(mask.shape, np.uint8)
    cv2.fillConvexPoly(filled, np.round(quad).astype(np.int32), 1)
    filled = filled.astype(bool)
    union = np.count_nonzero(mask | filled)
    return np.count_nonzero(mask & filled) / union if union else 0.0


def quad_from_mask(mask: np.ndarray):
    """The four corners (pixels, tl tr br bl) of the quadrilateral a mask fills, or None.

    The hull's outline is reduced to four points, then each side is fitted again as a line
    through the outline's own points beside it: a model's mask has rounded corners, and the
    corner is where two sides' lines cross, not where the outline turns. A mask that does
    not fill the quadrilateral fitted to it (a disc, an L) has none."""
    mask = np.asarray(mask, bool)
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    outline = max(contours, key=cv2.contourArea)
    hull = cv2.convexHull(outline)
    around = cv2.arcLength(hull, True)
    rough = None
    for eps in np.linspace(0.01, 0.08, 15):
        approx = cv2.approxPolyDP(hull, eps * around, True)
        if len(approx) == 4:
            rough = approx.reshape(4, 2).astype(np.float64)
            break
    if rough is None:
        return None
    pts = outline.reshape(-1, 2).astype(np.float64)
    lines = []
    for i in range(4):
        a, b = rough[i], rough[(i + 1) % 4]
        length = np.linalg.norm(b - a)
        if length < 1e-6:
            return None
        along = (b - a) / length
        across = np.array([-along[1], along[0]])
        t, off = (pts - a) @ along, np.abs((pts - a) @ across)
        near = pts[(off < 0.02 * around) & (t > 0.15 * length) & (t < 0.85 * length)]
        if len(near) < 8:
            lines.append((a, along))
            continue
        vx, vy, x0, y0 = cv2.fitLine(near.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        lines.append((np.array([x0, y0]), np.array([vx, vy])))
    corners = [_crossing(lines[i - 1], lines[i]) for i in range(4)]
    if any(c is None for c in corners):
        return None
    quad = order_corners(np.array(corners))
    if not _convex(quad) or _agreement(mask, quad) < MIN_FILL:
        return None
    return quad


def edge_blur(image_bgr: np.ndarray, quad_px) -> float | None:
    """How wide the step from the tile to its background is, in pixels (its height over its
    steepest slope: about 2.5 x the blur's sigma).

    Read on the tile's own edge, never on its texture: a plain white tile is not blurred
    because it has no pattern. None when the tile and its background are too alike to say."""
    grey = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    quad = np.asarray(quad_px, np.float64)
    centre = quad.mean(0)
    offsets = np.arange(-12.0, 12.0 + 1e-9, 0.5)          # inside (-) to outside (+)
    widths = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        along = (b - a) / max(float(np.linalg.norm(b - a)), 1e-9)
        normal = np.array([-along[1], along[0]])
        if np.dot(normal, centre - (a + b) / 2) > 0:         # point it outwards
            normal = -normal
        for f in np.linspace(0.2, 0.8, 24):
            at = a + f * (b - a)
            xs = (at[0] + offsets * normal[0]).astype(np.float32)[None, :]
            ys = (at[1] + offsets * normal[1]).astype(np.float32)[None, :]
            prof = cv2.remap(grey, xs, ys, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[0]
            lo, hi = float(prof[:4].mean()), float(prof[-4:].mean())
            if abs(hi - lo) < 25:
                continue
            # the step's height over its steepest slope: veins on the tile and a busy table
            # beside it cross 10 % and 90 % of the step many times, but never make it steeper
            steepest = float(np.abs(np.diff(prof)).max()) / 0.5
            widths.append(abs(hi - lo) / max(steepest, 1e-6))
    if len(widths) < 12:
        return None
    return float(np.median(widths))


@dataclass(frozen=True)
class TileFind:
    """Where the tile is in a photo: its corners (normalised), whether one was found at all,
    the proportions it seems to have (width / height), and how blurred its edge is."""

    corners: np.ndarray
    found: bool
    aspect: float
    blur_px: float | None

    @property
    def sharp(self) -> bool | None:
        return None if self.blur_px is None else self.blur_px <= BLUR_WARN_PX


def _whole(w: int, h: int) -> TileFind:
    return TileFind(whole_photo(), False, w / h, None)


def _candidates(image_bgr: np.ndarray, segmenter) -> list[np.ndarray]:
    """The segmenter's masks for the thing at the photo's centre."""
    h, w = image_bgr.shape[:2]
    # a room's id must never match this: the segmenter caches its image by the key
    key = f"tile-{uuid.uuid4().hex}"
    centre = np.array([[w / 2.0, h / 2.0]])
    predict = getattr(segmenter, "predict_points", None)
    if predict is not None:
        answer = predict(key, image_bgr, centre)
        if answer:
            masks, _ = answer[0]
            return [np.asarray(m, bool) for m in masks]
    if not hasattr(segmenter, "segment"):
        return []
    return [np.asarray(segmenter.segment(key, image_bgr, centre.tolist(), [1]), bool)]


def _piece_at_centre(mask: np.ndarray) -> np.ndarray:
    """The connected part of a mask under the photo's centre (empty if the centre is outside it)."""
    h, w = mask.shape[:2]
    _, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
    label = labels[h // 2, w // 2]
    return labels == label if label else np.zeros(mask.shape, bool)


def find_tile(image_bgr: np.ndarray, segmenter) -> TileFind:
    """Where the tile is in a seller's photo; the whole photo when no tile stands out."""
    h, w = image_bgr.shape[:2]
    best, best_share = None, 0.0
    for mask in _candidates(image_bgr, segmenter):
        piece = _piece_at_centre(mask)
        share = np.count_nonzero(piece) / piece.size
        if share >= FULL_FRAC:                         # the photo is the tile
            return _whole(w, h)
        if share < MIN_AREA_FRAC or share <= best_share:
            continue
        quad = quad_from_mask(piece)                   # None unless it is a quadrilateral
        if quad is not None:
            # the largest quadrilateral: a pattern on the tile (a diamond motif) is a
            # quadrilateral too, and often a cleaner one than the model's mask of the tile
            best, best_share = quad, share
    if best is None:
        return _whole(w, h)
    aspect = geometry.rectangle_aspect(best, geometry.default_focal(w, h), w, h)
    return TileFind(corners=best / [w, h], found=True, aspect=aspect, blur_px=edge_blur(image_bgr, best))
