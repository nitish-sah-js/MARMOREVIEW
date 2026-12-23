"""Per-surface alpha masks from room planes and semantic labels.

Where two shell surfaces (floor, walls, ceiling) meet, the seam is where their planes
intersect, so it is a straight line however ragged the labels are: each pixel goes to
the plane its ray hits first, among the planes whose label is nearby. Pixels along a
seam are anti-aliased by 4x4 supersampling. Objects (furniture, rugs, things on the
counter) are cut out with a soft mask that errs towards the object: a surface shrinks
`SAFETY_PX` away from an OBJECT outline (redrawn at full resolution by `objects.py`)
and `COARSE_SAFETY_PX` away from countertops, whose outline is the labeller's.

Labels miss parts of objects (a cabinet foot, a counter front taken for wall), so with
the room's MoGe points every surface is also gated by 3D evidence (`depth_gate`): a
pixel keeps a surface's tile only if its point lies on that surface's plane. The
tolerance is wide (the points' noise, at least GATE_TOL_FRAC of the plane's distance,
i.e. a relative depth error): it removes things standing in front of a surface, it
does not re-fit surfaces. Where the gate removes a clear object, its outline is
snapped to the photo (GrabCut in a band of one point-grid stride).
"""
from __future__ import annotations

import logging
import os
import re
import time

import cv2
import numpy as np

from . import config
from .depth import RoomGeometry
from .geometry import intrinsics
from .labels import CEILING, COUNTERTOP, FLOOR, OBJECT, WALL
from .layout import SUPPORT_TOL_FRAC, ScanPlane
from .objects import MAX_REFINED, _dilate, _erode, _grabcut, band_px

log = logging.getLogger("marble")

SEAM_BAND_PX = 24  # near a seam the planes decide; elsewhere the labels decide
# With MARBLE_SEAM_ENDS a plane's own pixels are looked for along the line across a seam: this far
# along it (that line is oblique to the seam in the photo, so SEAM_BAND_PX from the plane's support
# is more than SEAM_BAND_PX along it: at that reach a ceiling lost the last rows of its seam with a
# wall), and this far beside it (a support's outline is the depth grid's, a few px ragged).
ACROSS_REACH_PX = 2 * SEAM_BAND_PX
ACROSS_SIDE_PX = 2
SAFETY_PX = 1  # surfaces shrink this far away from (refined) OBJECT outlines...
EDGE_SIGMA = 0.7  # ...beyond which a 1 px soft edge smooths the outline's pixel steps
COARSE_SAFETY_PX = 2  # ...and this far away from countertops (label resolution)

# Edge refine (shell surfaces, `MARBLE_EDGE_REFINE`, default on): within the SAFETY_PX
# cut the object edge follows the photo (guided filter), so the cut only ever shrinks.
EDGE_RADIUS = 3  # guided filter radius
EDGE_EPS = 1e-3  # guided filter regulariser (lower follows weaker photo edges)
EDGE_MIN_COVER = 0.5  # the first ring stays fully object unless the photo clearly shows
EDGE_CLEAR = 0.1  # surface there (guided object value below this); then it is this much object
EDGE_FULL = 0.4  # in the ring a guided object value of this or more counts as fully object
# (in flat photo areas the guided filter falls back to the local mask mean)
SLIVER_BAND_PX = 4  # tile slivers are removed only this close to an object...
SLIVER_AREA_FRAC = 2e-4  # ...islands up to this fraction of the image, mostly bordered by it

# Depth gate. A point's residual |normal @ X - distance| / distance is its relative depth
# error along the ray if it lies on the plane, so the tolerance is a fraction of distance.
GATE_TOL_FRAC = SUPPORT_TOL_FRAC  # full alpha within max(this, the plane's band) of the plane...
GATE_RAMP = 1 / 3  # ...falling smoothly to 0 over a further third of that (4 % by default)
GATE_MAX_RES = 1.0  # residuals are clipped here; also the residual of "no evidence"
# Beside a pilaster (`ScanPlane.proud`) its wall takes what the walls left of the wall-labelled
# pixels this close to it: the step between the pilaster's face and the wall next to it is a
# few pixels of depth between the two planes, on neither, and showed as a hairline of photo.
PROUD_CLOSE_PX = 6
GATE_MIN_VALID = 0.5  # an invalid point is filled from its 3x3 neighbours if this many are valid
GATE_CLEAR = 3.0  # a removed region reaching this many tolerances off the plane is an object:
# its outline is snapped to the photo
MAX_SNAPPED = MAX_REFINED  # at most this many such regions are snapped (the largest)...
SNAP_MAX_FRAC = 0.02  # ...and none larger than this fraction of the image (they keep the soft gate)

SHELL_CODES = {"floor": FLOOR, "wall": WALL, "ceiling": CEILING}
COUNTER_KINDS = ("countertop", "counter_edge")

# 4x4 supersampling in an n-rooks pattern (every sample has its own x and y), over a
# footprint slightly wider than a pixel so that a near-vertical or near-horizontal seam
# leaves at least one partially covered pixel in every row / column it crosses.
_I, _J = np.mgrid[0:4, 0:4]
_FOOTPRINT_PX = 1.125
_SUB_X = (((4 * _J + _I).ravel() + 0.5) / 16 - 0.5) * _FOOTPRINT_PX
_SUB_Y = (((4 * _I + _J).ravel() + 0.5) / 16 - 0.5) * _FOOTPRINT_PX
_MIN_COS = 1e-9


def guided_filter(guide: np.ndarray, src: np.ndarray, radius: int = 4, eps: float = 1e-3) -> np.ndarray:
    """Edge-preserving smoothing of `src` (He et al.), following the edges of `guide`.

    `guide` may be BGR or grey, uint8 (scaled to 0..1) or float; returns float32."""
    if guide.ndim == 3:
        guide = cv2.cvtColor(guide, cv2.COLOR_BGR2GRAY)
    I = guide.astype(np.float32)
    if guide.dtype == np.uint8:
        I /= 255.0
    p = src.astype(np.float32)
    k = (2 * radius + 1, 2 * radius + 1)

    def box(x):
        return cv2.boxFilter(x, -1, k, borderType=cv2.BORDER_REFLECT)

    mean_i, mean_p = box(I), box(p)
    var = box(I * I) - mean_i * mean_i
    cov = box(I * p) - mean_i * mean_p
    a = cov / (var + eps)
    b = mean_p - a * mean_i
    return box(a) * I + box(b)


def object_alpha(image_bgr: np.ndarray, labels: np.ndarray, object_codes: set[int]) -> np.ndarray:
    """Soft mask (float32 0..1) of the pixels labelled one of `object_codes`; every
    labelled pixel and every pixel within the code's safety margin is exactly 1.

    OBJECT outlines are full resolution (see `objects.py`): SAFETY_PX plus a 1 px soft
    edge. Other codes (countertop) are at label resolution: their edges follow the photo
    (guided filter), then grow COARSE_SAFETY_PX."""
    out = np.zeros(labels.shape, np.float32)
    if OBJECT in object_codes:
        mask = (labels == OBJECT).astype(np.float32)
        if mask.any():
            core = cv2.dilate(mask, np.ones((2 * SAFETY_PX + 1,) * 2, np.uint8))
            out = np.maximum(core, cv2.GaussianBlur(core, (3, 3), EDGE_SIGMA))
    coarse = set(object_codes) - {OBJECT}
    if coarse:
        mask = np.isin(labels, list(coarse)).astype(np.float32)
        if mask.any():
            soft = np.maximum(np.clip(guided_filter(image_bgr, mask), 0.0, 1.0), mask)
            kernel = np.ones((2 * COARSE_SAFETY_PX + 1,) * 2, np.uint8)
            out = np.maximum(out, cv2.dilate(soft, kernel))
    return out


class _GridSampler:
    """Bilinear interpolation of point-grid values (point [i, j] is pixel (j, i) * stride)
    at every pixel of the photo."""

    def __init__(self, geo: RoomGeometry, shape: tuple[int, int]):
        h, w = shape
        s = np.float32(geo.stride)
        self.mx = np.broadcast_to(np.arange(w, dtype=np.float32)[None, :] / s, (h, w)).copy()
        self.my = np.broadcast_to(np.arange(h, dtype=np.float32)[:, None] / s, (h, w)).copy()

    def __call__(self, grid: np.ndarray) -> np.ndarray:
        return cv2.remap(grid.astype(np.float32), self.mx, self.my, cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_REPLICATE)


def _residual(geo: RoomGeometry, p: ScanPlane) -> np.ndarray:
    """|normal @ X - distance| / distance of every grid point, clipped to GATE_MAX_RES.

    An invalid point surrounded by valid ones (MoGe drops isolated points) takes their
    mean: it is no evidence of an object, and an object of its own would show in its
    valid neighbours. Without enough valid neighbours (a patch MoGe gave up on: glass,
    a mirror, the view out of a window) the point says nothing either way, and when
    unsure the pixel goes to the object: it gets GATE_MAX_RES."""
    with np.errstate(invalid="ignore", over="ignore"):
        r = np.abs(geo.points @ p.normal.astype(np.float32) - np.float32(p.distance)) / np.float32(p.distance)
    ok = geo.valid & np.isfinite(r)
    r = np.where(ok, np.minimum(r, GATE_MAX_RES), 0).astype(np.float32)
    w = ok.astype(np.float32)
    num = cv2.blur(r, (3, 3), borderType=cv2.BORDER_REFLECT)
    den = cv2.blur(w, (3, 3), borderType=cv2.BORDER_REFLECT)
    fill = np.where(den >= GATE_MIN_VALID, num / np.maximum(den, 1e-6), GATE_MAX_RES)
    return np.where(ok, r, fill).astype(np.float32)


def _snap_gate(image_bgr: np.ndarray, gate: np.ndarray, res: np.ndarray, owned: np.ndarray,
               tol: float, stride: int) -> np.ndarray:
    """`gate` with the outline of every region it clearly removes from `owned` redrawn
    along the photo's edges.

    The interpolated residual crosses the tolerance close to the last on-plane grid
    point (the object's residual is large), so the gate errs a stride towards the
    object, along the point grid; but at an object's foot, where monocular depth is
    smooth across the contact, the residual climbs gradually and the gate leaves the
    lowest part of the object on the surface. GrabCut decides a band around such a
    region, one stride into it and `objects.band_px` out of it (growing it only takes
    surface that looks like the object): the region's interior is object, as is every pixel the surface does not own
    (other objects, other surfaces) except the ring just outside what it owns (an
    object's safety margin looks like the surface), the owned pixels beyond the band
    are surface. The outline then gets the OBJECT edge (SAFETY_PX plus a soft pixel).

    Snapping only ever takes more: it never gives back a pixel whose residual is beyond
    the gate's ramp (colour alone cannot put tile on a point off the plane), nor the
    soft gate of a region that is not clearly an object. At most MAX_SNAPPED regions
    are snapped (the largest), and none above SNAP_MAX_FRAC of the image: GrabCut on
    those costs seconds, they keep the soft gate."""
    removed = owned & (gate < 0.5)
    if not removed.any():
        return gate
    t0 = time.perf_counter()
    band = max(2, stride)
    grow = max(band, band_px(gate.shape))
    pad = 2 * grow
    h, w = gate.shape
    # Fragments closer than a band (a strip along an object, broken by the grid) share a cut.
    near = _dilate(removed, band)
    count, comp, stats, _ = cv2.connectedComponentsWithStats(near.astype(np.uint8), connectivity=8)
    clear = []  # (removed area, component, crop)
    for c in range(1, count):
        x, y, bw, bh, _ = stats[c]
        x0, y0, x1, y1 = max(x - pad, 0), max(y - pad, 0), min(x + bw + pad, w), min(y + bh + pad, h)
        m = (comp[y0:y1, x0:x1] == c) & removed[y0:y1, x0:x1]
        if res[y0:y1, x0:x1][m].max() < GATE_CLEAR * tol:
            continue  # a surface drifting just off its plane: the soft gate stays
        clear.append((int(m.sum()), c, (x0, y0, x1, y1), m))
    clear.sort(key=lambda r: -r[0])
    too_big = sum(area > SNAP_MAX_FRAC * h * w for area, *_ in clear)
    todo = [r for r in clear if r[0] <= SNAP_MAX_FRAC * h * w][:MAX_SNAPPED]
    obj, region = np.zeros((h, w), bool), np.zeros((h, w), bool)
    snapped_comps = set()
    for _, c, (x0, y0, x1, y1), m in todo:
        own = owned[y0:y1, x0:x1]
        ring = ~own & _dilate(own, SAFETY_PX + 1)
        grown, inner = _dilate(m, grow), _erode(m, band)
        fg = _grabcut(image_bgr, (x0, y0, x1, y1), inner | (~own & ~ring), (grown & own & ~inner) | ring, m, False)
        obj[y0:y1, x0:x1] |= m if fg is None else (fg & grown) | inner
        region[y0:y1, x0:x1] |= _dilate(m, grow + SAFETY_PX + 2)
        snapped_comps.add(c)
    if clear:
        log.debug("gate snap: %d of %d clear regions in %.2fs (%d above %.0f %% of the image kept soft)",
                  len(todo), len(clear), time.perf_counter() - t0, too_big, 100 * SNAP_MAX_FRAC)
    if not region.any():
        return gate
    core = cv2.dilate(obj.astype(np.float32), np.ones((2 * SAFETY_PX + 1,) * 2, np.uint8))
    snapped = 1.0 - np.maximum(core, cv2.GaussianBlur(core, (3, 3), EDGE_SIGMA))
    # What snapping may give back: pixels within the gate's ramp, except where another
    # (unsnapped) removed region keeps its own soft gate.
    cap = (res < (1 + GATE_RAMP) * tol).astype(np.float32)
    others = (comp > 0) & ~np.isin(comp, list(snapped_comps))
    cap = np.where(others, gate, cap)
    return np.where(region, np.minimum(snapped, cap), gate).astype(np.float32)


def _gate_tol(plane: ScanPlane) -> float:
    return max(GATE_TOL_FRAC, plane.band)


def _owned_residual(geo: RoomGeometry, r: np.ndarray, owned: np.ndarray, sampler: _GridSampler) -> np.ndarray:
    """Grid residual `r` interpolated to full size from the grid points on `owned`
    pixels (elsewhere from all four around)."""
    h, w = owned.shape
    ph, pw = r.shape
    gy = np.minimum(np.arange(ph) * geo.stride, h - 1)
    gx = np.minimum(np.arange(pw) * geo.stride, w - 1)
    wgt = owned[np.ix_(gy, gx)].astype(np.float32)
    num, den = sampler(r * wgt), sampler(wgt)
    return np.where(den > 1e-3, num / np.maximum(den, 1e-3), sampler(r))


def depth_gate(image_bgr: np.ndarray, geo: RoomGeometry, plane: ScanPlane, owned: np.ndarray,
               sampler: _GridSampler | None = None) -> np.ndarray:
    """Soft mask (float32 0..1) of the pixels whose MoGe point lies on `plane`.

    1 within tol = max(GATE_TOL_FRAC, plane.band) x distance of the plane, 0 beyond
    (1 + GATE_RAMP) x tol, smoothstep between. The residual is interpolated bilinearly
    from the grid points on pixels the surface owns (`owned`; elsewhere from all four
    around): an object the labels already cut out is not evidence against the surface
    next to it, its outline is the label's. It is interpolated as a magnitude, so that a
    point in front and one behind cannot average to "on the plane". Regions of `owned`
    it clearly removes get an outline snapped to the photo (`_snap_gate`)."""
    sampler = sampler or _GridSampler(geo, owned.shape)
    res = _owned_residual(geo, _residual(geo, plane), owned, sampler)
    tol = _gate_tol(plane)
    t = np.clip(((1 + GATE_RAMP) * tol - res) / (GATE_RAMP * tol), 0.0, 1.0)
    gate = t * t * (3 - 2 * t)
    return _snap_gate(image_bgr, gate, res, owned, tol, geo.stride)


def _near(mask: np.ndarray) -> np.ndarray:
    """Pixels within SEAM_BAND_PX of a pixel of `mask`."""
    if not mask.any():
        return np.zeros(mask.shape, bool)
    return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 3) <= SEAM_BAND_PX


def _support_across(own: np.ndarray, ys: np.ndarray, xs: np.ndarray, p: ScanPlane, across: np.ndarray,
                    K: np.ndarray) -> np.ndarray:
    """Per pixel (ys, xs): whether `own` has a pixel within ACROSS_REACH_PX of it along the image
    of `across`, a direction in `p`'s plane, taken at the point where the pixel's ray meets
    that plane (either way along it). A pixel whose ray does not meet the plane has none; one
    where the direction points along the ray cannot be judged and counts as having it."""
    h, w = own.shape
    f, cx, cy = K[0, 0], K[0, 2], K[1, 2]
    rays = np.stack([(xs - cx) / f, (ys - cy) / f, np.ones(len(xs))], 1)
    cos = rays @ p.normal
    hit = cos > _MIN_COS
    X = rays * (p.distance / np.where(hit, cos, 1.0))[:, None]
    X2 = X + (0.01 * X[:, 2])[:, None] * across[None, :]
    ok = hit & (X2[:, 2] > 1e-6)
    z2 = np.where(ok, X2[:, 2], 1.0)
    dx, dy = f * X2[:, 0] / z2 + cx - xs, f * X2[:, 1] / z2 + cy - ys
    length = np.hypot(dx, dy)
    flat = ok & (length < 1e-3)  # the direction is along the ray: no line in the photo
    ok &= ~flat
    dx, dy = dx / np.maximum(length, 1e-3), dy / np.maximum(length, 1e-3)
    found = flat.copy()
    for k in range(1, ACROSS_REACH_PX + 1):
        for sign in (1, -1):
            x = np.rint(xs + sign * k * dx).astype(np.int64)
            y = np.rint(ys + sign * k * dy).astype(np.int64)
            inside = ok & (x >= 0) & (x < w) & (y >= 0) & (y < h)
            found[inside] |= own[y[inside], x[inside]]
    return found


def _across_seams(shell: list[ScanPlane], eligible: list[np.ndarray], labels: np.ndarray,
                  K: np.ndarray) -> list[np.ndarray]:
    """`eligible` with every plane held to its own extent at a seam (MARBLE_SEAM_ENDS).

    Near a seam the planes decide who owns a pixel, so that the seam is their straight line
    and not the labels' outline; but a plane is infinite and a surface is not. A plane may
    take a pixel labelled another kind only where its own support lies **across the seam**
    from that pixel: along the direction in its own plane at right angles to the line where
    it meets the plane that kind's label belongs to (up a wall from the floor's line, out
    over the floor from a wall's line). Beside a surface's end there is none: the floor seen
    through a doorway, a few cm behind the wall's plane, is hit "through" the wall first and
    passes its depth gate (99b6d728df2044fc: a tab of wall tile 25 px along the floor at each
    wall end). Pixels of the plane's own kind, of no shell kind, or where no plane of the
    label's kind is eligible are as before; so are parallel planes, which have no seam, and
    every seam with the ceiling: it is never tiled, and the label model calls a concrete beam
    along a wall's top "ceiling" 25 px deep (a9cb3d3b: held to its extent there, the wall lost
    the beam a person had kept on it)."""
    side = 2 * ACROSS_SIDE_PX + 1
    out = []
    for i, p in enumerate(shell):
        keep = eligible[i].copy()
        if p.kind == "ceiling":
            out.append(keep)
            continue
        own = cv2.dilate(p.support.astype(np.uint8), np.ones((side, side), np.uint8)).astype(bool)
        for kind, code in SHELL_CODES.items():
            if kind == p.kind or kind == "ceiling":
                continue
            ys, xs = np.nonzero(eligible[i] & (labels == code))
            if not len(ys):
                continue
            judged = np.zeros(len(ys), bool)
            found = np.zeros(len(ys), bool)
            for j, q in enumerate(shell):
                if q.kind != kind:
                    continue
                at = eligible[j][ys, xs]
                seam = np.cross(p.normal, q.normal)
                norm = float(np.linalg.norm(seam))
                if not at.any() or norm < 1e-3:
                    continue
                across = np.cross(seam / norm, p.normal)
                found[at] |= _support_across(own, ys[at], xs[at], p, across, K)
                judged |= at
            keep[ys[judged & ~found], xs[judged & ~found]] = False
        out.append(keep)
    return out


def _ownership(planes: list[ScanPlane], eligible: list[np.ndarray], K: np.ndarray,
               farthest: bool = False) -> list[np.ndarray]:
    """Per plane, the fraction of each pixel whose ray hits it first (or last, with
    `farthest`) among the planes eligible at that pixel; positive hits only."""
    h, w = eligible[0].shape
    f, cx, cy = K[0, 0], K[0, 2], K[1, 2]
    rx = ((np.arange(w) - cx) / f).astype(np.float32)[None, :]
    ry = ((np.arange(h) - cy) / f).astype(np.float32)[:, None]

    def scores(sx, sy, elig):
        out = []
        for p, e in zip(planes, elig):
            n = p.normal.astype(np.float32)
            cos = n[0] * sx + n[1] * sy + n[2]  # normal @ ray, ray = (x, y, 1): depth = d / cos
            ok = (cos > _MIN_COS) & e
            depth = np.float32(p.distance) / np.where(ok, cos, np.float32(1))
            out.append(np.where(ok, -depth if farthest else depth, np.float32(np.inf)))
        s = np.stack(out)
        owner = s.argmin(0)
        return np.where(np.isfinite(s.min(0)), owner, -1)

    owner = scores(rx, ry, eligible)
    alphas = [(owner == i).astype(np.float32) for i in range(len(planes))]

    # Supersample where the 3x3 neighbourhood disagrees about the owner.
    code = (owner + 1).astype(np.uint8)
    k3 = np.ones((3, 3), np.uint8)
    ys, xs = np.nonzero(cv2.dilate(code, k3) != cv2.erode(code, k3))
    if len(ys):
        sx = rx[0, xs][:, None] + (_SUB_X / f).astype(np.float32)[None, :]
        sy = ry[ys, 0][:, None] + (_SUB_Y / f).astype(np.float32)[None, :]
        sub = scores(sx, sy, [e[ys, xs][:, None] for e in eligible])
        for i, a in enumerate(alphas):
            a[ys, xs] = (sub == i).mean(1)
    return alphas


_EDGE_ID = re.compile(r"^(.*)-edge\d*$")


def _counter_groups(planes: list[ScanPlane]) -> dict[str, list[ScanPlane]]:
    """Each worktop with all its front faces ("counter-1-edge", "-edge2", ...: an
    L-shaped worktop has one per arm)."""
    groups: dict[str, list[ScanPlane]] = {}
    for p in planes:
        if p.kind in COUNTER_KINDS:
            m = _EDGE_ID.match(p.id)
            groups.setdefault(m.group(1) if m else p.id, []).append(p)
    return groups


def _face_columns(p: ScanPlane, shape) -> np.ndarray | None:
    """The columns a front face runs along, as a mask (None: no columns known)."""
    if p.kind != "counter_edge" or p.columns is None or not len(p.columns):
        return None
    cols = np.zeros(shape[1], bool)
    c = np.asarray(p.columns, int)
    cols[c[(c >= 0) & (c < shape[1])]] = True
    return np.broadcast_to(cols[None, :], shape)


def surface_alphas(image_bgr: np.ndarray, labels: np.ndarray, planes: list[ScanPlane],
                   f: float, geo: RoomGeometry | None = None) -> dict[str, np.ndarray]:
    """Alpha (float32 0..1, image size) of every plane, by `ScanPlane.id`.

    Shell surfaces partition the pixels they own (their alphas sum to at most 1), only
    near their own support, and stay clear of objects and countertops; countertop top /
    front split the COUNTERTOP region they were fitted on (never beyond it) and stay
    clear of objects. Unowned pixels are 0. With `geo` (the points the planes were
    fitted to) every surface but the ceiling (never tiled) is also gated by its points
    (`depth_gate`); a shell plane is not eligible where its point fails its gate but
    lies on another eligible plane, so a plane in front does not take pixels of the
    plane behind it; pixels the gate removes belong to no surface."""
    h, w = labels.shape
    K = intrinsics(f, w, h)
    out = {p.id: np.zeros((h, w), np.float32) for p in planes}
    sampler = _GridSampler(geo, (h, w)) if geo is not None else None

    def gated(p: ScanPlane, a: np.ndarray) -> np.ndarray:
        if geo is None or p.kind == "ceiling" or not a.any():
            return a
        if p.proud is None:
            return a * depth_gate(image_bgr, geo, p, a > 0, sampler)
        # A pilaster stands off its wall's plane: its points are no evidence against the
        # wall, neither on it nor on the wall beside it (the residual is interpolated).
        return a * np.maximum(depth_gate(image_bgr, geo, p, (a > 0) & ~p.proud, sampler), p.proud)

    shell = [p for p in planes if p.kind in SHELL_CODES]
    if shell:
        # A plane may own pixels near its kind's label *and* near its own support. On a
        # pixel labelled another shell kind it may only do so at a seam, i.e. near the
        # support of a fitted plane of that kind; so a labelled surface without a fitted
        # plane is left out rather than claimed by a neighbouring plane extended into it.
        supports = {kind: _near(np.logical_or.reduce([p.support for p in shell if p.kind == kind]))
                    for kind in {p.kind for p in shell}}
        near = {kind: _near(labels == code) for kind, code in SHELL_CODES.items()}
        # Pixels labelled `kind` that no fitted plane of that kind is near.
        orphan = {kind: (labels == code) & ~supports[kind] if kind in supports else labels == code
                  for kind, code in SHELL_CODES.items()}
        eligible = []
        for p in shell:
            ok = near[p.kind] & _near(p.support)
            for kind in SHELL_CODES:
                if kind != p.kind:
                    ok &= ~orphan[kind]
            eligible.append(ok)
        if config.seam_ends_enabled():
            eligible = _across_seams(shell, eligible, labels, K)
        if geo is not None:
            # A pixel whose point lies on another eligible plane and not on this one is
            # that plane's: a plane in front would take it, then lose it to its gate.
            # Pixels on no plane (objects) stay eligible; the gate cuts them out.
            on = []  # per plane: eligible pixels whose point would pass its gate
            for p, e in zip(shell, eligible):
                if p.kind == "ceiling" or not e.any():
                    on.append(e)
                else:
                    proud = p.proud if p.proud is not None else np.zeros(e.shape, bool)
                    res = _owned_residual(geo, _residual(geo, p), e & ~proud, sampler)
                    on.append(e & ((res < (1 + GATE_RAMP) * _gate_tol(p)) | proud))
            for i in range(len(shell)):
                others = [o for j, o in enumerate(on) if j != i]
                if others:
                    eligible[i] = eligible[i] & (on[i] | ~np.logical_or.reduce(others))
        refine = edge_refine_enabled()
        if refine:
            t0 = time.perf_counter()
            obj = np.maximum(refined_object_alpha(image_bgr, labels),
                             object_alpha(image_bgr, labels, {COUNTERTOP}))
        else:
            obj = object_alpha(image_bgr, labels, {OBJECT, COUNTERTOP})
        cut = 1.0 - obj
        for p, a in zip(shell, _ownership(shell, eligible, K)):
            out[p.id] = gated(p, a * cut)
        for p in shell:
            if p.proud is not None and geo is not None:
                side = 2 * PROUD_CLOSE_PX + 1
                beside = cv2.dilate(p.proud.astype(np.uint8), np.ones((side, side), np.uint8)).astype(bool)
                beside &= labels == SHELL_CODES[p.kind]
                left = np.clip(1.0 - np.sum([out[q.id] for q in shell], axis=0), 0.0, 1.0)
                out[p.id] = out[p.id] + np.where(beside, left * cut, 0.0).astype(np.float32)
        if refine:
            for p in shell:
                out[p.id] = remove_slivers(out[p.id], labels)
            log.debug("edge refine %.2fs", time.perf_counter() - t0)

    groups = _counter_groups(planes)
    if groups:
        counter = labels == COUNTERTOP
        _, comp = cv2.connectedComponents(counter.astype(np.uint8), connectivity=8)
        cut = 1.0 - object_alpha(image_bgr, labels, {OBJECT})
        k3 = np.ones((3, 3), np.uint8)
        for group in groups.values():
            # The region is the labelled region the counter's surface lies in: the
            # label knows where the countertop is, the depth only how big it is.
            # (A countertop the labeller called "cabinet" and the geometry
            # promoted has no label of its own; its support is the region then.)
            touched = np.unique(comp[counter & np.logical_or.reduce([p.support for p in group])])
            region = np.isin(comp, touched[touched > 0])
            if not region.any():
                region = np.logical_or.reduce([p.support for p in group])
            if not region.any():
                continue
            # The outline is the region; its outermost pixel ring is softened following
            # the photo, so no alpha falls outside it.
            soft = np.clip(guided_filter(image_bgr, region.astype(np.float32)), 0.0, 1.0)
            rim = region & ~cv2.erode(region.astype(np.uint8), k3).astype(bool)
            outline = np.where(rim, soft, region.astype(np.float32))
            # The top and its front faces share one labelled region. The depth
            # split stays the conservative base. A face's geometric band is
            # authoritative, while the top's own rows (including a recovered
            # L-shaped arm) stay with the top instead of being claimed by a
            # face plane whose edge-on fit can intersect far behind it.
            edge_own = np.zeros(region.shape, bool)
            for p in group:
                if p.kind == "counter_edge" and p.own is not None:
                    edge_own |= p.own
            # A face competes only along its own arm: its plane is taken as
            # infinite, so beyond its arm it would be "hit" behind the other arm's
            # top and take that top's pixels (which then went to nobody).
            eligible = []
            for p in group:
                cols = _face_columns(p, region.shape)
                eligible.append(region if cols is None else region & cols)
            share = _ownership(group, eligible, K, farthest=True)
            for index, p in enumerate(group):
                own = p.own if p.own is not None else None
                if p.kind == "counter_edge" and own is not None:
                    # The front face: the slab's thickness below the seam, where the
                    # depth is no evidence (the face is seen edge-on). The rest of
                    # the face (the cabinet below) keeps the photo.
                    out[p.id] = (own * cut).astype(np.float32)
                    continue
                a = share[index] * (1.0 - edge_own) * outline * cut
                if own is not None and own.any():
                    # The surface's own rows up to the seam: the depth cut them short
                    # (it is unreliable there), so they are not gated away. A front
                    # face owns the same seam rows, so it keeps them instead.
                    top_own = own & ~edge_own
                    a = gated(p, a * (1.0 - top_own)) + top_own * cut
                else:
                    a = gated(p, a)
                out[p.id] = a.astype(np.float32)
    return out


def edge_refine_enabled() -> bool:
    """`MARBLE_EDGE_REFINE=off` restores the plain SAFETY_PX object cut on shell surfaces."""
    return os.environ.get("MARBLE_EDGE_REFINE", "on") != "off"


def refined_object_alpha(image_bgr: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """OBJECT cut for shell surfaces whose edge follows the photo (edge refine).

    Never more than `object_alpha`'s SAFETY_PX cut, only less: every OBJECT pixel stays
    exactly 1 (no tile on objects); around them the cut is the photo-guided filter of the
    OBJECT mask, so where the photo shows surface right next to the object the halo
    shrinks and the outline's pixel steps soften along the real edge. The first ring
    stays 1 (errs towards the object) unless the photo clearly shows surface there
    (guided value < EDGE_CLEAR), then EDGE_MIN_COVER."""
    mask = labels == OBJECT
    base = object_alpha(image_bgr, labels, {OBJECT})
    if not mask.any():
        return base
    soft = np.clip(guided_filter(image_bgr, mask.astype(np.float32), radius=EDGE_RADIUS, eps=EDGE_EPS), 0.0, 1.0)
    out = np.clip(soft / EDGE_FULL, 0.0, 1.0)
    ring1 = cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & ~mask
    out[ring1] = np.where(soft[ring1] < EDGE_CLEAR, EDGE_MIN_COVER, 1.0)
    out = np.minimum(out, base)
    out[mask] = 1.0
    return out


def remove_slivers(alpha: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """Drops thin tile (narrower than 3 px) and small tile islands next to objects.

    Only pixels within SLIVER_BAND_PX of an OBJECT are touched, and only ever set to 0,
    so the alphas still partition and unsure strips go to the object."""
    obj = (labels == OBJECT).astype(np.uint8)
    on = (alpha >= 0.5).astype(np.uint8)
    if not obj.any() or not on.any():
        return alpha
    k3 = np.ones((3, 3), np.uint8)
    band = cv2.dilate(obj, np.ones((2 * SLIVER_BAND_PX + 1,) * 2, np.uint8)).astype(bool)
    drop = on.astype(bool) & ~cv2.morphologyEx(on, cv2.MORPH_OPEN, k3).astype(bool) & band
    # Small islands of tile mostly bordered by an object (a rim or gap the labels left).
    n, comp, stats, _ = cv2.connectedComponentsWithStats(on, connectivity=8)
    max_area = max(16, int(SLIVER_AREA_FRAC * alpha.size))
    small = np.flatnonzero(stats[:, cv2.CC_STAT_AREA] <= max_area)
    small = small[small > 0]
    if small.size:
        border = on.astype(bool) & ~cv2.erode(on, k3, borderType=cv2.BORDER_REPLICATE).astype(bool)
        touch = border & cv2.dilate(obj, k3).astype(bool)
        nb = np.bincount(comp[border], minlength=n)
        nt = np.bincount(comp[touch], minlength=n)
        bad = np.zeros(n, bool)
        bad[small] = nt[small] > 0.5 * np.maximum(nb[small], 1)
        drop |= bad[comp] & band
    if not drop.any():
        return alpha
    out = alpha.copy()
    out[drop] = 0.0
    return out
