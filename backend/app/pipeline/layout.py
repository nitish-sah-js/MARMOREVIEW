"""Room planes from a semantic label map and metric 3D points (room scan).

Floor and ceiling are one plane each; wall points are split into separate walls by
sequential RANSAC; every countertop region gives a horizontal top plus, from its
remaining points, a vertical front edge. All planes are in the camera frame (mm,
x right, y down, z forward) as {X : normal @ X == distance} with distance > 0, so
the floor normal points down (along gravity) and the ceiling normal points up.

A class with too few valid points, or whose best plane is implausible, yields no
plane: a missing surface is better than a guessed one.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, replace

import cv2
import numpy as np

from .depth import RoomGeometry
from .geometry import CAMERA_HEIGHT_RANGE_MM, MIN_PLANE_INLIERS, intrinsics, sample_points
from .labels import CEILING, COUNTERTOP, FLOOR, OBJECT, WALL
from . import config, slab_edge

# Inlier bands are relative to the plane's distance: a monocular depth error of e % moves
# a point off its plane by e % of the plane's distance, whatever the viewing angle.
TOL_FRAC = 0.015  # narrowest band (and the band RANSAC hypotheses are scored with)
MAX_BAND = 0.10  # widest band: noisier points are not part of the plane
BAND_SIGMAS = 3.0  # adaptive band = 3 sigma of the residuals (MAD estimate)
# A countertop's own band: a worktop seen edge-on has a height error several
# times the floor's (the depth error grows as the surface is seen edge-on), but
# it must stay far tighter than the 700 mm of cabinet below it, or the fit
# swallows the cabinet and lands on the wrong plane.
MAX_COUNTER_BAND = 0.045
SUPPORT_TOL_FRAC = 0.03  # a pixel supports a plane if its point is within max(this, band)
MIN_POINTS = 100  # fewer valid points / inliers than this: no plane for the class / counter part
RANSAC_ITERS = 300
RANSAC_SAMPLE = 4000

MAX_WALLS = 4
WALL_MIN_BAND_MM = 40.0  # a wall's band is never narrower than this (`_with_min_band`)
WALL_MIN_BAND_CAP = 0.5  # ... as a share of its distance: a plane through the camera has no 40 mm
MIN_WALL_POINTS = 200
MIN_WALL_FRACTION = 0.05
WALL_TO_FLOOR_DEG = 10.0  # walls: normal within 10° of perpendicular to the floor normal
WALL_MAX_SIN_Y = np.sin(np.radians(35))  # walls without a floor: |n_y| < sin 35°
MERGE_DEG, MERGE_MM, MERGE_FRAC = 8.0, 150.0, 0.04  # |Δd| < max(150 mm, 4 % of d)
# With MARBLE_WALL_MERGE_GUARD: where the joined plane keeps under MERGE_KEEP_LARGER of the
# larger part's own points and the smaller part stands clear of the larger's plane (a step: its
# nearest points, the 5th percentile, more than MERGE_STEP_BANDS bands off it; a slice of a bent
# wall starts at the wall), the larger part keeps its own plane. Measured on the 36 benchmark
# rooms (docs/trace-dropped-walls-2026-12-06.md, 2a): of the 8 merges, 6 kept >= 99.3 % of the
# larger part; c096dcf65c3143b2 (a cistern box 119 mm before a wall) kept 37 %, its box 9.6 % of
# the distance off the wall (5 bands); 4c366313fc844257 (one wall in a bent depth map) kept 48 %,
# its slice 1.9 % off (1.2 bands): joined, that wall meets the floor on the right line.
MERGE_KEEP_LARGER = 0.9
MERGE_STEP_BANDS = 3.0

LEVEL_DEG = 10.0  # ceiling / countertop normals within 10° of the floor normal
MAX_TILT_DEG = 75.0  # horizontal planes without a floor (as in geometry.plane_from_points)
COUNTER_HEIGHT_MM = (600.0, 1200.0)
MAX_COUNTERS = 3
# A worktop the labeller did not name. OneFormer calls a concrete worktop on open
# shelving a "shelf" (its mean probability in that band is 1.9, against 0.07 for
# "counter"), so the countertop surfaces cannot come from the labeller alone: they
# are also looked for in the room - the object pixels' heights above the floor, and
# a horizontal plane per peak. These are the limits (measured on two real
# kitchens, 2026-11-14): the brick kitchen's worktop is at 925 mm with 75,102 px
# on the plane, the marble kitchen's counter at 664 mm with 31,540 px, the wall
# noise at 24 % inliers and the window sill at 3,108 scattered px.
WORKTOP_FIND = os.environ.get("MARBLE_WORKTOPS", "on").strip().lower() in ("on", "1", "true", "yes")
WORKTOP_HEIGHT_MM = (600.0, 1200.0)  # the depth's metric scale is off by 15-30 %
WORKTOP_PEAK_MM = 25.0  # the histogram's bin
WORKTOP_PEAK_WINDOW_MM = 75.0  # the points around a peak
WORKTOP_MIN_PX = 8000  # the plane's inliers
# ... and this share of the picture: a worktop is a big surface. A free-standing
# table or a box is not (the synthetic scene's box, 600 mm tall, covers 0.7 % of
# the picture; the two real kitchens' worktops cover 1.6 % and 5.0 %).
WORKTOP_MIN_FRACTION = 0.012
WORKTOP_MIN_FLATNESS = 0.5  # the inliers' share of the points near the peak
WORKTOP_BAND_FILL = 0.6  # the inliers fill this share of the rows they span
WORKTOP_MAIN_SHARE = 0.5  # one solid piece holds this share of a worktop's support
WORKTOP_STRAY_SHARE = 0.05  # a piece smaller than this share of the main one is a stray
# A worktop's size on its own plane (its points' 5-95 % extents): a toilet's
# cistern or a basin's rim is smaller, a worktop is at least a cabinet wide and
# a slab deep.
WORKTOP_MIN_LENGTH_MM = 600.0
WORKTOP_MIN_DEPTH_MM = 250.0
# Two coplanar pieces are one worktop only when nothing of the room's shell lies
# between them (a sink splits a worktop; a wall or the floor does not) and they
# are this close in 3D.
MERGE_MAX_GAP_MM = 1000.0
WORKTOP_STACK_OVERLAP = 0.5  # this share of the width: the candidates are one unit

# The worktops the labeller called "cabinet" are looked for by their height and
# their place in the picture. It is off by default, because it does not hold up on
# real kitchens (2026-11-14):
# - where the labeller found no counter at all (a concrete worktop it called
#   "cabinet" everywhere), there is no height to promote at, so nothing happens;
# - where it did find one, the band it promoted was the window sill next to the
#   worktop - that is at counter height too, and only the photo's lines could
#   tell them apart - and the worktop was split into two surfaces.
# A guessed worktop is worse than none, so the counters that were found are kept
# and the others are left alone. (The worktops found in the room itself,
# MARBLE_WORKTOPS, do not need a counter to start from.)
PROMOTE_COUNTER_TOPS = os.environ.get("MARBLE_PROMOTE_COUNTERS", "off").strip().lower() in ("on", "1", "true", "yes")
COUNTER_MIN_SPAN_MM = 100.0  # a countertop's top spans at least this much
COUNTER_HEIGHT_TOL_MM = 90.0  # the worktops of one kitchen are this close together
# (the depth model's error on a horizontal surface seen at a shallow angle is
# easily this much, so the tolerance has to be generous)
COUNTER_PROMOTE_FRAC = 0.10  # how near the plane a point must be to be on the worktop
COUNTER_PROMOTE_MM = 120.0  # how far along the surface it may be from the middle
# How wide a countertop's own band may be. It has to cover the depth model's
# error on a surface seen edge-on (which is why it is much wider than the
# floor's), but not so wide that the cabinet below joins the worktop - the
# cabinet is 700 mm away, so there is room.
MAX_COUNTER_BAND = 0.045
# The picture's worktop edges: long, nearly horizontal lines.
WORKTOP_MIN_LINE_PX = 70.0  # a worktop's edge is a long line
WORKTOP_MAX_LINE_DEG = 20.0  # nearly horizontal
WORKTOP_MIN_BAND_PX = 8.0  # the narrowest band between two edges
WORKTOP_MAX_BAND_PX = 90.0  # the widest: a worktop seen edge-on is a thin band
WORKTOP_EDGE_MARGIN_PX = 60.0  # how far the band reaches past its edges
# How far a front edge's top surface may extend back towards the wall. This is
# the fallback when no wall boundary is visible; the semantic wall normally
# gives the exact back edge.
COUNTER_TOP_MAX_PX = 180.0
# The end columns of an arm contain the side/end face, not the horizontal top.
# Leave them to the normal surface fit instead of painting a vertical strip.
COUNTER_TOP_END_MARGIN_PX = 30
# A recovered arm must be a broad horizontal surface, not a narrow side/end strip.
COUNTER_TOP_MIN_NEW_COLS = 80
COUNTER_TOP_MIN_NEW_HEIGHT_PX = 8
COUNTER_TOP_MAX_HEIGHT_RATIO = 0.6  # a top strip is broad, not a vertical side face
# If the top already has this many pixels in a column, it was detected; do
# not promote object-labelled furniture behind it.
COUNTER_TOP_DETECTED_MIN_PX = 8
# A labelled counter grows into the worktop-like objects on its own plane, joined to
# it (OneFormer calls the rest of a white worktop seen edge-on "cabinet").
COUNTER_GROW_SEED_PX = 2  # the labelled region is joined across this gap

# A countertop's edge (the slab's thickness): the points just below the top's plane.
# Without this the "edge" is fitted to the cabinet front below it - 700 mm of
# furniture - and the counter renders as a thick slab sticking out over it.
SLAB_MIN_MM = 8.0  # the thinnest edge we accept
SLAB_MAX_MM = 120.0  # the thickest (a slab is 20-40, a chunky edge 60)
SLAB_FRONT_FRAC = 0.25  # the front of the top: this share of its depth, nearest the camera
TOP_FACE_MM = 15.0  # the top's face: this tight a band under the rough fit
# The tile wraps the front edge of a countertop by the slab's thickness - not by the
# whole visible face (a concrete worktop is 100 mm thick and stays concrete).
SLAB_BAND_MM = 40.0
# The front edge of a worktop, found in the picture: the boundary of its surface is
# cut short by the depth (unreliable on a surface seen edge-on), so it is read off
# the surface's own boundary and straightened.
EDGE_RUN_TOL_PX = 8.0  # the boundary's noise: a run's points are within this of its line
EDGE_RUN_MIN_PTS = 30  # a shorter piece is not a front face
EDGE_MAX_OFF_PX = 12.0  # the seam may be this far from the surface's own boundary
MIN_FACE_MM = 300.0  # a front face shorter than this along its arm is not one
ARM_GROW_PX = 10.0  # an arm grows along its seam while the boundary is this close to it
MAX_COUNTER_EDGES = 4  # a worktop with a corner has one front face per arm

# Furniture labelled wall (a kitchen's counter body): a "wall" with most of another
# wall's points behind it, that other wall rising above it, is in the room, not its
# boundary; wall seen below worktop height apart from the rest of its wall (inside an
# open shelf / cabinet) is not tiled.
FRONT_OF_WALL_FRAC = 0.5  # of the other wall's support points beyond the plane's band
RISES_ABOVE_MM = 300.0  # the other wall's median height above the floor exceeds its own by this
LOW_WALL_MM = 900.0  # worktop height when no countertop was fitted
LOW_WALL_PCT = 95  # a wall piece is low if this percentile of its points' heights is
# With MARBLE_WALL_TOPS "rising above" also compares the walls' tops, this percentile of their
# points' heights, besides their medians: a half wall under a beam on the same plane has a low
# median and reaches the ceiling (1b3a64fb152a4180: median 677 mm, top 2395 mm, the wall behind
# 2232 mm at its median); a cabinet's plane ends at its worktop. The five planes the rule drops
# on the benchmark rooms have tops of 777 to 1198 mm and are dropped either way. Both must
# hold: by the tops alone seven benchmark rooms lost a wall today's rule keeps (one of them a
# wall the person kept), so the switch only ever keeps a wall.
WALL_TOP_PCT = 95

# Label specks: the labeller marks small blobs of an open floor (e.g. dark tiles of a
# checkerboard) as OBJECT ("rug"). Such a blob is floor if it is small, enclosed by floor
# label, lies on the floor plane and looks like the floor around it; anything else stays
# an object. Real furniture is far larger (a sofa / table / chair is several % of the
# photo; the false blobs seen were <= 0.3 %), and a small real thing still fails the
# plane test (it stands up) or the colour test (a mat differs from the floor).
# Colours are compared as Euclidean distance in OpenCV's 8-bit Lab (L* scaled by
# 255/100, a* and b* offset by 128, not scaled): 12 units are 4.7 (lightness only) to
# 12 (hue only) CIE76 Delta E. The false blobs seen were 0.2 - 4.1 units off.
SPECK_MAX_FRAC = 0.005  # of the image area
SPECK_ON_PLANE = 0.95  # fraction of its points within SUPPORT_TOL_FRAC of the floor plane
SPECK_MIN_POINTS = 4  # distinct valid grid points for the plane test to mean anything...
SPECK_MAX_DCOLOR_FEW_POINTS = 6.0  # ...with fewer (but some) only a near-invisible speck is floor
SPECK_RING_PX = 5  # the floor it must look like: label pixels this close around it
SPECK_MAX_DCOLOR = 12.0  # mean colour vs the ring's median, 8-bit Lab units (above)

# Floor the label model called wall (`reclaim_floor_walls`, MARBLE_FLOOR_RECLAIM, off by
# default). In the owner's window room (eb42e3d4445f4607, 2026-12-06) it called 26 % of a
# bay's bright floor "wall": pieces on the floor's plane that no wall owns, left bare. A
# piece is floor when it is level and no wall rises from it. Measured on that room's bay
# pieces and, with every wall plane taken away (each wall's foot then a candidate), on the
# feet of the walls of the 36 benchmark rooms:
RECLAIM_MIN_POINTS = 25  # distinct valid grid points to judge a piece (the bay's smallest had 31)
# At most this share of the pixels right above a piece is wall-labelled: the bay's pieces had
# 0-0.28 on the stored labels (one touches a reveal's foot), 0.19 on OneFormer's live labels;
# the walls' feet that looked level had 0.46-1.0 stored, 0.81-1.0 live.
RECLAIM_MAX_RISE = 1 / 3


@dataclass
class ScanPlane:
    id: str  # "floor", "ceiling", "wall-1".., "counter-1", "counter-1-edge"
    kind: str  # floor | wall | ceiling | countertop | counter_edge
    normal: np.ndarray  # (3,) unit, camera frame; points = {X : normal @ X == distance}
    distance: float  # mm, > 0
    support: np.ndarray  # (h, w) bool: label pixels assigned to this plane
    band: float = 0.0  # inlier band of the fit (fraction of distance): the points' noise
    # The pixels this plane owns beyond its support: the surface's own rows up to
    # its front seam and the slab's band at the front, where the depth is no
    # evidence (it is unreliable on a surface seen edge-on).
    own: np.ndarray | None = None
    # The columns a front face runs along (a countertop's edge only): the scan
    # keeps them, so the band can be computed again for another thickness.
    columns: np.ndarray | None = None
    # A wall's pixels that stand off its plane: a pilaster (`join_pilasters`). The depth is
    # no evidence against them (`coverage.surface_alphas` does not gate them).
    proud: np.ndarray | None = None


# ---------------------------------------------------------------- robust plane fitting


@dataclass
class _Fit:
    normal: np.ndarray
    distance: float
    band: float  # inlier band, fraction of distance

    def residual(self, pts: np.ndarray) -> np.ndarray:
        return np.abs(pts @ self.normal - self.distance)

    def inliers(self, pts: np.ndarray, band: float | None = None) -> np.ndarray:
        return self.residual(pts) < (self.band if band is None else band) * self.distance


def _refit(pts: np.ndarray) -> tuple[np.ndarray, float]:
    """Least-squares plane (unit normal, distance >= 0)."""
    c = pts.mean(0)
    n = np.linalg.svd(pts - c, full_matrices=False)[2][-1]
    d = float(n @ c)
    return (-n, -d) if d < 0 else (n, d)


def _refine(pts: np.ndarray, inl: np.ndarray, band: float | None = None,
            max_band: float = MAX_BAND) -> _Fit | None:
    """Least-squares plane on the inliers, with the inlier `band` given or adapted to the noise.

    Adaptive: the band starts at TOL_FRAC and becomes BAND_SIGMAS x the residual sigma
    (a robust MAD of the residuals of the points near the plane); this keeps a noisy
    surface in one piece instead of peeling it into parallel slices. It is used on
    single-surface point sets (the floor, a countertop's top): next to a large
    perpendicular surface (a countertop above its front) the neighbour's points
    would inflate the estimate. The fit itself uses the points within 2/3 of the
    band so points of a neighbouring surface at the edge of the band (along a
    corner) don't tilt it.
    """
    adaptive = band is None
    band = TOL_FRAC if adaptive else band
    fit = None
    for _ in range(5 if adaptive else 3):
        if inl.sum() < 3:
            return None
        n, d = _refit(pts[inl])
        if d <= 0:
            return None
        rel = np.abs(pts @ n - d) / d
        if adaptive:
            # The noise of the surface itself. The residuals of the points near
            # the plane (not only of the ones already inside the band, which are
            # a truncated sample and would understate it).
            #
            # A quantile, not the median: the plane is fitted to the points, so
            # the spread is one-sided (the outliers sit above it) and the median
            # absolute deviation would halve it.
            near = rel < max(3 * band, 0.02)
            if near.any():
                q = float(np.quantile(rel[near], 0.9))
                band = float(np.clip(BAND_SIGMAS * q, TOL_FRAC, max_band))
        fit = _Fit(n, d, band)
        inl = rel < band * 2 / 3
    return fit


def _ransac(
    pts: np.ndarray, accept, rng: np.random.Generator, normal: np.ndarray | None = None,
    band: float | None = None, max_band: float = MAX_BAND,
):
    """Plane with the most inliers among those whose normal passes `accept(n)` (sign-free).

    With a known `normal` (level planes once the floor is known) each hypothesis is one
    point, which finds a small countertop among many front points; the refined normal
    is still fitted. `band`: inlier band (fraction of distance), None = adapt to the
    points. `max_band`: how wide the adaptive band may grow. Returns (_Fit with
    distance > 0, inlier mask over `pts`) or None.
    """
    if len(pts) < MIN_POINTS:
        return None
    # Free hypotheses are scored with a band relative to each point's distance (a band
    # relative to the hypothesis' distance would favour far planes); with a fixed normal
    # the band is relative to the hypothesis' distance, so a level plane close to the
    # camera (a countertop 500 mm below it) doesn't swallow a slice of its front.
    frac = TOL_FRAC if band is None else band
    tol = TOL_FRAC * np.linalg.norm(pts, axis=1)
    idx = rng.choice(len(pts), RANSAC_SAMPLE, replace=False) if len(pts) > RANSAC_SAMPLE else np.arange(len(pts))
    sub, sub_tol = pts[idx], tol[idx]
    best, best_count = None, 0
    for _ in range(RANSAC_ITERS):
        if normal is not None:
            a, n = sub[rng.integers(len(sub))], normal
        else:
            a, b, c = sub[rng.choice(len(sub), 3, replace=False)]
            n = np.cross(b - a, c - a)
            norm = np.linalg.norm(n)
            if norm < 1e-9:
                continue
            n /= norm
            if not accept(n):
                continue
        t = sub_tol if normal is None else frac * abs(n @ a)
        count = int((np.abs(sub @ n - n @ a) < t).sum())
        if count > best_count:
            best, best_count = (n, float(n @ a)), count
    if best is None:
        return None
    if normal is not None:
        tol = frac * abs(best[1])
    fit = _refine(pts, np.abs(pts @ best[0] - best[1]) < tol, band, max_band)
    if fit is None or not accept(fit.normal):
        return None
    return fit, fit.inliers(pts)


def _angle(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.degrees(np.arccos(np.clip(abs(a @ b), 0.0, 1.0))))


def _vertical(floor_n: np.ndarray | None):
    if floor_n is not None:
        return lambda n: abs(n @ floor_n) < np.sin(np.radians(WALL_TO_FLOOR_DEG))
    return lambda n: abs(n[1]) < WALL_MAX_SIN_Y


def _level(floor_n: np.ndarray | None):
    if floor_n is not None:
        return lambda n: _angle(n, floor_n) < LEVEL_DEG
    return lambda n: abs(n[1]) >= np.cos(np.radians(MAX_TILT_DEG))


# ---------------------------------------------------------------- support masks


class _PixelPoints:
    """Nearest stored 3D point for full-resolution pixels."""

    def __init__(self, geo: RoomGeometry, shape: tuple[int, int]):
        h, w = shape
        ph, pw = geo.valid.shape
        if (ph, pw) != (-(-h // geo.stride), -(-w // geo.stride)):
            raise ValueError(f"labels {shape} do not match the point grid {(ph, pw)} at stride {geo.stride}")
        self.iy = np.minimum(np.rint(np.arange(h) / geo.stride).astype(int), ph - 1)
        self.ix = np.minimum(np.rint(np.arange(w) / geo.stride).astype(int), pw - 1)
        self.geo = geo

    def assign(self, mask: np.ndarray, planes: list[_Fit]) -> list[np.ndarray]:
        """Split `mask` among `planes`: each pixel goes to the plane nearest its point, if
        within that plane's support band; pixels without a valid point go nowhere."""
        out = [np.zeros(mask.shape, bool) for _ in planes]
        ys, xs = np.nonzero(mask)
        if not len(ys) or not planes:
            return out
        gy, gx = self.iy[ys], self.ix[xs]
        ok = self.geo.valid[gy, gx]
        ys, xs, gy, gx = ys[ok], xs[ok], gy[ok], gx[ok]
        pts = self.geo.points[gy, gx].astype(np.float64)
        rel = np.stack([p.residual(pts) / p.distance for p in planes], 1)
        best = rel.argmin(1)
        bands = np.array([max(SUPPORT_TOL_FRAC, p.band) for p in planes])
        near = rel[np.arange(len(best)), best] < bands[best]
        for i in range(len(planes)):
            sel = near & (best == i)
            out[i][ys[sel], xs[sel]] = True
        return out


# ---------------------------------------------------------------- per class


def _class_points(labels: np.ndarray, code: int, geo: RoomGeometry) -> np.ndarray:
    mask = labels == code
    if not mask.any():
        return np.empty((0, 3))
    return sample_points(geo.points, geo.valid, geo.stride, mask).astype(np.float64)


def _fit_floor(pts: np.ndarray, rng) -> _Fit | None:
    res = _ransac(pts, _level(None), rng)
    if res is None:
        return None
    fit, inl = res
    lo, hi = CAMERA_HEIGHT_RANGE_MM
    if fit.normal[1] <= 0 or not (lo <= fit.distance <= hi) or inl.mean() < MIN_PLANE_INLIERS:
        return None  # not below the camera, or does not explain the floor points
    return fit


def _fit_ceiling(pts: np.ndarray, floor_n, band, rng) -> _Fit | None:
    res = _ransac(pts, _level(floor_n), rng, floor_n, band)
    if res is None:
        return None
    fit, inl = res
    up = -floor_n if floor_n is not None else np.array([0.0, -1, 0])
    if fit.normal @ up <= 0 or inl.mean() < MIN_PLANE_INLIERS:
        return None  # must be above the camera
    return fit


def _same_plane(a: _Fit, b: _Fit) -> bool:
    d_tol = max(MERGE_MM, MERGE_FRAC * max(a.distance, b.distance))
    return a.normal @ b.normal > np.cos(np.radians(MERGE_DEG)) and abs(a.distance - b.distance) < d_tol


def _one_bent_wall(a: tuple[_Fit, np.ndarray], b: tuple[_Fit, np.ndarray]) -> bool:
    """Two wall planes (each with its points) that are one wall the depth map bends: within
    MERGE_DEG, and more than half of the smaller part's points within the larger plane's own
    support band (`_PixelPoints.assign` would give them to it anyway). `_same_plane` asks how
    far apart the planes are at the camera, which says little about a wall seen at a slant:
    1.6 degrees along a 5 m wall is 150 mm there, where the planes cross on the wall itself
    (1b3a64fb152a4180: 153 mm, the smaller part a median 1.3 bands off the larger). On the 36
    benchmark rooms no pair the merge leaves apart passes (the nearest: 2.1 bands, 2 allowed)."""
    larger, smaller = (a, b) if len(a[1]) >= len(b[1]) else (b, a)
    if larger[0].normal @ smaller[0].normal <= np.cos(np.radians(MERGE_DEG)):
        return False
    off = larger[0].residual(smaller[1]) / larger[0].distance
    return float(np.median(off)) < max(SUPPORT_TOL_FRAC, larger[0].band)


def _fit_walls(pts: np.ndarray, floor_n, band, rng) -> list[_Fit]:
    min_count = max(MIN_WALL_POINTS, MIN_WALL_FRACTION * len(pts))
    accept = _vertical(floor_n)
    found: list[tuple[_Fit, np.ndarray]] = []  # plane, its inlier points
    remaining = pts
    for _ in range(MAX_WALLS + 2):  # a few spare: some may merge
        if len(remaining) < min_count:
            break
        res = _ransac(remaining, accept, rng, band=band)
        if res is None or res[1].sum() < min_count:
            break
        found.append((res[0], remaining[res[1]]))
        remaining = remaining[~res[1]]

    guard = config.wall_merge_guard_enabled()
    bent = config.bent_wall_merge_enabled()
    merged = True
    while merged:  # merge near-identical planes (one wall split in two)
        merged = False
        for i in range(len(found)):
            for j in range(i + 1, len(found)):
                if _same_plane(found[i][0], found[j][0]) or (bent and _one_bent_wall(found[i], found[j])):
                    union = np.vstack([found[i][1], found[j][1]])
                    fit = _refine(union, np.ones(len(union), bool), band)
                    if fit is not None and guard:
                        larger, smaller = ((found[i], found[j]) if len(found[i][1]) >= len(found[j][1])
                                           else (found[j], found[i]))
                        step = np.percentile(larger[0].residual(smaller[1]), 5) / larger[0].distance
                        if (fit.inliers(larger[1]).mean() < MERGE_KEEP_LARGER
                                and step > MERGE_STEP_BANDS * larger[0].band):
                            fit = larger[0]  # a step joined to the wall: keep the wall's own
                    if fit is not None:
                        found[i] = (fit, union)
                        del found[j]
                        merged = True
                        break
            if merged:
                break
    found = [f for f in found if accept(f[0].normal)]
    found.sort(key=lambda f: -len(f[1]))
    if config.late_wall_cap_enabled():
        # MAX_WALLS is counted in drop_furniture_walls, among the walls it leaves: counted
        # here, a plane dropped there as furniture had taken a real wall's place.
        return _with_min_band([f for f, _ in found])
    return _with_min_band([f for f, _ in found[:MAX_WALLS]])


def _with_min_band(fits: list[_Fit]) -> list[_Fit]:
    """Each wall with a band of at least `WALL_MIN_BAND_MM` (`MARBLE_WALL_MIN_BAND`). The band is a
    share of the plane's distance, so for a wall the camera stands beside it is a few mm and the
    wall's own points, a few mm off a plane fitted through a bent depth map, fall outside it. The
    planes are not refitted: only how far from them a point still belongs to them."""
    if not config.wall_min_band_enabled():
        return fits
    return [_Fit(f.normal, f.distance,
                 max(f.band, min(WALL_MIN_BAND_MM / max(f.distance, 1e-6), WALL_MIN_BAND_CAP)))
            for f in fits]


def _heights(pts: np.ndarray, floor: _Fit) -> np.ndarray:
    """The height of every point above the floor, in mm."""
    return floor.distance - (pts @ floor.normal)


def _top_face(pts: np.ndarray, on_top: np.ndarray, floor: _Fit | None):
    """The points of the top's face, and the top's height above the floor.

    A tight band: a slab is 40 mm thick, so a wide band would mix its edge into
    the top and tilt it; the noise is a few mm, so a tight band holds the top's
    face alone.
    """
    if floor is None:
        return None, 0.0
    top_pts = pts[on_top]
    if len(top_pts) < MIN_POINTS:
        return None, 0.0
    heights = _heights(pts, floor)
    h_top = float(np.median(floor.distance - (top_pts @ floor.normal)))
    band = np.abs(heights - h_top) < TOP_FACE_MM
    if int(band.sum()) < MIN_POINTS:
        return None, h_top
    return pts[band], h_top


def _slab_edge_points(pts: np.ndarray, on_top: np.ndarray, floor: _Fit | None, h_top: float):
    """The points of a slab's edge: just below the top's plane and at its front.

    The edge of a countertop is a band 20-40 mm tall under the top's front
    boundary. Below it is the cabinet - furniture, not the counter - so the band
    is what separates the slab from the cabinet.
    """
    if floor is None:
        return None
    top_pts = pts[on_top]
    if len(top_pts) < MIN_POINTS:
        return None
    heights = _heights(pts, floor)
    band = (heights > h_top - SLAB_MAX_MM) & (heights < h_top - SLAB_MIN_MM)
    if not band.any():
        return None
    # the front of the top: the side nearest the camera (a slab's edge is there)
    z_top = top_pts[:, 2]
    z_near, z_far = float(z_top.max()), float(z_top.min())
    front = band & (pts[:, 2] >= z_near - SLAB_FRONT_FRAC * max(z_near - z_far, 1.0))
    if int(front.sum()) < MIN_POINTS:
        front = band
    return pts[front]


def _fit_vertical_plane(pts: np.ndarray, down: np.ndarray, band: float) -> _Fit | None:
    """A plane with a horizontal normal (a vertical face), fitted to `pts`.

    The points of a slab's edge are spread over its thickness (40 mm) and are
    noisy, so a free plane fit picks the thickness instead of the face. The
    gravity direction is known, so the normal is constrained to be horizontal:
    the points' gravity component is dropped and a line is fitted to what is
    left. Returns None if there is nothing to fit.
    """
    got = slab_edge.vertical_plane(pts, down, band)
    if got is None:
        return None
    normal, distance = got
    return _Fit(normal, distance, band)


def _in_front_of(edge: _Fit, top: _Fit, pts: np.ndarray) -> bool:
    """Does the edge's plane stand in front of the top's surface?

    The edge is the slab's front face: it is nearer to the camera than the
    worktop's top, so the rays through the top's points cross it first. A fit
    that is behind the top (the depth is noisy on a surface seen edge-on and the
    fit then latches onto something further away) would take the top's pixels
    away when the two are composed, so it is not used."""
    if len(pts) < MIN_POINTS:
        return False
    d = pts / np.linalg.norm(pts, axis=1, keepdims=True)  # the ray of every point
    cos_top = d @ top.normal
    cos_edge = d @ edge.normal
    ok = (cos_top > 1e-3) & (cos_edge > 1e-3)
    if not ok.any():
        return False
    t_top = top.distance / cos_top[ok]
    t_edge = edge.distance / cos_edge[ok]
    return float(np.median(t_edge < t_top)) > 0.5


def _fit_counter(pts: np.ndarray, floor: _Fit | None, rng):
    """(top, edge or None) of one countertop region, or None without a plausible top."""
    floor_n = floor.normal if floor is not None else None
    band = floor.band if floor is not None else None
    pool = pts
    for _ in range(3):  # a horizontal slice of the front can win RANSAC; it fails refinement
        # A countertop is seen at a shallow angle, so its height error is several
        # times the floor's (the depth error grows as a surface is seen edge-on:
        # 3 m away and 0.9 m above the camera, a 4 % depth error is 90 mm of
        # height). It therefore gets its own band, measured on itself - the
        # floor's is far too tight for it.
        res = _ransac(pool, _level(floor_n), rng, floor_n, band=None, max_band=MAX_COUNTER_BAND)
        if res is None:
            return None
        top, inl = res
        ok = inl.sum() >= MIN_POINTS
        if ok and floor is not None:
            height = floor.distance - np.sign(top.normal @ floor_n) * top.distance
            ok = COUNTER_HEIGHT_MM[0] <= height <= COUNTER_HEIGHT_MM[1]
        if ok:
            break
        pool = pool[~inl]
    else:
        return None
    on_top = top.inliers(pts)
    # The top's face, refitted on its own: a slab's edge is 40 mm below it and
    # would tilt the top.
    face, h_top = _top_face(pts, on_top, floor)
    if face is not None:
        n, d = _refit(face)
        if _level(floor_n)(n):
            top = _Fit(n, d, top.band)
    # The edge is the slab's thickness under the top's front - not the cabinet
    # front below it, which is 700 mm of furniture.
    edge_pts = _slab_edge_points(pts, on_top, floor, h_top)
    edge = None
    if edge_pts is not None and len(edge_pts) >= MIN_POINTS:
        # the edge's noise is the top's (it is the same slab)
        cand = _fit_vertical_plane(edge_pts, floor_n, top.band)
        if cand is not None:
            inl = cand.inliers(edge_pts)
            if inl.any():
                h_edge = float(np.median(floor.distance - (edge_pts[inl] @ floor.normal)))
                # only a slab's thickness below the top is an edge
                if h_top - SLAB_MAX_MM <= h_edge <= h_top - SLAB_MIN_MM:
                    # and it must stand in front of the top's surface
                    if _in_front_of(cand, top, pts[on_top]):
                        edge = cand
    # Refit both without the points along their shared corner, which lie inside both
    # bands and would tilt the (small) top towards the front.
    if edge is not None:
        on_edge = edge.inliers(pts)
        if (on_top & ~on_edge).sum() >= MIN_POINTS:
            n, d = _refit(pts[on_top & ~on_edge])
            top = _Fit(n, d, top.band) if _level(floor_n)(n) else top
        if (on_edge & ~on_top).sum() >= MIN_POINTS:
            n, d = _refit(pts[on_edge & ~on_top])
            edge = _Fit(n, d, edge.band) if _vertical(floor_n)(n) else edge
    return top, edge


# ---------------------------------------------------------------- entry point


def _worktop_bands(image_bgr: np.ndarray, p: np.ndarray, sample: np.ndarray,
                   heights: list[float]) -> list[tuple[float, float, float]]:
    """The bands of the picture that look like a worktop: (x0, x1, y) of a surface
    between two long, nearly horizontal lines of the photo.

    A countertop is bounded by its front edge (a long line) and the wall or the
    back of the counter behind it (another). The lines are found with the same
    LSD detector the app uses elsewhere; a pair of nearly parallel lines that
    enclose some of the candidate points is a worktop.
    """
    if image_bgr is None or len(p) < MIN_POINTS:
        return []
    from .geometry import _line_segments

    h, w = image_bgr.shape[:2]
    segs = _line_segments(image_bgr)
    if len(segs) == 0:
        return []
    length = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
    angle = np.degrees(np.arctan2(np.abs(segs[:, 3] - segs[:, 1]), np.abs(segs[:, 2] - segs[:, 0])))
    # long, nearly horizontal lines: the edges of a worktop
    lines = segs[(length > WORKTOP_MIN_LINE_PX) & (angle < WORKTOP_MAX_LINE_DEG)]
    if len(lines) < 2:
        return []
    ys, xs = sample[:, 0], sample[:, 1]
    bands = []
    for i, a in enumerate(lines):
        for b in lines[i + 1:]:
            if abs(a[1] - a[3] - (b[1] - b[3])) > WORKTOP_MAX_LINE_DEG:
                continue  # not nearly parallel
            # the band between them, in image coordinates: the front edge and
            # the edge behind it, both running along the worktop
            ax, ay = float(a[0]), float(a[1])
            bx, by = float(b[0]), float(b[1])
            # the two lines' midpoints and the gap between them
            ma = (ax + float(a[2])) / 2, (ay + float(a[3])) / 2
            mb = (bx + float(b[2])) / 2, (by + float(b[3])) / 2
            if abs(ma[1] - mb[1]) > WORKTOP_MAX_BAND_PX:
                continue  # too far apart to be one worktop
            x0 = max(0.0, min(ma[0], mb[0]) - WORKTOP_EDGE_MARGIN_PX)
            x1 = min(float(w), max(ma[0], mb[0]) + WORKTOP_EDGE_MARGIN_PX)
            y = 0.5 * (ma[1] + mb[1])
            if x1 - x0 < WORKTOP_MIN_BAND_PX:
                continue
            # some of the candidate points must be inside the band
            inside = (np.abs(ys - y) < 0.5 * WORKTOP_MAX_BAND_PX) & (xs > x0) & (xs < x1)
            if int(inside.sum()) < MIN_POINTS:
                continue
            bands.append((x0, x1, y))
    return bands


def _in_bands(sample: np.ndarray, bands: list[tuple[float, float, float]]) -> np.ndarray:
    """Which of the given pixels lie in one of the picture's worktop bands."""
    out = np.zeros(len(sample), bool)
    ys, xs = sample[:, 0], sample[:, 1]
    for x0, x1, y in bands:
        out |= (np.abs(ys - y) < WORKTOP_MAX_BAND_PX / 2) & (xs > x0) & (xs < x1)
    return out


def _promote_counter_tops(labels: np.ndarray, geo: RoomGeometry, floor: _Fit,
                          heights: list[float], image_bgr: np.ndarray | None = None,
                          rng=None) -> np.ndarray:
    """The other worktops of the same kitchen: the pixels to promote (a mask).

    OneFormer often calls a whole kitchen unit "cabinet" and never "counter",
    so its tops come out as objects and are never tiled - and no threshold on
    the model's own score separates them (it scores a real counter 0.86 and the
    one it missed 0.07, a wardrobe even less).

    What does separate them is the room: the worktops of one kitchen are all at
    the same height. Where the labeller did see a counter, the other tops -
    which it calls "cabinet" - are at that height too, and they are promoted.
    A wardrobe, a table or a shelf at another height stays an object, which is
    where an unsure pixel belongs.

    The depth model is too noisy to say *where* such a worktop ends (a surface
    seen edge-on scatters its points over several centimetres), so the photo
    says: a worktop is the band between two long, nearly horizontal lines of the
    picture - its front edge and the wall behind it.
    """
    promoted = np.zeros(labels.shape, bool)
    if floor is None or not heights:
        return promoted
    obj = labels == OBJECT
    if not obj.any():
        return promoted
    h, w = labels.shape
    pts = geo.points
    gy = np.minimum(np.arange(h) // geo.stride, pts.shape[0] - 1)
    gx = np.minimum(np.arange(w) // geo.stride, pts.shape[1] - 1)
    cand = obj & geo.valid[gy[:, None], gx[None, :]]
    if not cand.any():
        return promoted
    sample = np.argwhere(cand)
    p = pts[gy[sample[:, 0]], gx[sample[:, 1]]].astype(np.float64)
    floor_n = floor.normal
    above = floor.distance - (p @ floor_n)
    # only the worktop height of the counters we found
    near = np.zeros(len(p), bool)
    for height in heights:
        near |= np.abs(above - height) < COUNTER_HEIGHT_TOL_MM
    p, sample = p[near], sample[near]
    if len(p) < MIN_POINTS:
        return promoted
    # the picture says where the worktop ends: it is the band between two long,
    # nearly horizontal lines (its front edge and the wall behind it)
    bands = _worktop_bands(image_bgr, p, sample, heights) if image_bgr is not None else []
    for _ in range(MAX_COUNTERS):
        res = _ransac(p, _level(floor_n), rng, floor_n, floor.band, max_band=MAX_COUNTER_BAND)
        if res is None:
            break
        fit, inl = res
        if int(inl.sum()) < MIN_POINTS:
            break
        height = floor.distance - np.sign(fit.normal @ floor_n) * fit.distance
        if not any(abs(height - hh) < COUNTER_HEIGHT_TOL_MM for hh in heights):
            break
        # a real surface, not a patch: it must span a countertop's width
        axis_u = np.cross(fit.normal, floor_n)
        norm_u = np.linalg.norm(axis_u)
        if norm_u < 1e-6:
            break
        axis_u = axis_u / norm_u
        axis_v = np.cross(fit.normal, axis_u)
        if max(float(np.ptp(p[inl] @ axis_u)), float(np.ptp(p[inl] @ axis_v))) < COUNTER_MIN_SPAN_MM:
            break
        # The worktop: the band of the picture between the lines that bound it,
        # with the points near the plane. The depth alone cannot say where the
        # surface ends (a worktop seen edge-on scatters its points over several
        # centimetres), and promoting only the closest points would leave a
        # speckled countertop that renders as speckles.
        on = np.abs(p @ fit.normal - fit.distance) < COUNTER_PROMOTE_FRAC * fit.distance
        if bands:
            on &= _in_bands(sample, bands)
        if int(on.sum()) < MIN_POINTS:
            on = np.abs(p @ fit.normal - fit.distance) < fit.band * fit.distance
        sel = sample[on]
        promoted[sel[:, 0], sel[:, 1]] = True
        p, sample = p[~on], sample[~on]
        if len(p) < MIN_POINTS:
            break
    return promoted


def _main_piece(support: np.ndarray) -> tuple[np.ndarray, float]:
    """The support's largest connected piece, and its share of the support."""
    n, comp, stats, _ = cv2.connectedComponentsWithStats(support.astype(np.uint8), connectivity=8)
    if n < 2:
        return np.zeros_like(support), 0.0
    big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return comp == big, float(stats[big, cv2.CC_STAT_AREA]) / max(int(support.sum()), 1)


def _band_shape(support: np.ndarray) -> bool:
    """The pixels of a worktop lie in a band across the picture, not in blobs.

    A window sill or a bit of wall scatters over many rows; a worktop is one
    surface: one solid piece holds most of the support, and the rows it covers
    are (nearly) all there. Measured on that piece: a few points elsewhere at the
    same height (a bucket's rim) stretched the rows and failed an L-shaped
    worktop."""
    main, share = _main_piece(support)
    if share < WORKTOP_MAIN_SHARE:
        return False
    rows = np.nonzero(main.any(axis=1))[0]
    if len(rows) < 2:
        return False
    return len(rows) >= WORKTOP_BAND_FILL * (rows[-1] - rows[0] + 1)


def _worktop_size(pts: np.ndarray, normal: np.ndarray) -> tuple[float, float]:
    """A surface's length and depth on its plane: the 5-95 % extents of its points
    along their two principal directions (mm)."""
    if len(pts) < 3:
        return 0.0, 0.0
    n = normal / max(float(np.linalg.norm(normal)), 1e-9)
    q = pts - pts.mean(0)
    q = q - np.outer(q @ n, n)  # onto the plane
    try:
        _, _, vt = np.linalg.svd(q[:: max(len(q) // 4000, 1)], full_matrices=False)
    except np.linalg.LinAlgError:
        return 0.0, 0.0
    ext = []
    for axis in vt[:2]:
        t = q @ axis
        ext.append(float(np.percentile(t, 95) - np.percentile(t, 5)))
    return max(ext), min(ext)


def _keep_topmost(found: list) -> list:
    """The candidates that stack are one unit: keep the highest of each.

    A shelf board under a worktop is not a worktop, and the worktop is the
    higher one (the slab is on top, the shelf is inside the cabinet below it).
    Two candidates are one unit when they cover the same part of the picture."""
    kept: list = []
    for fit, support, height in sorted(found, key=lambda f: -f[2]):
        cols = support.any(axis=0)
        for other in kept:
            other_cols = other[1].any(axis=0)
            overlap = int((cols & other_cols).sum())
            if overlap >= WORKTOP_STACK_OVERLAP * min(int(cols.sum()), int(other_cols.sum())):
                break
        else:
            kept.append((fit, support, height))
    return kept


def _worktop_planes(labels: np.ndarray, geo: RoomGeometry, floor: _Fit, rng, hints=None):
    """The counter-height horizontal surfaces the labeller did not name.

    OneFormer calls a concrete worktop on open shelving a "shelf", so the
    countertop surfaces cannot come from the labeller alone: they are also looked
    for in the room. The object pixels' heights above the floor are histogrammed
    (a flat surface's pixels sit at about one height), every peak is a candidate
    and a horizontal plane is fitted to the points around it.

    A candidate is a worktop when it is level, flat, big enough, at counter
    height and shaped like a band across the picture. The candidates that stack
    are one unit, and the highest of them is the worktop (see `_keep_topmost`).

    With the label model's classes (`hints`, `labels.ClassHints`), only the
    objects a worktop is mistaken for (shelf, cabinet...) are looked at: a
    toilet's lid or a basin's rim is level and at counter height too, and was
    found as a worktop. Without them, every object is, and the size on the plane
    keeps the smaller ones out.

    Returns (fit, support, height) per worktop: the support are the picture
    pixels that lie on the plane."""
    pix = _PixelPoints(geo, labels.shape)
    cand = labels == OBJECT
    if hints is not None:
        cand &= hints.worktop_like & ~hints.fixtures
    ys, xs = np.nonzero(cand)
    gy, gx = pix.iy[ys], pix.ix[xs]
    ok = geo.valid[gy, gx]
    ys, xs, gy, gx = ys[ok], xs[ok], gy[ok], gx[ok]
    p = geo.points[gy, gx].astype(np.float64)
    heights = floor.distance - (p @ floor.normal)

    lo, hi = WORKTOP_HEIGHT_MM
    sel = (heights > lo) & (heights < hi)
    ys, xs, p, heights = ys[sel], xs[sel], p[sel], heights[sel]
    # A worktop is a big surface: a free-standing table or a box is not.
    min_px = max(WORKTOP_MIN_PX, WORKTOP_MIN_FRACTION * labels.size)
    if len(p) < min_px:
        return []

    # the peaks of the heights
    bins = np.arange(lo, hi + WORKTOP_PEAK_MM, WORKTOP_PEAK_MM)
    hist, _ = np.histogram(heights, bins)
    peaks = [lo + (k + 0.5) * WORKTOP_PEAK_MM
             for k in range(1, len(hist) - 1)
             if hist[k] >= hist[k - 1] and hist[k] >= hist[k + 1] and hist[k] >= min_px // 2]

    found = []
    for peak in peaks:
        near = np.abs(heights - peak) <= WORKTOP_PEAK_WINDOW_MM
        if int(near.sum()) < min_px:
            continue
        # the same fit as a labelled counter: a horizontal plane, with the
        # counter's own (wider) band - a worktop seen edge-on is noisy.
        res = _ransac(p[near], _level(floor.normal), rng, floor.normal, band=None,
                      max_band=MAX_COUNTER_BAND)
        if res is None:
            continue
        fit, inl = res
        if int(inl.sum()) < min_px or float(inl.mean()) < WORKTOP_MIN_FLATNESS:
            continue
        height = floor.distance - np.sign(fit.normal @ floor.normal) * fit.distance
        if not (lo <= height <= hi):
            continue
        support = np.zeros(labels.shape, bool)
        support[ys[near][inl], xs[near][inl]] = True
        if not _band_shape(support):
            continue
        # the strays at the same height (a bucket's rim) are not the worktop's
        n, comp, stats, _ = cv2.connectedComponentsWithStats(support.astype(np.uint8), connectivity=8)
        if n > 2:
            biggest = int(stats[1:, cv2.CC_STAT_AREA].max())
            keep = np.nonzero(stats[:, cv2.CC_STAT_AREA] >= WORKTOP_STRAY_SHARE * biggest)[0]
            support = np.isin(comp, keep[keep > 0])
        length, depth = _worktop_size(p[near][inl], fit.normal)
        if length < WORKTOP_MIN_LENGTH_MM or depth < WORKTOP_MIN_DEPTH_MM:
            continue
        found.append((fit, support, height))
    return _keep_topmost(found)


def _front_boundary(support: np.ndarray) -> np.ndarray:
    """The surface's front edge in the picture: its lowest row per column.

    A worktop is seen from above, so its near edge is the lower boundary of its
    surface."""
    cols = np.nonzero(support.any(axis=0))[0]
    if not len(cols):
        return np.empty((0, 2), np.float64)
    rows = support.shape[0] - 1 - np.argmax(support[::-1][:, cols], axis=0)
    return np.column_stack([cols, rows]).astype(np.float64)


def _straight_runs(pts: np.ndarray, rng) -> list[np.ndarray]:
    """The straight runs of an open polyline.

    A worktop's front edge is straight; an L-shaped one has one run per front
    face (they meet at the corner), so the runs are found one at a time: the
    line with the most points, then the next one."""
    return slab_edge.straight_runs(pts, rng)


def _seam_row(top: _Fit, edge: _Fit, f: float, cx: float, cy: float, w: int) -> np.ndarray:
    """The row where the top's plane and the edge's plane meet, per column."""
    return slab_edge.seam_rows(top.normal, top.distance, edge.normal, edge.distance, f, cx, cy, w)


def _seam_band(top: _Fit, edge: _Fit, cols: np.ndarray, shape, f: float, cx: float, cy: float,
               down: np.ndarray, max_mm: float) -> np.ndarray:
    """The pixels within `max_mm` below the seam: the slab's thickness at the front."""
    return slab_edge.band_mask(top.normal, top.distance, edge.normal, edge.distance, cols, shape,
                                f, cx, cy, down, max_mm)


def _front_extent(support: np.ndarray, rows: np.ndarray, cols: np.ndarray | None = None,
                  allowed: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """The surface's own pixels up to the seam, and the ones below it.

    The depth cuts the surface short at its front edge (the depth is unreliable
    where a surface is seen edge-on) and lets it spill over the edge in places;
    the seam says where the surface really ends. Returns (extension, spill)."""
    h, w = support.shape
    ext = np.zeros((h, w), bool)
    spill = np.zeros((h, w), bool)
    use = np.nonzero(support.any(axis=0))[0] if cols is None else np.intersect1d(
        np.nonzero(support.any(axis=0))[0], np.asarray(cols))
    for x in use:
        col = np.nonzero(support[:, x])[0]
        if not len(col):
            continue
        seam = rows[x]
        if not np.isfinite(seam):
            continue
        last = int(col.max())
        if seam > last:  # the seam is below the surface: the surface ends short of it
            ext[int(last) + 1:int(round(seam)) + 1, x] = True
        elif seam < last:  # the surface spilled over the seam
            spill[int(round(seam)) + 1:last + 1, x] = True
    if allowed is not None:
        ext &= allowed  # the wall, the floor or a basin are never the surface's own
    return ext, spill


def _line_points(rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """The points of the straight line through the (column, row) pairs.

    A median over the columns first (a snapped row can jump onto a texture),
    then the line through them (the total least squares fit)."""
    keep = np.isfinite(rows)
    xs, ys = cols[keep].astype(np.float64), rows[keep]
    if len(xs) < 3:
        return np.empty((0, 2), np.float64)
    if len(xs) > 5:  # a median filter over the columns
        order = np.argsort(xs)
        xs, ys = xs[order], ys[order]
        ys = np.array([np.median(ys[max(0, i - 2):i + 3]) for i in range(len(ys))])
    c = np.array([xs.mean(), ys.mean()])
    pts = np.column_stack([xs - c[0], ys - c[1]])
    _, _, vt = np.linalg.svd(pts, full_matrices=False)
    d = vt[0]
    # at least as many points as a plane is fitted to: a short (or steep) arm has
    # few columns, but its line is exact
    t = np.linspace(xs.min(), xs.max(), max(len(xs), slab_edge.MIN_FIT_PTS))
    return np.column_stack([t, c[1] + (t - c[0]) * (d[1] / d[0] if abs(d[0]) > 1e-6 else 0.0)])


def _edge_planes(top: _Fit, support: np.ndarray, pts: np.ndarray, on_top: np.ndarray,
                 floor: _Fit | None, h_top: float, f: float, shape, down: np.ndarray, rng,
                 band: float):
    """The worktop's front faces: one vertical plane per straight run of its front
    edge.

    A worktop can be L-shaped, and its arms have perpendicular front faces: one
    plane for the whole worktop matches neither, and the tile's edge then lands
    in the wrong place (it takes the top's pixels away and hangs over the face).

    Each arm's face is fitted to its own points (the depth of a face seen edge-on
    is noisy, but it is the only source that says where the face is) - and only
    if the seam that comes out of it is where the surface's own boundary is; a
    face the depth does not know gives a plane anywhere, and then the surface's
    own boundary is used instead.

    Returns (fit, columns) per front face."""
    K = intrinsics(f, shape[1], shape[0])
    inv = np.linalg.inv(K)
    out = []
    for run in _straight_runs(_front_boundary(support), rng):
        cols = np.unique(run[:, 0].astype(int))
        fit = None
        face_pts = _slab_edge_points(pts, on_top, floor, h_top)
        if face_pts is not None and len(face_pts) >= MIN_POINTS:
            # only this arm's points: the picture columns they fall in
            z = np.where(np.abs(face_pts[:, 2]) > 1e-6, face_pts[:, 2], 1e-6)
            px = np.round(f * face_pts[:, 0] / z + K[0, 2]).astype(int)
            keep = np.isin(px, cols)
            if int(keep.sum()) >= MIN_POINTS:
                face_pts = face_pts[keep]
            else:
                face_pts = None
        if face_pts is not None:
            cand = _fit_vertical_plane(face_pts, down, band)
            if cand is not None:
                # the seam (where the top's plane and the face's meet) must be
                # where the surface's own boundary is
                seam = _seam_row(top, cand, f, K[0, 2], K[1, 2], shape[1])
                rc = run[:, 0].astype(int)
                ok = np.isfinite(seam[rc])
                # along the whole run, not at one column: a face tilted the wrong
                # way can cross the boundary in the middle and be far at the ends
                if ok.sum() >= 3 and float(np.median(np.abs(seam[rc[ok]] - run[ok, 1]))) <= EDGE_MAX_OFF_PX:
                    fit = cand
        if fit is None:
            # the surface's own boundary, on the top's plane (exact)
            line = _line_points(run[:, 1].astype(np.float64), run[:, 0].astype(int))
            if len(line) < 3:
                continue
            q = np.column_stack([line[:, 0], line[:, 1], np.ones(len(line))]) @ inv.T
            cos = q @ top.normal
            ok = np.isfinite(cos) & (cos > 1e-6)
            if int(ok.sum()) < 10:
                continue
            pts3 = q[ok] * (top.distance / cos[ok])[:, None]
            if float(np.linalg.norm(pts3[-1] - pts3[0])) < MIN_FACE_MM:
                continue  # a crumb of the boundary, not an arm's face
            fit = _fit_vertical_plane(pts3, down, band)
        if fit is not None:
            out.append((fit, cols))
    return out


@dataclass
class _Counter:
    """One countertop: its top, its front faces, and the pixels each of them owns.

    `support` are the pixels of the region that lie on the plane; `own` are the
    pixels the plane covers beyond them - the surface's own rows up to the seam
    and the slab's band at the front, where the depth is no evidence.
    """
    top: _Fit
    edges: list
    support: list
    own: list
    mean_x: float
    columns: list  # the columns of each front face (the arm it runs along)


def _edge_top_strips(all_labels: np.ndarray, top: _Fit, face: _Fit, cols: np.ndarray,
                     shape, f: float, cx: float, cy: float) -> np.ndarray:
    """The top surface immediately behind a front edge.

    A semantic model often calls the far arm of an L-shaped worktop "object",
    and monocular depth places it on a different apparent height from the first
    arm. The front edge is still found. The wall above it says where that arm's
    top begins, so the strip between the wall and the seam belongs to the same
    horizontal surface.

    The wall boundary is fitted as one straight line for the whole arm. Taking
    its last wall pixel independently per column let one bad label create a tall
    strip and paint a vertical streak with the horizontal tile.
    """
    h, w = shape
    rows = slab_edge.seam_rows(top.normal, top.distance, face.normal, face.distance,
                               f, cx, cy, w)
    out = np.zeros(shape, bool)
    arm = np.asarray(sorted(set(int(c) for c in cols if 0 <= int(c) < w)), int)
    if len(arm) > 2 * COUNTER_TOP_END_MARGIN_PX:
        arm = arm[COUNTER_TOP_END_MARGIN_PX:-COUNTER_TOP_END_MARGIN_PX]
    if not len(arm):
        return out

    wall_rows = np.full(len(arm), np.nan)
    for i, c in enumerate(arm):
        if not np.isfinite(rows[c]):
            continue
        wall = np.nonzero(all_labels[:, c] == WALL)[0]
        if len(wall):
            wall_rows[i] = float(wall[-1])

    valid = np.isfinite(wall_rows) & np.isfinite(rows[arm])
    valid &= (rows[arm] - wall_rows > 8) & (rows[arm] - wall_rows < COUNTER_TOP_MAX_PX)
    # A useful arm has a wall boundary along most of its columns. Otherwise the
    # labels do not say where this top begins, so leave it alone.
    if int(valid.sum()) < max(30, int(0.25 * len(arm))):
        return out

    line = _line_points(wall_rows[valid], arm[valid])
    if len(line) < 2:
        return out
    back_rows = np.interp(arm, line[:, 0], line[:, 1])
    for c, back, seam_row in zip(arm, back_rows, rows[arm]):
        seam = int(np.floor(seam_row))
        start = max(0, int(np.floor(back)) + 1)
        if start >= seam:
            continue
        # Only object/counter pixels are part of the top. A wall pixel belongs
        # to the room boundary, even where the model mislabelled the top.
        segment = all_labels[start:seam, c]
        out[start:seam, c] = (segment == OBJECT) | (segment == COUNTERTOP)
    return out


def _counter_allowed(all_labels: np.ndarray | None, hints) -> np.ndarray | None:
    """The pixels a worktop's own rows and its slab's band may take: not the
    room's shell (wall, floor, ceiling) and not a fixture (a basin, a stove)."""
    if all_labels is None:
        return None
    ok = ~np.isin(all_labels, [WALL, FLOOR, CEILING])
    if hints is not None:
        ok &= ~hints.fixtures
    return ok


def _grow_on_plane(region: np.ndarray, top: _Fit, geo: RoomGeometry, labels: np.ndarray,
                   hints, pix: "_PixelPoints") -> np.ndarray:
    """The counter's region and the worktop-like objects on its plane joined to it.

    The labeller often names only part of a worktop: seen nearly edge-on, the rest
    of its top (an L's other arm, the lip beside the sink) is "cabinet". The
    labelled part's plane says where the top is: the object pixels whose point is
    on that plane and that are joined to the labelled part are the same top. Only
    the objects a worktop is mistaken for, never a fixture (a sink is level with
    the worktop and stays its hole); a cabinet's front is vertical and is not on
    the plane. Without the label model's classes nothing is grown."""
    if hints is None or labels is None:
        return region
    cand = (labels == OBJECT) & hints.worktop_like & ~hints.fixtures
    ys, xs = np.nonzero(cand)
    if not len(ys):
        return region
    gy, gx = pix.iy[ys], pix.ix[xs]
    ok = geo.valid[gy, gx]
    ys, xs = ys[ok], xs[ok]
    p = geo.points[gy[ok], gx[ok]].astype(np.float64)
    near = top.inliers(p)  # on the top's plane, as its own support is
    on = np.zeros(region.shape, bool)
    on[ys[near], xs[near]] = True
    if not on.any():
        return region
    k = 2 * COUNTER_GROW_SEED_PX + 1
    seed = cv2.dilate(region.astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool)
    _, comp = cv2.connectedComponents((on | seed).astype(np.uint8), connectivity=8)
    ids = np.unique(comp[seed])
    return region | (np.isin(comp, ids[ids > 0]) & on)


def _fit_counters(mask: np.ndarray, geo: RoomGeometry, floor: _Fit | None, rng, f: float,
                  image_bgr: np.ndarray | None = None, all_labels: np.ndarray | None = None,
                  hints=None):
    """The countertops of the given mask: a _Counter each.

    A counter's support is the pixels of its region that lie on its own plane
    (the top, and the edge below it) - not a contest between the counters, which
    would hand a neighbouring worktop's pixels to whichever plane happened to be
    nearer.

    The front faces come from the surface's own front edge (its straight runs),
    not from the depth of the face (which is unreliable on a surface seen
    edge-on): the tile then wraps the edge by the slab's thickness and the
    surface ends on the seam.
    """
    counters = []
    allowed = _counter_allowed(all_labels, hints)
    count, comp, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    pix = _PixelPoints(geo, mask.shape)
    down = floor.normal if floor is not None else np.array([0.0, 1.0, 0.0])
    for c in sorted(range(1, count), key=lambda c: -stats[c, cv2.CC_STAT_AREA])[:MAX_COUNTERS]:
        region = comp == c
        # without the erosion: a slab's edge is a few pixels wide and would lose
        # all of its points (the edge is what makes a countertop look like a slab)
        pts = sample_points(geo.points, geo.valid, geo.stride, region, erode=False).astype(np.float64)
        fit = _fit_counter(pts, floor, rng)
        if fit is None:
            continue
        top, edge = fit
        grown = _grow_on_plane(region, top, geo, all_labels, hints, pix)
        if grown.sum() > region.sum():
            region = grown
            pts = sample_points(geo.points, geo.valid, geo.stride, region, erode=False).astype(np.float64)
        sup = pix.assign(region, [top])
        if not sup[0].any():
            continue
        on_top = top.inliers(pts)
        h_top = (float(np.median(floor.distance - (pts[on_top] @ floor.normal)))
                 if floor is not None and on_top.any() else 0.0)
        faces = _edge_planes(top, sup[0], pts, on_top, floor, h_top, f, region.shape, down,
                             rng, top.band)
        edges, supports, own, columns = [], [], [], []
        if faces:
            K = intrinsics(f, region.shape[1], region.shape[0])
            cx, cy = K[0, 2], K[1, 2]
            top_own = np.zeros(region.shape, bool)
            top_strips = np.zeros(region.shape, bool)
            spill = np.zeros(region.shape, bool)
            for face, cols in faces:
                rows = _seam_row(top, face, f, cx, cy, region.shape[1])
                band = _seam_band(top, face, cols, region.shape, f, cx, cy, down, SLAB_BAND_MM)
                if allowed is not None:
                    band &= allowed
                ext, over = _front_extent(sup[0], rows, cols, allowed)
                edges.append(face)
                supports.append(band)
                own.append(band)
                columns.append(np.asarray(cols, int))
                top_own |= ext
                spill |= over
                if (all_labels is not None
                        and float(np.median(sup[0][:, np.asarray(cols, int)].sum(axis=0)))
                        < COUNTER_TOP_DETECTED_MIN_PX):
                    strip = _edge_top_strips(all_labels, top, face, cols, region.shape,
                                            f, cx, cy)
                    missing = strip & ~sup[0]
                    # Keep broad horizontal components only. A narrow vertical
                    # component is an end/side face, not the horizontal top.
                    count, component_labels, stats, _ = cv2.connectedComponentsWithStats(
                        missing.astype(np.uint8), 8)
                    horizontal = np.zeros(region.shape, bool)
                    for component in range(1, count):
                        x, y, width, height, _ = stats[component]
                        if (width >= COUNTER_TOP_MIN_NEW_COLS
                                and height <= COUNTER_TOP_MAX_HEIGHT_RATIO * width):
                            horizontal |= component_labels == component
                    new_cols = int(horizontal.any(axis=0).sum())
                    new_height = (float(np.median(horizontal.sum(axis=0)[horizontal.any(axis=0)]))
                                 if new_cols else 0.0)
                    if (new_cols >= COUNTER_TOP_MIN_NEW_COLS
                            and new_height >= COUNTER_TOP_MIN_NEW_HEIGHT_PX):
                        top_strips |= horizontal
            top_own |= top_strips
            supports.insert(0, (sup[0] & ~spill) | top_strips)
            own.insert(0, top_own)
        else:
            # No front edge found: the top alone. (A face fitted to the depth alone
            # has no arm - no columns - so it would compete for the whole worktop;
            # and this branch indexed a support the top's assignment never made,
            # failing the room's scan whenever it was reached.)
            edges, supports, columns = [], [sup[0]], []
            own = [np.zeros(region.shape, bool)]
        xs = np.nonzero(supports[0])[1]
        counters.append(_Counter(top, edges, supports, own,
                                 float(xs.mean()) if len(xs) else 0.0, columns))
    return counters


def _connected(a: np.ndarray, b: np.ndarray, through: np.ndarray | None) -> bool:
    """Whether two pieces are joined by pixels of `through` (or touch)."""
    if through is None:
        return True
    _, comp = cv2.connectedComponents((through | a | b).astype(np.uint8), connectivity=8)
    shared = np.intersect1d(np.unique(comp[a]), np.unique(comp[b]))
    return bool((shared > 0).any())


def _gap_mm(a: np.ndarray, b: np.ndarray, geo: RoomGeometry | None) -> float:
    """The smallest 3D distance between two pieces' points (0 without points)."""
    if geo is None:
        return 0.0
    pa = sample_points(geo.points, geo.valid, geo.stride, a, erode=False).astype(np.float64)
    pb = sample_points(geo.points, geo.valid, geo.stride, b, erode=False).astype(np.float64)
    if not len(pa) or not len(pb):
        return 0.0
    pa = pa[:: max(len(pa) // 600, 1)]
    pb = pb[:: max(len(pb) // 600, 1)]
    return float(np.sqrt(((pa[:, None, :] - pb[None, :, :]) ** 2).sum(-1)).min())


def _merge_counters(counters, labels: np.ndarray | None = None, geo: RoomGeometry | None = None):
    """Counters on the same plane are one surface.

    A worktop the labeller split (a sink in the middle of it cuts the region in two)
    is one plane: as two surfaces it gets two tile grids, and the pattern jumps
    where they meet. The bigger plane wins; the supports are joined.

    Only pieces that belong together: joined through the worktop and the objects
    on or in it (not across the wall or the floor - a basin and a toilet top at
    the same height merged into one "countertop") and within MERGE_MAX_GAP_MM."""
    through = None if labels is None else np.isin(labels, [COUNTERTOP, OBJECT])
    merged: list[_Counter] = []
    for c in sorted(counters, key=lambda c: -int(c.support[0].sum())):
        for m in merged:
            if (_same_plane(c.top, m.top) and _connected(c.support[0], m.support[0], through)
                    and _gap_mm(c.support[0], m.support[0], geo) <= MERGE_MAX_GAP_MM):
                m.support[0] |= c.support[0]
                m.own[0] |= c.own[0]
                for j, (edge, sup, own) in enumerate(zip(c.edges, c.support[1:], c.own[1:])):
                    for k, e in enumerate(m.edges):
                        if _same_plane(edge, e):
                            m.support[1 + k] |= sup
                            m.own[1 + k] |= own
                            m.columns[k] = np.union1d(m.columns[k], c.columns[j])
                            break
                    else:
                        m.edges.append(edge)
                        m.support.append(sup)
                        m.own.append(own)
                        m.columns.append(c.columns[j])
                break
        else:
            merged.append(_Counter(c.top, list(c.edges), [s.copy() for s in c.support],
                                   [o.copy() for o in c.own], c.mean_x,
                                   [x.copy() for x in c.columns]))
    for m in merged:
        xs = np.nonzero(m.support[0])[1]
        m.mean_x = float(xs.mean()) if len(xs) else m.mean_x
    return merged


def _shape_arms(c: _Counter, f: float, shape, floor: _Fit | None) -> None:
    """A worktop's arms, each running exactly along its own face.

    The straight runs of the front edge are RANSAC inliers: their columns can
    have strays (pieces of the boundary on the same line elsewhere), can stop
    short of where the arm really ends (the lens bends the edge near the
    picture's border), and two arms' runs overlap at their corner. So each arm's
    columns are cleaned, grown along its own seam while the surface's boundary
    follows it, and clipped where its face meets the next arm's (the corner is
    where the top's plane and both faces' planes meet). The face's band is
    computed again for the columns it ends up with.
    """
    if not c.edges:
        return
    h, w = shape
    K = intrinsics(f, w, h)
    cx, cy = K[0, 2], K[1, 2]
    down = floor.normal if floor is not None else np.array([0.0, 1.0, 0.0])
    top_sup = c.support[0] | c.own[0]
    present = top_sup.any(axis=0)
    boundary = np.full(w, np.nan)
    boundary[present] = h - 1 - np.argmax(top_sup[::-1][:, present], axis=0)
    cols = [slab_edge.clean_columns(x) for x in c.columns]
    seams = [_seam_row(c.top, e, f, cx, cy, w) for e in c.edges]
    for k in range(len(cols)):
        taken = np.zeros(w, bool)
        for j, other in enumerate(cols):
            if j != k and len(other):
                taken[other] = True
        cols[k] = slab_edge.grow_columns(cols[k], seams[k], boundary, taken, ARM_GROW_PX)
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            X = slab_edge.corner_point(c.top.normal, c.top.distance,
                                       (c.edges[i].normal, c.edges[i].distance),
                                       (c.edges[j].normal, c.edges[j].distance))
            if X is None:
                continue
            x = f * X[0] / X[2] + cx
            a, b = slab_edge.clip_at_corner(cols[i], x), slab_edge.clip_at_corner(cols[j], x)
            if a is not None and b is not None:  # the faces meet there
                cols[i], cols[j] = a, b
    for k, e in enumerate(c.edges):
        if np.array_equal(cols[k], np.unique(np.asarray(c.columns[k], int))):
            continue
        c.columns[k] = cols[k]
        band = _seam_band(c.top, e, cols[k], shape, f, cx, cy, down, SLAB_BAND_MM) if len(cols[k])             else np.zeros(shape, bool)
        c.support[1 + k] = band
        c.own[1 + k] = band


CROSSING_RING_PX = 5  # the wall pixels around a piece of a wall's support that are looked at
CROSSING_INSIDE = 0.5  # this share of them is another wall's support (it is on both sides of the piece)...
CROSSING_ON_PLANE = 0.7  # ...and this share of the piece lies in that wall's band too: it is that wall


def _whole_walls(supports: list[np.ndarray], walls: list[_Fit], pix: _PixelPoints,
                 mask: np.ndarray) -> list[np.ndarray]:
    """`supports` with every wall held to itself where its plane crosses another wall
    (MARBLE_WALL_CROSSINGS).

    `assign` gives a pixel to the plane nearest its point. A plane is infinite and a wall is
    not: along the line where wall A's plane passes through wall B, B's own points lie within a
    few mm of both, and the nearer one is A's as often as B's (the depth bends a wall by more
    than that). So A's support got a strip of B, far from A; `coverage` then lets A's plane own
    what is near its support, and the furniture rule turned the strip's foot into an object. A
    piece of a wall's support apart from its largest one (its body is never given away), with
    another wall's support on both its sides (of the pixels of `mask`, the wall-labelled ones,
    around it: a piece ends at the floor) and lying in that wall's band too, is that wall's.
    How the piece itself faces says nothing: the points are picked for being near A's plane, so
    their own plane is A's (the owner's strip: cosine 1.00 with A, 0.01 with B)."""
    if not config.wall_crossings_enabled() or len(supports) < 2:
        return supports
    out = [s.copy() for s in supports]
    h, w = supports[0].shape
    side = 2 * CROSSING_RING_PX + 1
    for i, s in enumerate(supports):
        count, comp, stats, _ = cv2.connectedComponentsWithStats(s.astype(np.uint8), connectivity=8)
        if count <= 2:
            continue
        body = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        for c in range(1, count):
            if c == body:
                continue
            x, y, bw, bh = (int(v) for v in stats[c, :4])
            box = (slice(max(0, y - side), min(h, y + bh + side)), slice(max(0, x - side), min(w, x + bw + side)))
            piece = comp[box] == c
            ring = cv2.dilate(piece.astype(np.uint8), np.ones((side, side), np.uint8)).astype(bool) & ~piece
            ring &= mask[box]
            if not ring.any():
                continue
            for j, other in enumerate(supports):
                if j == i or other[box][ring].mean() < CROSSING_INSIDE:
                    continue
                whole = np.zeros((h, w), bool)
                whole[box] = piece
                on = pix.assign(whole, [walls[j]])[0]
                if on.sum() >= CROSSING_ON_PLANE * piece.sum():
                    out[i] &= ~on
                    out[j] |= on
                break
    return out


def fit_room_planes(labels: np.ndarray, geo: RoomGeometry,
                    promoted_out: np.ndarray | None = None,
                    image_bgr: np.ndarray | None = None, hints=None) -> list[ScanPlane]:
    """Planes of the floor, ceiling, walls and countertops in a labelled room photo.

    `labels`: (h, w) uint8 codes of `labels.py`; `geo`: MoGe points of the same photo.
    `promoted_out`: if given, receives the mask of the countertop pixels the
    labeller called something else (the object refinement must not swallow them).
    `image_bgr`: the photo, used to find the worktops the labeller missed.
    `hints`: the label model's classes (`labels.ClassHints`): which objects a
    worktop can be mistaken for, and which are fixtures (never a worktop).
    """
    rng = np.random.default_rng(0)
    pix = _PixelPoints(geo, labels.shape)
    planes: list[ScanPlane] = []

    def add(id_, kind, fit: _Fit, support, own=None, columns=None):
        if support.any():
            planes.append(ScanPlane(id_, kind, fit.normal, float(fit.distance), support,
                                    float(fit.band), own, columns))

    floor = _fit_floor(_class_points(labels, FLOOR, geo), rng)
    # The floor (one clean surface) measures the depth noise; the other planes use its band.
    floor_n = floor.normal if floor is not None else None
    band = floor.band if floor is not None else None
    if floor is not None:
        add("floor", "floor", floor, pix.assign(labels == FLOOR, [floor])[0])

    ceiling = _fit_ceiling(_class_points(labels, CEILING, geo), floor_n, band, rng)
    if ceiling is not None:
        add("ceiling", "ceiling", ceiling, pix.assign(labels == CEILING, [ceiling])[0])

    walls = _fit_walls(_class_points(labels, WALL, geo), floor_n, band, rng)
    supports = _whole_walls(pix.assign(labels == WALL, walls), walls, pix, labels == WALL)
    order = sorted((s.nonzero()[1].mean(), i) for i, s in enumerate(supports) if s.any())
    for k, (_, i) in enumerate(order, 1):
        add(f"wall-{k}", "wall", walls[i], supports[i])

    # The counters the labeller saw, then the other worktops of the same kitchen
    # (it calls those "cabinet"), which are counters of their own.
    counters = _fit_counters(labels == COUNTERTOP, geo, floor, rng, geo.focal_px, image_bgr,
                             labels, hints)
    if counters and floor is not None and PROMOTE_COUNTER_TOPS:
        heights = [floor.distance - c.top.distance for c in counters]
        promoted = _promote_counter_tops(labels, geo, floor, heights, image_bgr, rng)
        if promoted.any():
            extra = _fit_counters(promoted, geo, floor, rng, geo.focal_px, image_bgr, labels, hints)
            if extra:  # only relabel what really became a counter
                labels = labels.copy()
                labels[promoted] = COUNTERTOP
                counters += extra
                if promoted_out is not None:
                    promoted_out[...] = promoted
    # The worktops the labeller did not name at all (it calls a concrete worktop
    # on open shelving a "shelf"): they are looked for in the room.
    if floor is not None and WORKTOP_FIND:
        found = _worktop_planes(labels, geo, floor, rng, hints)
        if found:
            worktop = np.zeros(labels.shape, bool)
            for _, support, _ in found:
                worktop |= support
            extra = _fit_counters(worktop, geo, floor, rng, geo.focal_px, image_bgr, labels, hints)
            if extra:
                # (only what became a counter is relabelled, below: a found piece
                # no counter kept - a shower mixer - stays an object)
                counters += extra
    counters = _merge_counters(counters, labels, geo)
    for c in counters:
        _shape_arms(c, geo.focal_px, labels.shape, floor)
    for k, c in enumerate(sorted(counters, key=lambda c: c.mean_x), 1):
        add(f"counter-{k}", "countertop", c.top, c.support[0], own=c.own[0])
        for j, edge in enumerate(c.edges):
            # the first front face keeps the old id, the others get a number
            eid = f"counter-{k}-edge" + ("" if j == 0 else str(j + 1))
            add(eid, "counter_edge", edge, c.support[1 + j], own=c.own[1 + j],
                columns=c.columns[j])
    if promoted_out is not None:
        # The surfaces the labeller called something else: they are labelled as
        # surfaces, so the object cut keeps them.
        for c in counters:
            promoted_out[...] |= c.support[0]
            for own in c.own:
                promoted_out[...] |= own
    return planes


def absorb_floor_specks(image_bgr: np.ndarray, labels: np.ndarray, planes: list[ScanPlane],
                        geo: RoomGeometry) -> tuple[np.ndarray, list[ScanPlane]]:
    """Relabel OBJECT specks that are really floor (see SPECK_*) as FLOOR and add them to
    the floor's support. Returns the labels (a copy if changed) and the planes. Without a
    floor plane, or without a valid point on the speck, the object stays.

    With fewer than SPECK_MIN_POINTS distinct valid grid points (a speck of a few pixels)
    one or two points near the floor say nothing about whether it stands up, so the
    plane test is replaced by a colour limit half as wide: only a speck that is all but
    invisible in the photo is tiled over (the false blobs measured were within 4.1),
    a small thing that shows (a cable, a toy) stays cut out."""
    floor = next((p for p in planes if p.id == "floor"), None)
    if floor is None:
        return labels, planes
    obj = (labels == OBJECT).astype(np.uint8)
    count, comp, stats, _ = cv2.connectedComponentsWithStats(obj, connectivity=8)
    max_area = SPECK_MAX_FRAC * labels.size
    small = [c for c in range(1, count) if stats[c, cv2.CC_STAT_AREA] <= max_area]
    if not small:
        return labels, planes
    pix = _PixelPoints(geo, labels.shape)
    lab_img = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    h, w = labels.shape
    k3 = np.ones((3, 3), np.uint8)
    kr = np.ones((2 * SPECK_RING_PX + 1,) * 2, np.uint8)
    out, support = labels, floor.support
    for c in small:
        x, y, bw, bh = stats[c, :4]
        pad = SPECK_RING_PX + 1  # work in the speck's padded box
        x0, y0, x1, y1 = max(x - pad, 0), max(y - pad, 0), min(x + bw + pad, w), min(y + bh + pad, h)
        m = (comp[y0:y1, x0:x1] == c).astype(np.uint8)
        lab = labels[y0:y1, x0:x1]
        edge = cv2.dilate(m, k3).astype(bool) & ~m.astype(bool)  # the image border counts as unknown
        if not (lab[edge] == FLOOR).all():
            continue  # touches a wall, the object it belongs to, ...
        ys, xs = np.nonzero(m)
        ys, xs = ys + y0, xs + x0
        gy, gx = pix.iy[ys], pix.ix[xs]
        ok = geo.valid[gy, gx]
        grid = np.unique(gy[ok] * geo.valid.shape[1] + gx[ok])  # distinct valid grid points
        if not len(grid):
            continue
        max_dcolor = SPECK_MAX_DCOLOR
        pts = geo.points.reshape(-1, 3)[grid].astype(np.float64)
        on = np.abs(pts @ floor.normal - floor.distance) < SUPPORT_TOL_FRAC * floor.distance
        if len(grid) < SPECK_MIN_POINTS:
            max_dcolor = SPECK_MAX_DCOLOR_FEW_POINTS
        elif on.mean() < SPECK_ON_PLANE:
            continue
        ring = cv2.dilate(m, kr).astype(bool) & (lab == FLOOR)
        col = lab_img[y0:y1, x0:x1]
        if np.linalg.norm(col[m.astype(bool)].mean(0) - np.median(col[ring], 0)) > max_dcolor:
            continue
        if out is labels:
            out, support = labels.copy(), support.copy()
        out[ys, xs] = FLOOR
        on_px = np.zeros(geo.valid.size, bool)
        on_px[grid[on]] = True  # pixels whose grid point is on the floor plane
        sel = ok.copy()
        sel[ok] = on_px[gy[ok] * geo.valid.shape[1] + gx[ok]]
        support[ys[sel], xs[sel]] = True
    if out is labels:
        return labels, planes
    return out, [replace(p, support=support) if p is floor else p for p in planes]


def _sight_slope(grid: np.ndarray, geo: RoomGeometry, floor: ScanPlane) -> float:
    """How steep a piece is along the lines of sight, in degrees from level: in each column
    of the point grid its top and its bottom point, their height difference over their
    horizontal distance, summed over the columns (`grid`: the piece's flat grid indices).
    A level area runs away from the camera without rising; an upright strip rises without
    running (and a plane fitted to a strip along two walls' feet is level: it is fitted to
    an L of points). 90 when no column has two points."""
    i, j = np.divmod(grid, geo.valid.shape[1])
    order = np.lexsort((i, j))
    i, j = i[order], j[order]
    first = np.r_[True, j[1:] != j[:-1]]
    last = np.r_[j[1:] != j[:-1], True]
    two = i[first] != i[last]
    if not two.any():
        return 90.0
    v = (geo.points[i[first][two], j[first][two]].astype(np.float64)
         - geo.points[i[last][two], j[last][two]].astype(np.float64))
    rise = v @ floor.normal
    run = np.linalg.norm(v - rise[:, None] * floor.normal, axis=1)
    return float(np.degrees(np.arctan2(np.abs(rise).sum(), run.sum())))


def reclaim_floor_walls(labels: np.ndarray, planes: list[ScanPlane],
                        geo: RoomGeometry | None) -> tuple[np.ndarray, list[ScanPlane]]:
    """Relabel FLOOR, and add to the floor's support, the wall-labelled pieces that are the
    floor (MARBLE_FLOOR_RECLAIM, `config.floor_reclaim_enabled`; off: the input itself).

    A piece is a connected part of the wall-labelled pixels that no wall plane supports and
    whose point is on the floor's plane within the floor's own support band (max(
    SUPPORT_TOL_FRAC, band) of its distance: what `_PixelPoints.assign` gave the floor, and
    what the depth gate keeps whole). It is floor when it touches the floor's support, has
    RECLAIM_MIN_POINTS valid grid points, and is a level area, not an upright strip: the
    plane fitted to its points and its slope along the lines of sight (`_sight_slope`) are
    within LEVEL_DEG of level, and at most RECLAIM_MAX_RISE of the pixels right above it are
    wall-labelled (a wall's foot is within the floor's band too, and a depth model that
    rounds the corner lays it flat; the wall rising from it says what it is). An OBJECT
    pixel is never touched, nor a wall's support. Without the switch, depth or a floor
    plane nothing changes. Returns the labels (a copy if changed) and the planes."""
    if not config.floor_reclaim_enabled() or geo is None:
        return labels, planes
    floor = next((p for p in planes if p.id == "floor"), None)
    if floor is None:
        return labels, planes
    free = labels == WALL
    for p in planes:
        if p.kind == "wall":
            free &= ~p.support
    if not free.any():
        return labels, planes
    pix = _PixelPoints(geo, labels.shape)
    rel = np.full(geo.valid.shape, np.inf)
    rel[geo.valid] = np.abs(geo.points[geo.valid].astype(np.float64) @ floor.normal
                            - floor.distance) / floor.distance
    on = (rel < max(SUPPORT_TOL_FRAC, floor.band))[pix.iy[:, None], pix.ix[None, :]]
    count, comp, stats, _ = cv2.connectedComponentsWithStats((free & on).astype(np.uint8), connectivity=8)
    h, w = labels.shape
    k3 = np.ones((3, 3), np.uint8)
    out, support = labels, floor.support
    for c in range(1, count):
        x, y, bw, bh = stats[c, :4]
        x0, y0, x1, y1 = max(x - 1, 0), max(y - 1, 0), min(x + bw + 1, w), min(y + bh + 1, h)
        m = comp[y0:y1, x0:x1] == c
        if not (cv2.dilate(m.astype(np.uint8), k3).astype(bool) & floor.support[y0:y1, x0:x1]).any():
            continue  # not beside the floor
        ys, xs = np.nonzero(m)
        ys, xs = ys + y0, xs + x0
        grid = np.unique(pix.iy[ys] * geo.valid.shape[1] + pix.ix[xs])
        if len(grid) < RECLAIM_MIN_POINTS:
            continue  # too few points to judge: as today
        pts = geo.points.reshape(-1, 3)[grid].astype(np.float64)
        normal = np.linalg.svd(pts - pts.mean(0), full_matrices=False)[2][2]
        if _angle(normal, floor.normal) >= LEVEL_DEG or _sight_slope(grid, geo, floor) >= LEVEL_DEG:
            continue  # not a level area: an upright strip, a ramp, a step's edge
        above = np.zeros_like(m)
        above[:-1] = m[1:]
        above &= ~m  # the pixels right above the piece
        if not above.any() or (labels[y0:y1, x0:x1][above] == WALL).mean() > RECLAIM_MAX_RISE:
            continue  # a wall rises from it: its foot
        if out is labels:
            out, support = labels.copy(), support.copy()
        out[ys, xs] = FLOOR
        support[ys, xs] = True
    if out is labels:
        return labels, planes
    return out, [replace(p, support=support) if p is floor else p for p in planes]


def _counter_height(planes: list[ScanPlane], floor: ScanPlane) -> float:
    """Height above the floor of the lowest fitted countertop, else LOW_WALL_MM."""
    tops = [floor.distance - np.sign(p.normal @ floor.normal) * p.distance
            for p in planes if p.kind == "countertop"]
    return min(tops, default=LOW_WALL_MM)


# A pilaster: what the label model calls a column, but is a flat piece of a wall.
PILASTER_MIN_POINTS = 60  # fewer depth points say nothing of a piece's plane
PILASTER_REACH_MM = 300.0  # its face stands at most this far off the wall's plane (either way: the depth bends)
PILASTER_FLAT_MM = 40.0  # its points lie within this (or TOL_FRAC of the distance) of one plane parallel to the wall...
PILASTER_FLAT = 0.8  # ...this share of them (a round column's do not)
PILASTER_RING_PX = 5  # the pixels around it that are looked at
PILASTER_TOUCH = 0.25  # this share of them is the wall's own
# The object pixels this close to the column's own go with it: the codes and the classes are two
# argmaxes of the same scores and part by a pixel or two at an outline, which left a hairline
# of "object" around a joined pilaster (the object refinement then widened it to a gap).
PILASTER_RIM_PX = 3
# A wall-labelled piece is a pilaster only if it stands this tall (the 2nd to 98th percentile of
# its heights above the floor's plane): a skirting, a beam, a shelf or a low cupboard front the
# label model calls wall is flat, parallel to the wall and proud of it too, and the depth gate
# is what kept the tile off it. On the tuning rooms the pieces that were not wall to the person
# who corrected the room stood under 0.5 m, and every piece over 1.04 m was wall. Pieces one
# above the other on one plane are one pilaster and their heights add up (a shelf across a
# corner column cut it in two, and the part above it ran into the beam under the ceiling, proud
# of the wall like the column: one frame, tiled with the wall): "above" is sharing
# PILASTER_STACK of the narrower one's columns.
PILASTER_MIN_HEIGHT_MM = 1000.0
PILASTER_STACK = 0.5


def _proud_wall_pieces(labels: np.ndarray, walls: list[ScanPlane], floor: ScanPlane | None,
                       geo: RoomGeometry) -> dict[str, np.ndarray]:
    """By wall id: the WALL-labelled pixels no wall supports that are a pilaster's face on that
    wall: nearest to its plane of all the walls', in front of it by no more than
    PILASTER_REACH_MM, flat (PILASTER_FLAT within PILASTER_FLAT_MM of the piece's own
    offset), beside the wall's support (PILASTER_TOUCH), behind no other wall's plane, and
    PILASTER_MIN_HEIGHT_MM tall together with the pieces stacked above and below it. Nothing
    without the floor: a height cannot be told."""
    if floor is None:
        return {}
    pp = _PixelPoints(geo, labels.shape)
    grid = np.ix_(pp.iy, pp.ix)
    orphan = (labels == WALL) & geo.valid[grid] & ~np.logical_or.reduce([p.support for p in walls])
    out: dict[str, np.ndarray] = {}
    if not orphan.any():
        return out
    pts = geo.points.astype(np.float64)
    with np.errstate(invalid="ignore"):
        front = np.stack([(p.distance - pts @ p.normal)[grid] for p in walls]).astype(np.float32)  # > 0: the camera's side
        up = (floor.distance - pts @ floor.normal)[grid]  # mm above the floor's plane
    front[:, ~orphan] = 0.0
    nearest = np.abs(front).argmin(0)
    side = 2 * PILASTER_RING_PX + 1
    for i, p in enumerate(walls):
        cand = orphan & (nearest == i) & (front[i] > 0) & (front[i] <= PILASTER_REACH_MM)
        count, comp, stats, _ = cv2.connectedComponentsWithStats(cand.astype(np.uint8), connectivity=8)
        flat = max(PILASTER_FLAT_MM, TOL_FRAC * p.distance)
        faces: list[tuple[np.ndarray, float, float, int, int]] = []  # pixels, offset, height, first and last column
        for c in range(1, count):
            if stats[c, cv2.CC_STAT_AREA] < PILASTER_MIN_POINTS * geo.stride ** 2:
                continue
            piece = comp == c
            off = front[i][piece]
            mid = float(np.median(off))
            if (np.abs(off - mid) <= flat).mean() < PILASTER_FLAT:
                continue
            ring = cv2.dilate(piece.astype(np.uint8), np.ones((side, side), np.uint8)).astype(bool) & ~piece
            if p.support[ring].mean() < PILASTER_TOUCH:
                continue
            if all(np.median(front[j][piece]) >= -max(SUPPORT_TOL_FRAC, q.band) * q.distance
                   for j, q in enumerate(walls) if j != i):
                low, high = np.percentile(up[piece], (2, 98))
                x0 = int(stats[c, cv2.CC_STAT_LEFT])
                faces.append((piece, mid, float(high - low), x0, x0 + int(stats[c, cv2.CC_STAT_WIDTH]) - 1))
        stack = list(range(len(faces)))  # each face's stack, by its first face

        def first(k: int) -> int:
            while stack[k] != k:
                k = stack[k]
            return k

        for a in range(len(faces)):
            for b in range(a):
                (_, mid_a, _, a0, a1), (_, mid_b, _, b0, b1) = faces[a], faces[b]
                shared = min(a1, b1) - max(a0, b0) + 1
                if abs(mid_a - mid_b) <= flat and shared >= PILASTER_STACK * (min(a1 - a0, b1 - b0) + 1):
                    stack[first(a)] = first(b)
        for k, (piece, *_) in enumerate(faces):
            if sum(f[2] for n, f in enumerate(faces) if first(n) == first(k)) >= PILASTER_MIN_HEIGHT_MM:
                out[p.id] = out.get(p.id, np.zeros(labels.shape, bool)) | piece
    return out


def join_pilasters(labels: np.ndarray, planes: list[ScanPlane], geo: RoomGeometry,
                   hints=None) -> tuple[np.ndarray, list[ScanPlane]]:
    """A pilaster joins its wall (`MARBLE_PILASTERS`, on by default).

    The label model calls a pillar "column", an object, also when it is a flat piece of a wall:
    on a bare room the back wall was tiled and the pillar at its end kept the photo's plaster. A
    piece of OBJECT pixels of that class (`hints.columns`) is a wall's when its points lie on
    one plane parallel to that wall (PILASTER_FLAT of them within PILASTER_FLAT_MM), no more
    than PILASTER_REACH_MM off the wall's plane, the wall's support is beside it
    (PILASTER_TOUCH of the pixels around it), and it stands in the room: behind no other
    wall's plane (a pier seen through a doorway, on the plane of this room's back wall but in
    the corridor beyond its side wall, is not this room's). It is then labelled WALL, joins the wall's
    support, and is the wall's `proud` (the depth gate leaves it alone), with the object
    pixels within PILASTER_RIM_PX of it (its outline in the codes). A free-standing column
    (off every wall's plane) and a round one (not flat) stay objects.

    The same holds for a pillar the label model calls wall (`_proud_wall_pieces`): its face
    stands off the wall's plane by more than the wall's support band, so no wall had it and
    the depth gate left it in the photo's plaster (a corner column, its side 125 mm proud of a
    wall whose band was 85). Such a piece joins the wall it stands proud of under the same
    tests; one behind the plane (a recess, a view through an opening) is left."""
    walls = [p for p in planes if p.kind == "wall"]
    if not config.pilasters_enabled() or not walls:
        return labels, planes
    joined = _proud_wall_pieces(labels, walls, next((p for p in planes if p.kind == "floor"), None), geo)
    columns = getattr(hints, "columns", None)
    if columns is None:
        columns = np.zeros(labels.shape, bool)
    cores = columns & (labels == OBJECT)
    rim = np.ones((2 * PILASTER_RIM_PX + 1,) * 2, np.uint8)
    with_rim = (labels == OBJECT) & cv2.dilate(cores.astype(np.uint8), rim).astype(bool)
    count, comp = cv2.connectedComponents(with_rim.astype(np.uint8), connectivity=8)
    side = 2 * PILASTER_RING_PX + 1
    for c in range(1, count):
        piece = comp == c
        pts = sample_points(geo.points, geo.valid, geo.stride, piece & cores).astype(np.float64)
        if len(pts) < PILASTER_MIN_POINTS:
            continue
        ring = cv2.dilate(piece.astype(np.uint8), np.ones((side, side), np.uint8)).astype(bool) & ~piece
        best: tuple[float, ScanPlane] | None = None
        for p in walls:
            off = pts @ p.normal - p.distance
            mid = float(np.median(off))
            flat = max(PILASTER_FLAT_MM, TOL_FRAC * p.distance)
            if abs(mid) > PILASTER_REACH_MM or (np.abs(off - mid) <= flat).mean() < PILASTER_FLAT:
                continue
            if p.support[ring].mean() < PILASTER_TOUCH or (best is not None and abs(mid) >= best[0]):
                continue
            # In the room: on the camera's side of every other wall (within that wall's band).
            if all(np.median(pts @ q.normal) - q.distance <= max(SUPPORT_TOL_FRAC, q.band) * q.distance
                   for q in walls if q is not p):
                best = (abs(mid), p)
        if best is not None:
            joined[best[1].id] = joined.get(best[1].id, np.zeros(labels.shape, bool)) | piece
    if not joined:
        return labels, planes
    out = labels.copy()
    out[np.logical_or.reduce(list(joined.values()))] = WALL
    return out, [replace(p, support=p.support | joined[p.id],
                         proud=joined[p.id] if p.proud is None else p.proud | joined[p.id])
                 if p.id in joined else p for p in planes]


def drop_furniture_walls(labels: np.ndarray, planes: list[ScanPlane],
                         geo: RoomGeometry) -> tuple[np.ndarray, list[ScanPlane]]:
    """Remove wall planes and wall pieces that are furniture, not the room's walls.

    A wall plane with at least FRONT_OF_WALL_FRAC of another wall's support points
    behind it (beyond its band, away from the camera) is in front of that wall; it is
    a cabinet the labeller took for wall if that wall rises above it (median height
    RISES_ABOVE_MM higher, with MARBLE_WALL_TOPS its top too, `WALL_TOP_PCT`; without a
    floor: if that wall is larger in the photo). A
    wall of the next room seen through a door lies behind a real wall too, but no
    higher than it; a chimney breast reaches as high as the wall behind and stays.
    Its pixels go to the remaining wall whose band they are in, the rest become OBJECT.
    With a floor, a wall's support pieces lying below the lowest countertop
    (`_counter_height`; LOW_WALL_PCT of their heights) are removed and become OBJECT,
    except the wall's largest piece. Of the walls that are left the MAX_WALLS largest are
    kept (MARBLE_LATE_WALL_CAP, on by default; off: `_fit_walls` cut them before this rule
    saw them): a wall that is not kept stays wall in the labels, bare, and its pixels in a
    kept wall's band go to that wall. Remaining walls are renumbered left to right.
    Returns the labels (a copy if changed) and the planes."""
    walls = [p for p in planes if p.kind == "wall"]
    if not walls:
        return labels, planes
    floor = next((p for p in planes if p.id == "floor"), None)
    pts = {p.id: sample_points(geo.points, geo.valid, geo.stride, p.support).astype(np.float64) for p in walls}
    size = {p.id: int(p.support.sum()) for p in walls}
    height = {k: float(np.median(floor.distance - X @ floor.normal)) if floor is not None and len(X) else 0.0
              for k, X in pts.items()}
    # With MARBLE_WALL_TOPS the wall behind must rise above the nearer one's top as well.
    tops = config.wall_tops_enabled() and floor is not None
    top = {k: float(np.percentile(floor.distance - X @ floor.normal, WALL_TOP_PCT)) if tops and len(X) else 0.0
           for k, X in pts.items()}

    def rises(q: ScanPlane, p: ScanPlane) -> bool:
        if floor is None:
            return size[q.id] > size[p.id]
        if tops and top[q.id] <= top[p.id] + RISES_ABOVE_MM:
            return False
        return height[q.id] > height[p.id] + RISES_ABOVE_MM

    def in_front(p: ScanPlane) -> bool:
        tol = max(SUPPORT_TOL_FRAC, p.band) * p.distance
        for q in walls:
            if q is p or not len(pts[q.id]) or not rises(q, p):
                continue
            if ((pts[q.id] @ p.normal - p.distance) > tol).mean() >= FRONT_OF_WALL_FRAC:
                return True
        return False

    dropped = [p for p in walls if in_front(p)]
    kept = [p for p in walls if p not in dropped]
    cut: list[ScanPlane] = []
    if config.late_wall_cap_enabled() and len(kept) > MAX_WALLS:
        cut = sorted(kept, key=lambda p: -size[p.id])[MAX_WALLS:]
        kept = [p for p in kept if p.id not in {c.id for c in cut}]
    out = labels
    supports = {p.id: p.support for p in kept}
    fits = [_Fit(p.normal, p.distance, p.band) for p in kept]
    for gone, furniture in ((dropped, True), (cut, False)):
        if not gone:
            continue
        freed = np.logical_or.reduce([p.support for p in gone])
        for p, extra in zip(kept, _PixelPoints(geo, labels.shape).assign(freed, fits)):
            supports[p.id] = supports[p.id] | extra
            freed &= ~extra
        if furniture:
            out = labels.copy()
            out[freed] = OBJECT

    if floor is not None:
        limit = _counter_height(planes, floor)
        for p in kept:
            count, comp = cv2.connectedComponents(supports[p.id].astype(np.uint8), connectivity=8)
            if count <= 2:
                continue
            areas = np.bincount(comp.ravel(), minlength=count)
            largest = int(np.argmax(areas[1:])) + 1
            for c in range(1, count):
                if c == largest:
                    continue
                piece = comp == c
                X = sample_points(geo.points, geo.valid, geo.stride, piece).astype(np.float64)
                if not len(X) or np.percentile(floor.distance - X @ floor.normal, LOW_WALL_PCT) >= limit:
                    continue
                if out is labels:
                    out = labels.copy()
                if supports[p.id] is p.support:
                    supports[p.id] = p.support.copy()
                supports[p.id][piece] = False
                out[piece] = OBJECT

    if out is labels and not cut:
        return labels, planes
    order = sorted((supports[p.id].nonzero()[1].mean(), i) for i, p in enumerate(kept) if supports[p.id].any())
    new_walls = {kept[i].id: replace(kept[i], id=f"wall-{k}", support=supports[kept[i].id])
                 for k, (_, i) in enumerate(order, 1)}
    result = []
    for p in planes:
        if p.kind != "wall":
            result.append(p)
        elif p.id in new_walls:
            result.append(new_walls[p.id])
    return out, result
