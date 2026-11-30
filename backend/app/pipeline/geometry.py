"""Plane geometry: map real-world surface coordinates (mm) to image pixels.

Everything is expressed as a homography H with  pixel ~ H @ [u_mm, v_mm, 1].
A surface is described to the client as a quad (4 image points) that is the
image of a real rectangle of quad_width_mm x quad_height_mm. The user can drag
the quad corners to correct the perspective, so the auto estimate only has to
be a good starting point.

The auto estimate builds the surface plane in camera coordinates (x right,
y down, z forward, mm), from best to worst source:
  1. "points"    - metric 3D points of a monocular geometry model (MoGe-2):
                   orientation, distance and focal length are all measured.
  2. "vanishing" - vanishing points of straight lines (tile joints, wall base,
                   door frames) give pitch, roll, grid direction and, without
                   EXIF, the focal length. Scale comes from a typical camera height.
  3. "fallback"  - level camera, horizon above the surface.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

SURFACES = ("floor", "wall", "countertop")

# Typical eye level of a phone held while photographing a room, in mm.
CAMERA_HEIGHT_MM = {"floor": 1400.0, "countertop": 550.0}
DEFAULT_WALL_WIDTH_MM = 3000.0
DEFAULT_WALL_DISTANCE_MM = 3000.0

# Sanity limits for a fitted plane (otherwise fall back to vanishing points).
MIN_PLANE_INLIERS = 0.5
CAMERA_HEIGHT_RANGE_MM = (250.0, 3000.0)


@dataclass
class Plane:
    quad: np.ndarray  # (4, 2) float, image px, order tl, tr, br, bl
    width_mm: float
    height_mm: float
    source: str = "quad"  # how it was estimated: points | vanishing | fallback | quad
    focal_px: float | None = None  # focal length the estimate assumed

    def homography(self) -> np.ndarray:
        return quad_homography(self.quad, self.width_mm, self.height_mm)


def default_focal(width: int, height: int) -> float:
    # A phone main camera is ~26 mm (35 mm equivalent): f ≈ 0.72 * long side.
    return 0.75 * max(width, height)


def focal_from_35mm(f35: float, width: int, height: int) -> float:
    return f35 / 36.0 * max(width, height)


def intrinsics(f: float, width: int, height: int) -> np.ndarray:
    return np.array([[f, 0, width / 2], [0, f, height / 2], [0, 0, 1]], np.float64)


def order_quad(pts: np.ndarray) -> np.ndarray:
    """Order 4 points as tl, tr, br, bl."""
    pts = np.asarray(pts, np.float64).reshape(4, 2)
    s = pts.sum(1)
    d = pts[:, 0] - pts[:, 1]
    return np.array([pts[s.argmin()], pts[d.argmax()], pts[s.argmax()], pts[d.argmin()]])


MIN_QUAD_EDGE_PX = 8.0
# A countertop's edge is a slab 40 mm thick seen from the side: a few pixels wide in
# the photo, and a legitimate rectangle. It gets its own minimum edge length.
MIN_EDGE_QUAD_PX = 3.0
# A worktop seen at a grazing angle is a legitimate rectangle with shallow
# corners (a 52 x 47 px quad can be a 3 m counter seen nearly edge-on). The
# corner test must reject a *folded* quad, not a shallow one; only a corner that
# is nearly straight is degenerate. This is the only corner threshold, and
# `frontend/src/lib/homography.ts` mirrors it (the parity fixture exports it).
MIN_QUAD_CORNER_SIN_SHALLOW = np.sin(np.radians(4))


def quad_is_valid(quad, min_edge_px: float = MIN_QUAD_EDGE_PX) -> bool:
    """Convex, in tl, tr, br, bl (clockwise on screen) order, and not a sliver.

    Crossed or mirrored quads give a homography that folds the plane; nearly
    flat corners give a meaningless perspective (and real size). `min_edge_px`
    is the shortest edge allowed: a countertop's edge is only a few pixels wide.

    The corners must all turn the same way *and* the way the app's quads do (the
    cross products are positive: tl, tr, br, bl in screen coordinates, y down).
    A mirrored quad is convex too, but it folds the plane. A shallow corner is
    allowed, because a surface seen edge-on is a thin, legitimate rectangle.
    """
    q = np.asarray(quad, np.float64).reshape(4, 2)
    e = np.roll(q, -1, 0) - q
    nxt = np.roll(e, -1, 0)
    length = np.linalg.norm(e, axis=1)
    if (length < min_edge_px).any():
        return False
    cross = e[:, 0] * nxt[:, 1] - e[:, 1] * nxt[:, 0]
    # all the corners turn the same way, the way that makes a convex quad
    if not (cross > 0).all():
        return False
    # and none of them is degenerate (a corner folded back on itself)
    sine = np.abs(cross) / (length * np.roll(length, -1))
    return bool((sine > MIN_QUAD_CORNER_SIN_SHALLOW).all())


def quad_homography(quad: np.ndarray, width_mm: float, height_mm: float) -> np.ndarray:
    """Homography from plane mm (u right, v down the rectangle) to image px."""
    src = np.float32([[0, 0], [width_mm, 0], [width_mm, height_mm], [0, height_mm]])
    return cv2.getPerspectiveTransform(src, np.float32(quad)).astype(np.float64)


def rectangle_aspect(quad: np.ndarray, f: float, width: int, height: int) -> float:
    """Real width/height of the rectangle whose image is `quad`.

    With H mapping the unit square to the quad, H ∝ K [w·r1, h·r2, t], so
    |K⁻¹h1| / |K⁻¹h2| = w / h.
    """
    H = quad_homography(quad, 1.0, 1.0)
    M = np.linalg.inv(intrinsics(f, width, height)) @ H
    n1, n2 = np.linalg.norm(M[:, 0]), np.linalg.norm(M[:, 1])
    if n2 < 1e-12:
        return 1.0
    return float(np.clip(n1 / n2, 0.05, 20.0))


def plane_from_quad(quad, width_mm: float, f: float, width: int, height: int) -> Plane:
    quad = np.asarray(quad, np.float64).reshape(4, 2)
    aspect = rectangle_aspect(quad, f, width, height)
    return Plane(quad, width_mm, width_mm / aspect)


def plane_homography(K: np.ndarray, origin: np.ndarray, e_u: np.ndarray, e_v: np.ndarray) -> np.ndarray:
    """Homography of the plane point origin + u·e_u + v·e_v (camera frame, mm)."""
    H = K @ np.column_stack([e_u, e_v, origin])
    return H / np.abs(H).max()


def level_rotation(pitch: float, roll: float = 0.0) -> np.ndarray:
    """Rotation level frame -> camera frame. pitch > 0 looks down, roll in radians."""
    cp, sp, cr, sr = np.cos(pitch), np.sin(pitch), np.cos(roll), np.sin(roll)
    r_pitch = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    r_roll = np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]])
    return r_roll @ r_pitch


def horizontal_plane_homography(
    f: float, width: int, height: int, horizon_y: float, vp_x: float, cam_height_mm: float
) -> np.ndarray:
    """Homography for a horizontal plane below a camera with zero roll.

    horizon_y fixes the pitch, vp_x (vanishing point of the 'depth' direction of
    the tile grid on the horizon) fixes the yaw of the grid. v grows towards the camera.
    """
    cx, cy = width / 2, height / 2
    phi = np.arctan2(cy - horizon_y, f)
    theta = np.arctan2((vp_x - cx) * np.cos(phi), f)
    R = level_rotation(phi)
    e_v = np.array([np.sin(theta), 0, np.cos(theta)])  # away from camera
    e_u = np.array([np.cos(theta), 0, -np.sin(theta)])  # to the right
    t = np.array([0, cam_height_mm, 0])
    return plane_homography(intrinsics(f, width, height), R @ t, R @ e_u, R @ -e_v)


# ---------------------------------------------------------------- line detection


def _line_segments(
    image_bgr: np.ndarray, region: np.ndarray | None = None, exclude: np.ndarray | None = None
) -> np.ndarray:
    """Straight segments (N, 4) as x1, y1, x2, y2, optionally only inside / outside a mask.

    LSD at two scales: the coarse pass finds soft, low-contrast edges (wall/ceiling
    junctions in evenly lit rooms) that are invisible to fixed-threshold edge detectors.
    """
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    diag = np.hypot(w, h)
    lsd = cv2.createLineSegmentDetector()
    found = []
    for side in (1000, 480):
        k = min(1.0, side / max(h, w))
        small = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else gray
        segs = lsd.detect(small)[0]
        if segs is not None:
            found.append(segs.reshape(-1, 4).astype(np.float64) / k)
    if not found:
        return np.empty((0, 4))
    segs = np.vstack(found)
    segs = segs[np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1]) >= 0.04 * diag]

    kernel = np.ones((15, 15), np.uint8)
    mid = np.clip(((segs[:, :2] + segs[:, 2:]) / 2).round().astype(int), 0, [w - 1, h - 1])
    if region is not None:
        near = cv2.dilate(region.astype(np.uint8), kernel).astype(bool)
        segs, mid = segs[near[mid[:, 1], mid[:, 0]]], mid[near[mid[:, 1], mid[:, 0]]]
    if exclude is not None:
        near = cv2.dilate(exclude.astype(np.uint8), kernel).astype(bool)
        segs = segs[~near[mid[:, 1], mid[:, 0]]]
    return segs


def _angles(segs: np.ndarray) -> np.ndarray:
    """Angle of each segment to the image x axis, 0..90 degrees."""
    dx, dy = segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1]
    return np.degrees(np.arctan2(np.abs(dy), np.abs(dx)))


def _ransac_vp(
    segs: np.ndarray, width: int, height: int, finite_within: float | None = None, tol_deg: float = 2.0
) -> tuple[np.ndarray, int] | None:
    """Dominant vanishing point of `segs` as a unit homogeneous pixel vector.

    Points at infinity (parallel lines) are allowed unless `finite_within` (in
    image diagonals from the center) is given. Returns (vp, inlier_count).
    """
    n = len(segs)
    if n < 3:
        return None
    # Work in centered, diagonal-normalized coordinates for numerical sanity.
    s = np.hypot(width, height)
    c = np.array([width / 2, height / 2])
    a, b = (segs[:, :2] - c) / s, (segs[:, 2:] - c) / s
    ones = np.ones((n, 1))
    lines = np.cross(np.hstack([a, ones]), np.hstack([b, ones]))
    lines /= np.linalg.norm(lines[:, :2], axis=1, keepdims=True)
    length = np.linalg.norm(b - a, axis=1)
    mid = (a + b) / 2
    direction = (b - a) / length[:, None]
    cos_tol = np.cos(np.radians(tol_deg))

    def ok(vp):
        if finite_within is None:
            return True
        return abs(vp[2]) > 1e-9 and np.linalg.norm(vp[:2] / vp[2]) <= finite_within

    def inliers(vp):
        to_vp = vp[None, :2] - mid * vp[2]
        to_vp /= np.linalg.norm(to_vp, axis=1, keepdims=True) + 1e-12
        return np.abs((to_vp * direction).sum(1)) > cos_tol

    rng = np.random.default_rng(0)
    best, best_score, best_inl = None, 0.0, None
    for _ in range(min(500, n * (n - 1) // 2)):
        i, j = rng.choice(n, 2, replace=False)
        vp = np.cross(lines[i], lines[j])
        norm = np.linalg.norm(vp)
        if norm < 1e-12:
            continue
        vp /= norm
        if not ok(vp):
            continue
        inl = inliers(vp)
        score = length[inl].sum()
        if score > best_score:
            best, best_score, best_inl = vp, score, inl
    if best is None or best_inl.sum() < 3:
        return None

    # Least-squares refinement on the inliers (smallest singular vector).
    refined = np.linalg.svd(lines[best_inl] * length[best_inl, None])[2][-1]
    if ok(refined) and length[inliers(refined)].sum() >= 0.95 * best_score:
        best = refined
    count = int(inliers(best).sum())
    to_px = np.array([[s, 0, c[0]], [0, s, c[1]], [0, 0, 1]])
    vp = to_px @ best
    return vp / np.linalg.norm(vp), count


def detect_vanishing_point(
    image_bgr: np.ndarray, region: np.ndarray | None = None
) -> tuple[float, float, int] | None:
    """Find the dominant finite vanishing point of oblique line segments.

    Returns (x, y, inlier_count) or None. Lines are taken from the whole image
    (walls, skirting, furniture edges all point to the same vanishing points)
    unless `region` (bool mask) is given.
    """
    h, w = image_bgr.shape[:2]
    segs = _line_segments(image_bgr, region)
    # Oblique lines only: near-vertical ones are wall edges, near-horizontal ones
    # belong to the other (usually far away) vanishing point.
    ang = _angles(segs)
    res = _ransac_vp(segs[(ang > 12) & (ang < 78)], w, h, finite_within=4.0)
    if res is None:
        return None
    vp, count = res
    return float(vp[0] / vp[2]), float(vp[1] / vp[2]), count


# ---------------------------------------------------------------- camera calibration


@dataclass
class Camera:
    f: float
    down: np.ndarray  # unit gravity direction, camera frame
    grid_dir: np.ndarray | None  # a horizontal direction of the surface's own lines, camera frame
    source: str  # "vanishing" | "fallback"
    focal_from_vp: bool = False


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


def _project_onto_plane(v: np.ndarray, normal: np.ndarray) -> np.ndarray | None:
    p = v - (v @ normal) * normal
    n = np.linalg.norm(p)
    return p / n if n > 1e-6 else None


def focal_from_orthogonal_vps(v1: np.ndarray, v2: np.ndarray, width: int, height: int) -> float | None:
    """Focal length that makes the directions of two vanishing points orthogonal."""
    cx, cy = width / 2, height / 2
    w1, w2 = v1[2], v2[2]
    a = (v1[0] - cx * w1) * (v2[0] - cx * w2) + (v1[1] - cy * w1) * (v2[1] - cy * w2)
    if abs(w1 * w2) < 1e-12:
        return None
    f2 = -a / (w1 * w2)
    return float(np.sqrt(f2)) if f2 > 0 else None


def estimate_camera(
    image_bgr: np.ndarray, mask: np.ndarray, surface: str, f: float, focal_known: bool = True
) -> Camera:
    """Gravity direction, grid direction and (optionally) focal length from vanishing points."""
    h, w = mask.shape
    long_side = max(w, h)
    ys = np.nonzero(mask)[0]
    mask_top = float(np.percentile(ys, 1)) if len(ys) else h / 2

    # Vanishing point of the surface's own lines (tile joints, skirting).
    hvp = None
    own = _line_segments(image_bgr, region=mask)
    own = own[_angles(own) < 60]  # horizontal-ish lines on / along the surface
    if surface == "wall":
        res = _ransac_vp(own, w, h)  # may be at infinity (wall facing camera)
        hvp = res[0] if res else None
    else:
        for region in (mask, None):  # own joints first, then any room line
            segs = _line_segments(image_bgr, region=region)
            ang = _angles(segs)
            res = _ransac_vp(segs[(ang > 12) & (ang < 78)], w, h, finite_within=4.0)
            if res:
                y = res[0][1] / res[0][2]
                # The horizon must be above the farthest visible part of the surface.
                if -1.5 * h < y < mask_top - 0.02 * h:
                    hvp = res[0]
                    break

    # Vertical vanishing point from wall edges / door frames (not floor joints).
    segs = _line_segments(image_bgr, exclude=None if surface == "wall" else mask)
    res = _ransac_vp(segs[_angles(segs) > 70], w, h)
    vvp = res[0] if res and res[1] >= 3 else None

    focal_from_vp = False
    if not focal_known and hvp is not None and vvp is not None:
        fe = focal_from_orthogonal_vps(hvp, vvp, w, h)
        if fe is not None and 0.4 * long_side <= fe <= 1.5 * long_side:
            f, focal_from_vp = fe, True
    Kinv = np.linalg.inv(intrinsics(f, w, h))

    down = None
    if vvp is not None:
        d = _unit(Kinv @ vvp)
        if d[1] < 0:
            d = -d
        roll = np.degrees(np.arctan2(d[0], d[1]))
        tilt = np.degrees(np.arccos(np.clip(d[1], -1, 1)))
        good = abs(roll) < 20 and tilt < 65
        if good and hvp is not None:
            # Both must be orthogonal; if not, one of them is not what we think.
            good = abs(_unit(Kinv @ hvp) @ d) < np.sin(np.radians(10))
        if good:
            down = d
    if down is None:
        if surface == "wall":
            down = np.array([0.0, 1.0, 0.0])
        else:
            if hvp is not None:
                horizon_y = hvp[1] / hvp[2]
            else:
                # Level camera puts the horizon at the image center; it must be
                # above the farthest visible part of the surface.
                horizon_y = min(h / 2, mask_top - 0.08 * h)
            phi = np.arctan2(h / 2 - horizon_y, f)
            down = np.array([0.0, np.cos(phi), np.sin(phi)])

    grid_dir = _project_onto_plane(Kinv @ hvp, down) if hvp is not None else None
    if grid_dir is None and len(own):
        # One horizontal edge (ceiling / floor junction, skirting) is enough once
        # gravity is known: its 3D direction lies in the plane through the camera
        # and the image line, and is horizontal.
        x1, y1, x2, y2 = own[np.argmax(np.hypot(own[:, 2] - own[:, 0], own[:, 3] - own[:, 1]))]
        line = np.cross([x1, y1, 1.0], [x2, y2, 1.0])
        d = np.cross(intrinsics(f, w, h).T @ line, down)
        if np.linalg.norm(d) > 1e-9:
            grid_dir = _unit(d)
    source = "vanishing" if (hvp is not None or vvp is not None or grid_dir is not None) else "fallback"
    return Camera(float(f), down, grid_dir, source, focal_from_vp)


# ---------------------------------------------------------------- plane fitting (3D points)


def fit_plane(
    points: np.ndarray, tol_frac: float = 0.015, iters: int = 300, seed: int = 0
) -> tuple[np.ndarray, float, float] | None:
    """RANSAC + least-squares plane through 3D points (N, 3).

    Returns (unit normal pointing away from the camera, distance, inlier fraction).
    """
    pts = np.asarray(points, np.float64)
    pts = pts[np.isfinite(pts).all(1)]
    if len(pts) < 50:
        return None
    rng = np.random.default_rng(seed)
    if len(pts) > 8000:
        pts = pts[rng.choice(len(pts), 8000, replace=False)]
    tol = tol_frac * float(np.median(np.linalg.norm(pts, axis=1)))
    best_inl, best_count = None, 0
    for _ in range(iters):
        a, b, c = pts[rng.choice(len(pts), 3, replace=False)]
        n = np.cross(b - a, c - a)
        norm = np.linalg.norm(n)
        if norm < 1e-9:
            continue
        n /= norm
        inl = np.abs(pts @ n - n @ a) < tol
        if inl.sum() > best_count:
            best_inl, best_count = inl, int(inl.sum())
    if best_inl is None:
        return None
    for _ in range(2):  # refine, then re-select inliers with the refined plane
        sel = pts[best_inl]
        centroid = sel.mean(0)
        n = np.linalg.svd(sel - centroid, full_matrices=False)[2][-1]
        d = float(n @ centroid)
        best_inl = np.abs(pts @ n - d) < tol
    if d < 0:
        n, d = -n, -d
    return n, d, float(best_inl.mean())


def sample_points(points: np.ndarray, valid: np.ndarray, stride: int, mask: np.ndarray,
                  erode: bool = True) -> np.ndarray:
    """3D points (stored at `stride`) that fall well inside `mask`.

    `erode=False` takes the points of the mask as they are: a surface thinner
    than the erosion (a countertop's slab edge is 40 mm, a few pixels in the
    photo) would lose all of its points.
    """
    if erode:
        k = max(3, int(0.01 * max(mask.shape)) | 1)
        inner = cv2.erode(mask.astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool)
        if inner.sum() < 0.2 * mask.sum():
            inner = mask
    else:
        inner = mask
    sub = inner[::stride, ::stride][: points.shape[0], : points.shape[1]]
    keep = sub & valid[: sub.shape[0], : sub.shape[1]]
    return points[: sub.shape[0], : sub.shape[1]][keep]


# ---------------------------------------------------------------- auto plane


def _surface_frame(
    surface: str,
    K: np.ndarray,
    mask: np.ndarray,
    down: np.ndarray,
    grid_dir: np.ndarray | None,
    normal: np.ndarray | None = None,
    distance: float | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """origin, e_u, e_v of the surface plane in camera coordinates (mm).

    Without a measured plane (normal, distance) a horizontal surface is placed
    at a typical camera height below the camera and a wall at a typical distance.
    """
    ys, xs = np.nonzero(mask)
    ray = _unit(np.linalg.inv(K) @ [xs.mean(), ys.mean(), 1.0])
    if surface == "wall":
        if normal is None:
            across = grid_dir if grid_dir is not None else _project_onto_plane(np.array([1.0, 0, 0]), down)
            normal = _unit(np.cross(across, down))
            if normal @ ray < 0:
                normal = -normal
            distance = float(normal @ ray) * DEFAULT_WALL_DISTANCE_MM
        e_v = _project_onto_plane(down, normal)
        if e_v is None:
            e_v = _project_onto_plane(np.array([0.0, 1, 0]), normal)
    else:
        if normal is None:
            normal, distance = down, CAMERA_HEIGHT_MM[surface]
        depth = grid_dir if grid_dir is not None else np.array([0.0, 0, 1])
        e_v = _project_onto_plane(depth, normal)
        if e_v is None:
            e_v = _project_onto_plane(np.array([0.0, 0, 1]), normal)
    e_u = np.cross(normal, e_v)
    origin = normal * distance

    # Orient the axes so u runs right and the quad is clockwise on screen.
    t = distance / max(float(normal @ ray), 1e-6)
    p = ray * t
    eps = 0.01 * np.linalg.norm(p)

    def px(x):
        q = K @ x
        return q[:2] / q[2]

    du, dv = px(p + eps * e_u) - px(p), px(p + eps * e_v) - px(p)
    if du[0] < 0:
        e_u, du = -e_u, -du
    if du[0] * dv[1] - du[1] * dv[0] < 0:
        e_v = -e_v
    return origin, e_u, e_v


def _quad_from_homography(H: np.ndarray, mask: np.ndarray, lo: float, hi: float,
                          min_edge_px: float = MIN_QUAD_EDGE_PX):
    """Rectangle spanning the lo..hi percentiles of the mask in plane coordinates."""
    ys, xs = np.nonzero(mask)
    pts = np.column_stack([xs, ys, np.ones_like(xs)]).astype(np.float64)
    if len(pts) > 20000:
        pts = pts[np.random.default_rng(0).choice(len(pts), 20000, replace=False)]
    uvw = pts @ np.linalg.inv(H).T
    uvw = uvw[uvw[:, 2] * np.sign(np.median(uvw[:, 2])) > 1e-12]
    uv = uvw[:, :2] / uvw[:, 2:]
    u0, u1 = np.percentile(uv[:, 0], [lo, hi])
    v0, v1 = np.percentile(uv[:, 1], [lo, hi])
    full_u = np.percentile(uv[:, 0], [2, 98])
    h, w = mask.shape

    def project(u0, u1, v0, v1):
        rect = np.array([[u0, v0, 1], [u1, v0, 1], [u1, v1, 1], [u0, v1, 1]])
        q = rect @ H.T
        return q[:, :2] / q[:, 2:]

    def on_screen(quad):
        return (quad >= 0).all() and (quad[:, 0] <= w).all() and (quad[:, 1] <= h).all()

    shrinks = grows = 0
    while True:
        quad = project(u0, u1, v0, v1)
        # Corners must stay on screen (or the user cannot drag them) and the
        # quad must pass the render validation; a smaller area is less extreme.
        if on_screen(quad) and quad_is_valid(quad, min_edge_px):
            break
        if on_screen(quad) and quad_is_valid(quad, 0.0) and grows < 20:
            # Only too short: a surface seen nearly edge-on in a small photo (a
            # worktop a few pixels tall). Shrinking can never fix that, so the
            # short sides grow around the centre. The quad only places the tile
            # grid on the plane (the alpha decides where the tile goes), so it may
            # reach beyond the strip.
            sides = np.linalg.norm(np.roll(quad, -1, 0) - quad, axis=1)  # u, v, u, v
            cu, cv = (u0 + u1) / 2, (v0 + v1) / 2
            hu, hv = max(u1 - u0, 1e-3) / 2, max(v1 - v0, 1e-3) / 2
            if min(sides[0], sides[2]) < min_edge_px:
                hu *= 1.5
            if min(sides[1], sides[3]) < min_edge_px:
                hv *= 1.5
            grown = (cu - hu, cu + hu, cv - hv, cv + hv)
            if not on_screen(project(*grown)):
                break  # no room to grow: unusable, as before
            u0, u1, v0, v1 = grown
            grows += 1
            continue
        cu, cv, k = (u0 + u1) / 2, (v0 + v1) / 2, 0.9 / 2
        u0, u1, v0, v1 = cu - (u1 - u0) * k, cu + (u1 - u0) * k, cv - (v1 - v0) * k, cv + (v1 - v0) * k
        shrinks += 1
        if shrinks == 20:
            break
    return quad, float(u1 - u0), float(v1 - v0), float(full_u[1] - full_u[0])


def _plane_from_frame(surface, K, mask, frame, source, f, min_edge_px: float = MIN_QUAD_EDGE_PX) -> Plane:
    H = plane_homography(K, *frame)
    lo, hi = (10, 90) if surface == "wall" else (25, 75)
    quad, w_mm, h_mm, full_w = _quad_from_homography(H, mask, lo, hi, min_edge_px)
    if surface == "wall" and source != "points":
        # No measured distance: assume the visible wall is a typical room width.
        s = DEFAULT_WALL_WIDTH_MM / max(full_w, 1e-6)
        w_mm, h_mm = w_mm * s, h_mm * s
    return Plane(quad, w_mm, h_mm, source, f)


def plane_from_points(
    image_bgr: np.ndarray, mask: np.ndarray, surface: str, f: float, points: np.ndarray
) -> Plane | None:
    """Plane fitted to metric 3D points (mm, camera frame) under the mask, or None if implausible."""
    fit = fit_plane(points)
    if fit is None:
        return None
    normal, distance, inliers = fit
    if inliers < MIN_PLANE_INLIERS:
        return None
    return plane_from_fit(image_bgr, mask, surface, f, normal, distance)


def plane_from_fit(
    image_bgr: np.ndarray, mask: np.ndarray, surface: str, f: float, normal: np.ndarray, distance: float,
    down: np.ndarray | None = None, grid_dir: np.ndarray | None = None,
    min_edge_px: float = MIN_QUAD_EDGE_PX, plausible: bool = True,
) -> Plane | None:
    """Editable quad for a known plane {X : normal @ X == distance} (mm, camera frame,
    distance > 0) under the mask, or None if implausible for `surface`.

    `down` (gravity, used by walls) and `grid_dir` (direction the tile rows run away
    from, used by horizontal surfaces) default to the vanishing-point estimate.
    `min_edge_px`: how short an edge of the quad may be (a countertop's edge is
    only a few pixels wide). `plausible=False` skips the checks that the plane is a
    room's wall or floor (a face of a box the customer clads: its top can be a hand's
    width below the camera, its side seen steeply)."""
    normal = np.asarray(normal, np.float64)
    h, w = mask.shape
    K = intrinsics(f, w, h)
    if surface == "wall":
        if plausible and abs(normal[1]) > np.sin(np.radians(35)):  # a wall must be roughly vertical
            return None
        if down is None:
            down = estimate_camera(image_bgr, mask, surface, f, focal_known=True).down
        grid = None
    else:
        tilt = np.degrees(np.arccos(np.clip(normal[1], -1, 1)))
        if plausible and (tilt > 75 or not (CAMERA_HEIGHT_RANGE_MM[0] <= distance <= CAMERA_HEIGHT_RANGE_MM[1])):
            return None
        down = normal
        grid = grid_dir if grid_dir is not None else estimate_camera(image_bgr, mask, surface, f, True).grid_dir
    frame = _surface_frame(surface, K, mask, down, grid, normal, distance)
    return _plane_from_frame(surface, K, mask, frame, "points", f, min_edge_px)


def auto_plane(
    image_bgr: np.ndarray,
    mask: np.ndarray,
    surface: str,
    f: float,
    focal_known: bool = True,
    points: np.ndarray | None = None,
) -> Plane:
    """Initial guess for the surface plane, returned as an editable quad.

    `points`: metric 3D points (N, 3) in mm under the mask, if a geometry model ran.
    `focal_known`: False lets vanishing points re-estimate the focal length.
    """
    if surface not in SURFACES:
        raise ValueError(f"surface must be one of {SURFACES}")
    h, w = mask.shape
    if not mask.any():
        raise ValueError("empty mask")

    if points is not None:
        plane = plane_from_points(image_bgr, mask, surface, f, points)
        if plane is not None:
            return plane

    cam = estimate_camera(image_bgr, mask, surface, f, focal_known)
    K = intrinsics(cam.f, w, h)
    frame = _surface_frame(surface, K, mask, cam.down, cam.grid_dir)
    return _plane_from_frame(surface, K, mask, frame, cam.source, cam.f)
