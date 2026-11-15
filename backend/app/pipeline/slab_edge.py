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

# The front edge of a worktop: a straight run is a front face (an L-shaped
# worktop has one per arm).
RUN_TOL_PX = 8.0  # the boundary's noise: a run's points are within this of its line
MIN_RUN_PTS = 30  # a shorter piece is not a front face
MAX_RUNS = 4  # a worktop with a corner has one front face per arm
MIN_FIT_PTS = 100  # the points a plane is fitted to (the scan's own minimum)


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


# ---------------------------------------------------------------- the face


def front_boundary(support: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The surface's front edge in the picture: its lowest row per column.

    A worktop is seen from above, so its near edge is the lower boundary of its
    surface. Returns (columns, rows).
    """
    cols = np.nonzero(support.any(axis=0))[0]
    if not len(cols):
        return cols, np.empty(0, float)
    rows = support.shape[0] - 1 - np.argmax(support[::-1][:, cols], axis=0)
    return cols, rows.astype(float)


def straight_runs(pts: np.ndarray, rng) -> list[np.ndarray]:
    """The straight runs of an open polyline.

    A worktop's front edge is straight; an L-shaped one has one run per front
    face (they meet at the corner), so the runs are found one at a time: the
    line with the most points, then the next one.
    """
    runs: list[np.ndarray] = []
    rest = pts
    for _ in range(MAX_RUNS):
        if len(rest) < MIN_RUN_PTS:
            break
        best = None
        for _ in range(200):
            i, j = rng.choice(len(rest), 2, replace=False)
            p, d = rest[i], rest[j] - rest[i]
            n = float(np.linalg.norm(d))
            if n < 2 * RUN_TOL_PX:
                continue
            d /= n
            dist = np.abs((rest - p) @ np.array([-d[1], d[0]]))
            inl = dist < RUN_TOL_PX
            if best is None or int(inl.sum()) > int(best[0].sum()):
                best = (inl, p, d)
        if best is None or int(best[0].sum()) < MIN_RUN_PTS:
            break
        runs.append(rest[best[0]])
        rest = rest[~best[0]]
    return runs


def vertical_plane(pts: np.ndarray, down: np.ndarray, band: float):
    """A plane with a horizontal normal (a vertical face), fitted to `pts`.

    The points of a slab's edge are spread over its thickness and are noisy, so
    a free plane fit picks the thickness instead of the face. The gravity
    direction is known, so the normal is constrained to be horizontal: the
    points' gravity component is dropped and a line is fitted to what is left.

    Returns (normal, distance) or None when there is nothing to fit.
    """
    if len(pts) < MIN_FIT_PTS:
        return None
    h = pts - np.outer(pts @ down, down)  # the horizontal part of the points
    c = h.mean(0)
    try:
        _, _, vt = np.linalg.svd(h - c)
    except np.linalg.LinAlgError:
        return None
    normal = np.cross(vt[0], down)
    norm = np.linalg.norm(normal)
    if norm < 1e-9:
        return None
    normal = normal / norm
    d = float(normal @ c)
    if d < 0:
        normal, d = -normal, -d
    return normal, d


def face_from_boundary(rows: np.ndarray, cols: np.ndarray, top_normal: np.ndarray,
                       top_distance: float, f: float, cx: float, cy: float,
                       down: np.ndarray):
    """The vertical face along a front edge, from the edge itself.

    The boundary is back-projected onto the top's plane (which is well
    conditioned) and a vertical plane is fitted through those points: the depth
    is no help here, the face is seen edge-on.
    """
    if not len(rows):
        return None
    ray = np.stack([(cols - cx) / f, (rows - cy) / f, np.ones_like(rows)], -1)
    cos = ray @ top_normal
    ok = np.isfinite(cos) & (np.abs(cos) > 1e-6)
    if int(ok.sum()) < MIN_FIT_PTS:
        return None
    pts = ray[ok] * (top_distance / cos[ok])[:, None]
    return vertical_plane(pts, down, 0.0)


def transfer(src, uv, dst) -> np.ndarray:
    """The coordinates on `dst` of the point (u, v) of `src` that lies on both
    planes: the tile grid's origin carried from one surface to another."""
    q = np.linalg.inv(dst.homography()) @ src.homography() @ np.array([uv[0], uv[1], 1.0])
    return q[:2] / q[2]


# ---------------------------------------------------------------- the corners


def corner_between(face_a, face_b, top_normal: np.ndarray, top_distance: float,
                   f: float, cx: float, cy: float, top_alpha=None) -> dict | None:
    """Where two front faces of the same worktop meet.

    The three planes (the top's and the two faces') meet in one point: the
    corner of the L.

    Whether it is an **inside** corner (the material wraps around it - the crease
    of a corner) or an **outside** one (the two faces stand away from each other
    - the lit corner of a peninsula) is decided by the material: a point just
    behind one of the faces is material at an inside corner (the material wraps)
    and empty at an outside one (the material is behind both). The faces' normals
    cannot tell them apart: at a right angle their dot product is zero either way.

    Returns {"point": (x, y), "inside": bool} in image pixels, or None when the
    planes do not meet in front of the camera.
    """
    n1, d1 = np.asarray(face_a[0], np.float64), float(face_a[1])
    n2, d2 = np.asarray(face_b[0], np.float64), float(face_b[1])
    A = np.stack([np.asarray(top_normal, np.float64), n1, n2])
    b = np.array([top_distance, d1, d2])
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    X = np.linalg.solve(A, b)
    if X[2] <= 1e-6:
        return None
    # the faces' normals point away from the material: towards the camera
    if float(n1 @ (-X)) < 0:
        n1, d1 = -n1, -d1
    if float(n2 @ (-X)) < 0:
        n2, d2 = -n2, -d2
    x = f * X[0] / X[2] + cx
    y = f * X[1] / X[2] + cy
    inside = True
    if top_alpha is not None:
        # A point just behind the first face (and in front of the second): it is
        # material at an inside corner (the material wraps around the corner) and
        # empty at an outside one (there the material is behind both faces).
        q = X - 20.0 * n1 + 20.0 * n2
        qx = int(round(f * q[0] / q[2] + cx))
        qy = int(round(f * q[1] / q[2] + cy))
        h, w = top_alpha.shape
        inside = bool(0 <= qx < w and 0 <= qy < h and top_alpha[qy, qx])
    return {"point": (float(x), float(y)), "inside": inside}
