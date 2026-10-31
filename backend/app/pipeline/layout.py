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

from dataclasses import dataclass, replace

import cv2
import numpy as np

from .depth import RoomGeometry
from .geometry import CAMERA_HEIGHT_RANGE_MM, MIN_PLANE_INLIERS, sample_points
from .labels import CEILING, COUNTERTOP, FLOOR, OBJECT, WALL

# Inlier bands are relative to the plane's distance: a monocular depth error of e % moves
# a point off its plane by e % of the plane's distance, whatever the viewing angle.
TOL_FRAC = 0.015  # narrowest band (and the band RANSAC hypotheses are scored with)
MAX_BAND = 0.10  # widest band: noisier points are not part of the plane
BAND_SIGMAS = 3.0  # adaptive band = 3 sigma of the residuals (MAD estimate)
SUPPORT_TOL_FRAC = 0.03  # a pixel supports a plane if its point is within max(this, band)
MIN_POINTS = 100  # fewer valid points / inliers than this: no plane for the class / counter part
RANSAC_ITERS = 300
RANSAC_SAMPLE = 4000

MAX_WALLS = 4
MIN_WALL_POINTS = 200
MIN_WALL_FRACTION = 0.05
WALL_TO_FLOOR_DEG = 10.0  # walls: normal within 10° of perpendicular to the floor normal
WALL_MAX_SIN_Y = np.sin(np.radians(35))  # walls without a floor: |n_y| < sin 35°
MERGE_DEG, MERGE_MM, MERGE_FRAC = 8.0, 150.0, 0.04  # |Δd| < max(150 mm, 4 % of d)

LEVEL_DEG = 10.0  # ceiling / countertop normals within 10° of the floor normal
MAX_TILT_DEG = 75.0  # horizontal planes without a floor (as in geometry.plane_from_points)
COUNTER_HEIGHT_MM = (600.0, 1200.0)
MAX_COUNTERS = 3

# Furniture labelled wall (a kitchen's counter body): a "wall" with most of another
# wall's points behind it, that other wall rising above it, is in the room, not its
# boundary; wall seen below worktop height apart from the rest of its wall (inside an
# open shelf / cabinet) is not tiled.
FRONT_OF_WALL_FRAC = 0.5  # of the other wall's support points beyond the plane's band
RISES_ABOVE_MM = 300.0  # the other wall's median height above the floor exceeds its own by this
LOW_WALL_MM = 900.0  # worktop height when no countertop was fitted
LOW_WALL_PCT = 95  # a wall piece is low if this percentile of its points' heights is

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


@dataclass
class ScanPlane:
    id: str  # "floor", "ceiling", "wall-1".., "counter-1", "counter-1-edge"
    kind: str  # floor | wall | ceiling | countertop | counter_edge
    normal: np.ndarray  # (3,) unit, camera frame; points = {X : normal @ X == distance}
    distance: float  # mm, > 0
    support: np.ndarray  # (h, w) bool: label pixels assigned to this plane
    band: float = 0.0  # inlier band of the fit (fraction of distance): the points' noise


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


def _refine(pts: np.ndarray, inl: np.ndarray, band: float | None = None) -> _Fit | None:
    """Least-squares plane on the inliers, with the inlier `band` given or adapted to the noise.

    Adaptive: the band starts at TOL_FRAC and becomes BAND_SIGMAS x the residual sigma
    (MAD of the points within 3 x the current band, so a truncated estimate still grows
    towards the true noise); this keeps a noisy surface in one piece instead of peeling
    it into parallel slices. It is only used on clean single-surface point sets (the
    floor): next to a large perpendicular surface (a countertop above its front) the
    neighbour's points inflate the estimate. The fit itself uses the points within 2/3
    of the band so points of a neighbouring surface at the edge of the band (along a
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
        window = rel < 3 * band
        if adaptive and window.any():
            sigma = 1.4826 * float(np.median(rel[window]))
            band = float(np.clip(BAND_SIGMAS * sigma, TOL_FRAC, MAX_BAND))
        fit = _Fit(n, d, band)
        inl = rel < band * 2 / 3
    return fit


def _ransac(
    pts: np.ndarray, accept, rng: np.random.Generator, normal: np.ndarray | None = None,
    band: float | None = None,
):
    """Plane with the most inliers among those whose normal passes `accept(n)` (sign-free).

    With a known `normal` (level planes once the floor is known) each hypothesis is one
    point, which finds a small countertop among many front points; the refined normal
    is still fitted. `band`: inlier band (fraction of distance), None = adapt to the
    points. Returns (_Fit with distance > 0, inlier mask over `pts`) or None.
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
    fit = _refine(pts, np.abs(pts @ best[0] - best[1]) < tol, band)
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

    merged = True
    while merged:  # merge near-identical planes (one wall split in two)
        merged = False
        for i in range(len(found)):
            for j in range(i + 1, len(found)):
                if _same_plane(found[i][0], found[j][0]):
                    union = np.vstack([found[i][1], found[j][1]])
                    fit = _refine(union, np.ones(len(union), bool), band)
                    if fit is not None:
                        found[i] = (fit, union)
                        del found[j]
                        merged = True
                        break
            if merged:
                break
    found = [f for f in found if accept(f[0].normal)]
    found.sort(key=lambda f: -len(f[1]))
    return [f for f, _ in found[:MAX_WALLS]]


def _fit_counter(pts: np.ndarray, floor: _Fit | None, rng):
    """(top, edge or None) of one countertop region, or None without a plausible top."""
    floor_n = floor.normal if floor is not None else None
    band = floor.band if floor is not None else None
    pool = pts
    for _ in range(3):  # a horizontal slice of the front can win RANSAC; it fails refinement
        res = _ransac(pool, _level(floor_n), rng, floor_n, band)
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
    res = _ransac(pts[~on_top], _vertical(floor_n), rng, band=band)
    if res is None or res[1].sum() < MIN_POINTS:
        return top, None
    edge = res[0]
    # Refit both without the points along their shared corner, which lie inside both
    # bands and would tilt the (small) top towards the front.
    on_edge = edge.inliers(pts)
    if (on_top & ~on_edge).sum() >= MIN_POINTS:
        n, d = _refit(pts[on_top & ~on_edge])
        top = _Fit(n, d, top.band) if _level(floor_n)(n) else top
    if (on_edge & ~on_top).sum() >= MIN_POINTS:
        n, d = _refit(pts[on_edge & ~on_top])
        edge = _Fit(n, d, edge.band) if _vertical(floor_n)(n) else edge
    return top, edge


# ---------------------------------------------------------------- entry point


def fit_room_planes(labels: np.ndarray, geo: RoomGeometry) -> list[ScanPlane]:
    """Planes of the floor, ceiling, walls and countertops in a labelled room photo.

    `labels`: (h, w) uint8 codes of `labels.py`; `geo`: MoGe points of the same photo.
    """
    rng = np.random.default_rng(0)
    pix = _PixelPoints(geo, labels.shape)
    planes: list[ScanPlane] = []

    def add(id_, kind, fit: _Fit, support):
        if support.any():
            planes.append(ScanPlane(id_, kind, fit.normal, float(fit.distance), support, float(fit.band)))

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
    supports = pix.assign(labels == WALL, walls)
    order = sorted((s.nonzero()[1].mean(), i) for i, s in enumerate(supports) if s.any())
    for k, (_, i) in enumerate(order, 1):
        add(f"wall-{k}", "wall", walls[i], supports[i])

    counters = []
    count, comp, stats, _ = cv2.connectedComponentsWithStats((labels == COUNTERTOP).astype(np.uint8), connectivity=8)
    for c in sorted(range(1, count), key=lambda c: -stats[c, cv2.CC_STAT_AREA])[:MAX_COUNTERS]:
        region = comp == c
        pts = sample_points(geo.points, geo.valid, geo.stride, region).astype(np.float64)
        fit = _fit_counter(pts, floor, rng)
        if fit is None:
            continue
        top, edge = fit
        sup = pix.assign(region, [top] + ([edge] if edge is not None else []))
        if sup[0].any():
            counters.append((sup[0].nonzero()[1].mean(), top, edge, sup))
    for k, (_, top, edge, sup) in enumerate(sorted(counters, key=lambda c: c[0]), 1):
        add(f"counter-{k}", "countertop", top, sup[0])
        if edge is not None:
            add(f"counter-{k}-edge", "counter_edge", edge, sup[1])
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


def _counter_height(planes: list[ScanPlane], floor: ScanPlane) -> float:
    """Height above the floor of the lowest fitted countertop, else LOW_WALL_MM."""
    tops = [floor.distance - np.sign(p.normal @ floor.normal) * p.distance
            for p in planes if p.kind == "countertop"]
    return min(tops, default=LOW_WALL_MM)


def drop_furniture_walls(labels: np.ndarray, planes: list[ScanPlane],
                         geo: RoomGeometry) -> tuple[np.ndarray, list[ScanPlane]]:
    """Remove wall planes and wall pieces that are furniture, not the room's walls.

    A wall plane with at least FRONT_OF_WALL_FRAC of another wall's support points
    behind it (beyond its band, away from the camera) is in front of that wall; it is
    a cabinet the labeller took for wall if that wall rises above it (median height
    RISES_ABOVE_MM higher; without a floor: if that wall is larger in the photo). A
    wall of the next room seen through a door lies behind a real wall too, but no
    higher than it; a chimney breast reaches as high as the wall behind and stays.
    Its pixels go to the remaining wall whose band they are in, the rest become OBJECT.
    With a floor, a wall's support pieces lying below the lowest countertop
    (`_counter_height`; LOW_WALL_PCT of their heights) are removed and become OBJECT,
    except the wall's largest piece. Remaining walls are renumbered left to right.
    Returns the labels (a copy if changed) and the planes."""
    walls = [p for p in planes if p.kind == "wall"]
    if not walls:
        return labels, planes
    floor = next((p for p in planes if p.id == "floor"), None)
    pts = {p.id: sample_points(geo.points, geo.valid, geo.stride, p.support).astype(np.float64) for p in walls}
    size = {p.id: int(p.support.sum()) for p in walls}
    height = {k: float(np.median(floor.distance - X @ floor.normal)) if floor is not None and len(X) else 0.0
              for k, X in pts.items()}

    def rises(q: ScanPlane, p: ScanPlane) -> bool:
        if floor is None:
            return size[q.id] > size[p.id]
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
    out = labels
    supports = {p.id: p.support for p in kept}
    if dropped:
        out = labels.copy()
        freed = np.logical_or.reduce([p.support for p in dropped])
        fits = [_Fit(p.normal, p.distance, p.band) for p in kept]
        for p, extra in zip(kept, _PixelPoints(geo, labels.shape).assign(freed, fits)):
            supports[p.id] = p.support | extra
            freed &= ~extra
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

    if out is labels:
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
