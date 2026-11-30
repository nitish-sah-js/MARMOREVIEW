"""Partitions of a surface: straight lines drawn across a wall, floor or countertop split
it into parts, each laid with its own tile (or none).

A line is two image points (x1, y1, x2, y2) and cuts across the whole surface: it is
extended in both directions (a straight line in the photo is a straight line on the real
plane). A part is a cell of the lines' arrangement, named by which side of each line it
lies on: one character per line, in the lines' order, '+' where
cross(B - A, P - A) = dx * (y - y1) - dy * (x - x1) >= 0, else '-'
(`frontend/src/lib/partition.ts` mirrors this; change both together).

`part_alphas` gives each part's alpha: the surface's alpha times the part's side of every
line, anti-aliased across the line (coverage = 0.5 + signed distance in px, clipped), so
the parts of a pixel add up to its alpha and two tiles meet along a clean straight edge
without a seam.
"""
from __future__ import annotations

import numpy as np

MAX_LINES = 12
MIN_LINE_PX = 5.0


def key_at(lines, x: float, y: float) -> str:
    """The part (key) the image point (x, y) is in."""
    out = []
    for x1, y1, x2, y2 in lines:
        cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
        out.append("+" if cross >= 0 else "-")
    return "".join(out)


def valid_key(key: str, n_lines: int) -> bool:
    return len(key) == n_lines and all(c in "+-" for c in key)


def part_alphas(alpha: np.ndarray, lines) -> dict[str, np.ndarray]:
    """{part key: its alpha (float32, image-sized)} for the parts of `alpha` the lines make
    (parts the surface does not reach are left out). Without lines: {"": alpha}."""
    lines = [tuple(map(float, ln)) for ln in lines]
    if not lines:
        return {"": alpha}
    support = alpha > 0
    if not support.any():
        return {}
    ys, xs = np.nonzero(support)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    a = alpha[y0:y1, x0:x1].astype(np.float32)
    cover, bits = [], np.zeros(a.shape, np.int64)
    for i, (lx1, ly1, lx2, ly2) in enumerate(lines):
        dx, dy = lx2 - lx1, ly2 - ly1
        length = max(float(np.hypot(dx, dy)), 1e-6)
        sd = (dx * (yy - ly1) - dy * (xx - lx1)) / length  # px, + side positive
        cover.append(np.clip(0.5 + sd, 0.0, 1.0))
        bits |= (sd >= 0).astype(np.int64) << i
    present = np.unique(bits[support[y0:y1, x0:x1]])
    out = {}
    for code in present:
        part = a.copy()
        key = []
        for i, c in enumerate(cover):
            plus = bool((code >> i) & 1)
            part *= c if plus else 1.0 - c
            key.append("+" if plus else "-")
        if not (part > 0).any():
            continue
        full = np.zeros(alpha.shape, np.float32)
        full[y0:y1, x0:x1] = part
        out["".join(key)] = full
    return out
