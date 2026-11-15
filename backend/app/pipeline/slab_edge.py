"""The slab's edge: the seam between a worktop's top and its front face, and the
band (the face) below it.

The seam is where the top's plane and the face's meet: a straight line in the
picture, the place where the slab's top corner is. The band is the slab's
thickness below it - the face, a few rows tall.

Two things make this fiddly, and both are handled here:

- the fitted face is tilted by a few degrees, so the seam **slopes in 3D** and
  its height changes along the arm (49 mm over one arm of the brick kitchen).
  The band is therefore measured from the seam *line*, per pixel, not from one
  height for the whole arm (which left the band's top edge wandering up to
  17 px below the seam - the wobbly line along a worktop);
- the band's height is the slab's thickness, which is a property of the
  product, not of the room: the scan stores the geometry and the render
  computes the band for the thickness in hand.
"""
from __future__ import annotations

import numpy as np


def seam_rows(top_normal: np.ndarray, top_distance: float, edge_normal: np.ndarray,
              edge_distance: float, f: float, cx: float, cy: float, w: int) -> np.ndarray:
    """The row where the top's plane and the edge's plane meet, per column.

    The ray through a pixel crosses both planes at the same distance there, so
    the seam is the line (d_top · n_edge - d_edge · n_top) · ray = 0.
    """
    a = top_distance * edge_normal - edge_distance * top_normal
    if abs(a[1]) < 1e-6:
        return np.full(w, np.nan)
    xs = np.arange(w, dtype=np.float64)
    return cy - (a[0] * (xs - cx) + a[2] * f) / a[1]


def band_mask(top_normal: np.ndarray, top_distance: float, edge_normal: np.ndarray,
              edge_distance: float, cols: np.ndarray, shape, f: float, cx: float, cy: float,
              down: np.ndarray, thickness_mm: float) -> np.ndarray:
    """The pixels within `thickness_mm` below the seam: the slab's face.

    The distance is measured along the gravity inside the face's plane, from the
    seam line (where the top's plane and the face's meet) down. It cannot be one
    height for the whole arm: the fitted face is tilted, so the seam slopes.
    """
    h, w = shape
    rows = seam_rows(top_normal, top_distance, edge_normal, edge_distance, f, cx, cy, w)
    if not np.isfinite(rows).any():
        return np.zeros(shape, bool)
    # the gravity direction within the edge's plane (down along the face)
    v = down - float(down @ edge_normal) * edge_normal
    nv = float(np.linalg.norm(v))
    if nv < 1e-6:
        return np.zeros(shape, bool)
    v /= nv
    # every pixel: where its ray crosses the edge's plane, and how far below the
    # seam line that point is
    yy, xx = np.mgrid[0:h, 0:w]
    ray = np.stack([(xx - cx) / f, (yy - cy) / f, np.ones_like(xx, dtype=np.float64)], -1)
    cos_e = ray @ edge_normal
    ok = cos_e > 1e-6
    t = edge_distance / np.where(ok, cos_e, 1.0)
    point = ray * t[:, :, None]
    # the seam is where the top's plane and the face's meet: the distance to it,
    # along the gravity, is how far the point is off the top's plane
    slope = float(top_normal @ v)
    if abs(slope) < 1e-6:
        return np.zeros(shape, bool)
    dist = (point @ top_normal - top_distance) / slope
    dist = np.where(ok, dist, -1e9)
    in_cols = np.zeros(w, bool)
    in_cols[cols] = True
    # The band is half-open: a pixel whose centre is exactly at the thickness
    # belongs to what is under the slab, not to the slab.
    return ((dist >= 0) & (dist < thickness_mm) & in_cols[None, :]
            & np.isfinite(rows)[None, :] & (yy > rows[None, :]))


def column_ranges(cols) -> list[list[int]]:
    """The columns a band covers, as ranges (the scan stores the arm's columns
    this way: a few hundred numbers would otherwise be a long list)."""
    cols = np.asarray(cols, int).ravel()
    if not len(cols):
        return []
    out = []
    start = int(cols[0])
    prev = start
    for c in cols[1:]:
        c = int(c)
        if c == prev + 1:
            prev = c
            continue
        out.append([start, prev])
        start = prev = c
    out.append([start, prev])
    return out


def columns_from_ranges(ranges) -> np.ndarray:
    """The columns a list of ranges covers."""
    if not len(ranges):
        return np.empty(0, int)
    return np.concatenate([np.arange(int(a), int(b) + 1) for a, b in ranges])
