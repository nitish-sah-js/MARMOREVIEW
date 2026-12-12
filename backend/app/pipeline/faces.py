"""The planar faces of an object the customer selected to clad (a box, a ledge, a pillar).

"Fix a surface" with "This is a box or pillar" saves the selection as one surface per
face, each on its own plane, so the tile turns the object's corners instead of running
flat across them. The faces come from the room's depth points (MoGe, `RoomGeometry`):

- a sequential RANSAC on the selection's points with an **absolute** inlier band in mm
  (a face seen edge-on is close to the camera's own line of sight: a band relative to
  the plane's distance from the camera would be almost nothing there);
- a candidate parallel to an accepted face (within `FACE_MIN_ANGLE_DEG`) is one of three
  things. A **fixture** on it (a flush plate, a pipe: seen 54 mm proud and 8 deg off on
  a real box): the face encloses it in the picture - never a face. The face's own
  **bend** (the depth model bends a flat wall by centimetres): it leaves the face
  without a jump - never a face. A **step** (a ledge, the wall behind a box, 44 and
  156 mm behind the front on a real stepped box): set back by `STEP_MIN_MM` or more
  with a jump, and reaching the selection's outline - a face of its own, on its own
  plane (drawn on the front's plane it is laid out wrong by its whole depth);
- a face is judged by its real size (`MIN_FACE_MM` x `MIN_FACE_LONG_MM` of its largest
  piece), not by its share of the selection: a ledge's top is a few percent of a big
  selection and still a face;
- every point is labelled with its face, the rest (fixtures, depth edges, missing
  depth) with the face of its nearest labelled neighbour in the picture;
- where two faces share an edge, the seam is the line where their planes meet
  (`_seam_shares`): at a **convex** edge (a box's corner) the visible face is the one
  the ray enters last, at a **concave** one (a ledge's top against the wall behind)
  the first; where one face only hides another, it is the labels' own boundary.

The faces' alphas add up to the selection's alpha. Pure: no I/O, no labels, no model.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import cv2
import numpy as np

from .coverage import _near
from .depth import RoomGeometry
from .geometry import intrinsics
from .layout import _refit, _worktop_size
from .straighten import straighten_alpha

MAX_FACES = 8  # a box shows three faces; a stepped one (a box, a ledge, their tops) a few more
MAX_ROUNDS = 16  # RANSAC rounds: fixtures and bends use rounds without becoming faces
MIN_FACE_POINTS = 60  # in a face's largest piece
MIN_FACE_CORE = 30  # ... of which this many are not on the piece's own border (a face has width)
MIN_FACE_MM, MIN_FACE_LONG_MM = 60.0, 120.0  # a face's largest piece on its plane (5-95 % extents)
FACE_MIN_ANGLE_DEG = 25.0  # nearer to an accepted face: parallel to it (a fixture, a bend or a step)
SQUARE_DEG = 20.0  # a face this close to level or to upright is squared to gravity
SQUARE_KEEP = 0.6  # ... if the squared plane keeps this much of the fitted plane's points
STEP_MIN_MM = 30.0  # a parallel plane set back less than this is the face itself
STEP_JUMP_FRAC = 0.6  # ... and a step keeps this much of its offset right at the face's border
STEP_OPEN_FRAC = 0.15  # ... and this much of its surroundings is the outline or another face
ENCLOSED_FRAC = 0.7  # a piece of a face this much surrounded by one other face is a fixture on it
SEAM_AGREE = 0.5  # two faces' seam is their planes' line when the labels agree this much beside it
SEAM_REACH_FRAC, SEAM_REACH_MIN_PX = 0.012, 6  # how far from the labels' boundary that line may be
SEAM_SMOOTH_PX = 1.5  # the labels' own boundaries (no shared edge) are smoothed by this
BAND_FRAC, BAND_MIN_MM, BAND_MAX_MM = 0.006, 6.0, 20.0  # inlier band: of the median depth
LABEL_BANDS = 2.0  # a point is its face's within this many bands
RANSAC_ITERS = 400
RANSAC_SCORE_PTS = 4000  # hypotheses are scored on at most this many points
NEIGHBOUR_CELLS = 6  # a hypothesis' points are this close on the point grid
SPECK_FRAC, SPECK_MIN = 0.05, 6  # a face's pieces smaller than this (of its largest) are noise
TOP_DEG = 20.0  # a face this close to level is the object's top
TOP_NY_NO_DOWN = np.cos(np.radians(35))


@dataclass(eq=False)  # arrays: compared by identity
class Face:
    normal: np.ndarray  # (3,) unit, camera frame; {X : normal @ X == distance}
    distance: float  # mm, > 0 (the camera is on the negative side)
    alpha: np.ndarray  # float32 (h, w), 0..1
    role: str  # "front" | "step" (parallel to the front) | "side" | "top"
    convex_with: set[int] = field(default_factory=set)  # faces it shares a convex edge with


def band_mm(depths: np.ndarray) -> float:
    """The inlier band of the selection's points (mm): its points' noise grows with depth."""
    return float(np.clip(BAND_FRAC * float(np.median(depths)), BAND_MIN_MM, BAND_MAX_MM))


def _samples(alpha: np.ndarray, geo: RoomGeometry):
    """The selection on the point grid: (cells in the selection, cells with a valid point,
    their grid indices (i, j), their points)."""
    gh, gw = geo.valid.shape
    s = geo.stride
    h, w = alpha.shape
    ii = np.minimum(np.arange(gh) * s, h - 1)
    jj = np.minimum(np.arange(gw) * s, w - 1)
    inside = alpha[np.ix_(ii, jj)] >= 0.5
    inside[(np.arange(gh) * s >= h)[:, None] | (np.arange(gw) * s >= w)[None, :]] = False
    ok = inside & geo.valid & np.isfinite(geo.points).all(-1)
    idx = np.argwhere(ok)
    return inside, ok, idx, geo.points[ok].astype(np.float64)


def _ransac(pts: np.ndarray, idx: np.ndarray, pool: np.ndarray, band: float,
            rng: np.random.Generator):
    """The plane with the most points of `pool` within `band` mm, refined; (normal,
    distance, inlier indices into `pts`) or None. Each hypothesis is three points close
    together on the grid, so it lies on one face far more often than three points drawn
    from the whole object (a face of 15 % would almost never get all three)."""
    if len(pool) < MIN_FACE_POINTS:
        return None
    grid = {tuple(c): k for k, c in enumerate(idx[pool])}
    score = pool if len(pool) <= RANSAC_SCORE_PTS else rng.choice(pool, RANSAC_SCORE_PTS, replace=False)
    best, best_n = None, -1
    for _ in range(RANSAC_ITERS):
        a = int(rng.integers(len(pool)))
        ci, cj = idx[pool[a]]
        trio = [pool[a]]
        for _ in range(12):
            if len(trio) == 3:
                break
            di, dj = rng.integers(-NEIGHBOUR_CELLS, NEIGHBOUR_CELLS + 1, 2)
            k = grid.get((int(ci + di), int(cj + dj)))
            if k is not None and pool[k] not in trio:
                trio.append(pool[k])
        if len(trio) < 3:
            continue
        p0, p1, p2 = pts[trio]
        n = np.cross(p1 - p0, p2 - p0)
        ln = float(np.linalg.norm(n))
        if ln < 1e-6:
            continue
        n /= ln
        hits = int((np.abs((pts[score] - p0) @ n) < band).sum())
        if hits > best_n:
            best, best_n = (n, float(n @ p0)), hits
    if best is None:
        return None
    n, d = best
    for _ in range(3):  # refine: least squares on the inliers, then the inliers again
        inl = pool[np.abs(pts[pool] @ n - d) < band]
        if len(inl) < 3:
            return None
        n, d = _refit(pts[inl])
    inl = pool[np.abs(pts[pool] @ n - d) < band]
    return n, d, inl


def _largest_piece(idx: np.ndarray, inl: np.ndarray, shape) -> tuple[np.ndarray, np.ndarray]:
    """The largest connected piece of a plane's inliers on the point grid: (the inliers
    in it, its cells as a grid mask)."""
    grid = np.zeros(shape, np.uint8)
    grid[idx[inl, 0], idx[inl, 1]] = 1
    n_cc, cc, stats, _ = cv2.connectedComponentsWithStats(grid, connectivity=8)
    if n_cc <= 1:
        return inl[:0], grid.astype(bool)
    big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return inl[cc[idx[inl, 0], idx[inl, 1]] == big], cc == big


def _with_shared_edges(pts, idx, piece, cells, plane, others, band, pool) -> np.ndarray:
    """A face's piece with its own points along the edges it shares with accepted faces.

    A face that meets an accepted one (`others`: those it is not parallel to) has lost
    the points along their shared edge to it: that face's band took them out of the
    `pool` first. A narrow face with a neighbour on each side loses most of its width
    that way (a pilaster's front, 110 mm wide between the wall and its own side: 50 mm
    were left on a real room, and it was dropped as a sliver - the wall's tile ran flat
    across it). The points on this face's plane that such a neighbour took, joined to
    the piece on the grid, are the face's own: its real size is measured with them."""
    if not others or not len(piece):
        return pts[piece]
    n, d = plane
    shared = np.zeros(len(pts), bool)
    for on, od in others:
        shared |= np.abs(pts @ on - od) < LABEL_BANDS * band
    shared[pool] = False  # still in the pool: the candidate's own, already in the piece (or not its points)
    shared &= np.abs(pts @ n - d) < band
    if not shared.any():
        return pts[piece]
    grid = cells.astype(np.uint8)
    grid[idx[shared, 0], idx[shared, 1]] = 1
    _, cc = cv2.connectedComponents(grid, connectivity=8)
    joined = shared & np.isin(cc[idx[:, 0], idx[:, 1]], np.unique(cc[cells]))
    return np.concatenate([pts[piece], pts[joined]])


def _is_step(pts, idx, piece, cells, parent, others, inside, band) -> bool:
    """Whether a plane parallel to the face `parent` (normal, distance) is a step of the
    object (a face of its own) and not a fixture on that face or the face's own bend.
    `piece`: its largest piece's points, `cells`: that piece on the grid, `others`: the
    accepted faces it is not parallel to."""
    n, d = parent
    off = pts[piece] @ n - d
    offset = float(np.median(off))
    if abs(offset) < STEP_MIN_MM:
        return False  # the face itself (its noise, its bend)

    def on(plane) -> np.ndarray:
        g = np.zeros(inside.shape, bool)
        near = np.abs(pts @ plane[0] - plane[1]) < LABEL_BANDS * band
        g[idx[near, 0], idx[near, 1]] = True
        return g

    ring = cv2.dilate(cells.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) & ~cells
    # A step ends on the selection's outline or on another face (its riser, its top); a
    # fixture is surrounded by the face it sits on (and the smeared depth around it).
    opened = ~inside
    for o in others:
        opened = opened | on(o)
    if not ring.any() or float((ring & opened).sum()) / float(ring.sum()) < STEP_OPEN_FRAC:
        return False
    # a bend leaves the face smoothly: beside the face's own points it is hardly off it
    touch = cv2.dilate(on(parent).astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    beside = touch[idx[piece, 0], idx[piece, 1]]
    if beside.sum() >= 8 and abs(float(np.median(off[beside]))) < max(STEP_MIN_MM, STEP_JUMP_FRAC * abs(offset)):
        return False
    return True


def _square(n: np.ndarray, d: float, on: np.ndarray, down: np.ndarray | None) -> tuple[np.ndarray, float]:
    """The plane squared to gravity: a face within SQUARE_DEG of level is level, one
    within SQUARE_DEG of upright is upright (what is built is built square; a small
    face's free fit tilts by many degrees with its points' noise), at the median
    position of its points `on`. Others (a sloped face), and every face without
    gravity, stay as fitted."""
    if down is None or not len(on):
        return n, d
    c = float(n @ down)
    lim = np.radians(SQUARE_DEG)
    if abs(c) > np.cos(lim):
        m = down * np.sign(c)
    elif abs(c) < np.sin(lim):
        m = n - c * down
        m = m / max(float(np.linalg.norm(m)), 1e-9)
    else:
        return n, d
    dist = float(np.median(on @ m))
    return (-m, -dist) if dist < 0 else (m, dist)


def _level_fit(pts: np.ndarray, pool: np.ndarray, band: float, down: np.ndarray):
    """The level plane (its normal is gravity) with the most of the pool's points within
    `band`: (normal, distance), or None. One point is a hypothesis, so a small top is
    found among many other points (a free three-point fit rarely lands on it)."""
    if len(pool) < MIN_FACE_POINTS:
        return None
    hgt = np.sort(pts[pool] @ down)
    count = np.searchsorted(hgt, hgt + band, side="right") - np.searchsorted(hgt, hgt - band, side="left")
    k = int(np.argmax(count))
    if count[k] < MIN_FACE_POINTS:
        return None
    lo, hi = np.searchsorted(hgt, hgt[k] - band, side="left"), np.searchsorted(hgt, hgt[k] + band, side="right")
    dist = float(np.median(hgt[lo:hi]))
    return (-down, -dist) if dist < 0 else (down, dist)


def _fit_faces(pts, idx, band, rng, inside, down=None) -> list[tuple[np.ndarray, float, np.ndarray]]:
    """The object's faces as (normal, distance, inliers), largest first: a sequential
    RANSAC, then (with gravity) the level planes it left - the small tops."""
    state = {"pool": np.arange(len(pts))}
    faces = []

    def consider(n, d) -> bool:
        """Take the plane's points out of the pool; a face if it passes. False: no points left for it."""
        pool = state["pool"]
        # The face's points as they will be labelled (LABEL_BANDS bands): a small face in
        # poor depth (a ledge's top in the shade) has few points within one band, and
        # whether it was found then hung on the draw of the fit.
        near = np.abs(pts[pool] @ n - d) < LABEL_BANDS * band
        sn, sd = _square(n, d, pts[pool[near]], down)
        inl = pool[np.abs(pts[pool] @ sn - sd) < LABEL_BANDS * band]
        if len(inl) >= SQUARE_KEEP * near.sum():
            n, d = sn, sd
        else:  # the depth says it is not square (or bends it): the points know better
            inl = pool[near]
        if len(inl) < MIN_FACE_POINTS:
            state["pool"] = np.setdiff1d(pool, pool[near], assume_unique=True)
            return bool(near.sum() >= MIN_FACE_POINTS)
        state["pool"] = np.setdiff1d(pool, inl, assume_unique=True)
        piece, cells = _largest_piece(idx, inl, inside.shape)
        if len(piece) < MIN_FACE_POINTS:
            return True  # scattered points: a depth edge, noise
        angles = [np.degrees(np.arccos(min(1.0, abs(float(n @ f[0]))))) for f in faces]
        parallel = [k for k, a in enumerate(angles) if a < FACE_MIN_ANGLE_DEG]
        others = [f[:2] for k, f in enumerate(faces) if k not in parallel]
        size = _worktop_size(_with_shared_edges(pts, idx, piece, cells, (n, d), others, band, pool), n)
        if min(size) < MIN_FACE_MM or max(size) < MIN_FACE_LONG_MM:
            return True  # a sliver or a speck, not a face
        if int(cv2.erode(cells.astype(np.uint8), np.ones((3, 3), np.uint8)).sum()) < MIN_FACE_CORE:
            return True  # a rim one point wide: the selection spilling over the object's outline
        if parallel and not all(_is_step(pts, idx, piece, cells, faces[k][:2], others, inside, band)
                                for k in parallel):
            return True  # a fixture on a face, or the face's own bend; its points are labelled later
        faces.append((n, d, inl))
        return True

    for _ in range(MAX_ROUNDS):
        if len(faces) >= MAX_FACES:
            break
        fit = _ransac(pts, idx, state["pool"], band, rng)
        if fit is None or len(fit[2]) < MIN_FACE_POINTS or not consider(fit[0], fit[1]):
            break
    if down is not None:
        for _ in range(MAX_ROUNDS):
            if len(faces) >= MAX_FACES:
                break
            fit = _level_fit(pts, state["pool"], band, np.asarray(down, np.float64))
            if fit is None or not consider(*fit):
                break
    faces.sort(key=lambda f: -len(f[2]))
    return faces


def _all_round(beside: np.ndarray, piece: np.ndarray) -> bool:
    """Whether the cells `beside` a piece are on every side of it: left and right of its
    cells in their rows, above and below them in their columns (grid masks)."""
    gh, gw = piece.shape
    in_row, in_col = piece.any(1), piece.any(0)
    first_col, last_col = piece.argmax(1), gw - 1 - piece[:, ::-1].argmax(1)
    first_row, last_row = piece.argmax(0), gh - 1 - piece[::-1].argmax(0)
    rows, cols = np.nonzero(beside)
    across, along = in_row[rows], in_col[cols]
    return bool((across & (cols < first_col[rows])).any() and (across & (cols > last_col[rows])).any()
                and (along & (rows < first_row[cols])).any() and (along & (rows > last_row[cols])).any())


def _grid_labels(inside, ok, idx, pts, planes, band) -> np.ndarray:
    """Face index per grid cell (every cell, inside the selection or not).

    A point within LABEL_BANDS bands of exactly one face is that face's. A point that
    near two faces is on the line where their planes cross: at their shared edge, but
    also wherever one face's plane, extended, cuts through another face (a ledge's top
    at its height across the front) - it says nothing. A face's small pieces, and the
    pieces another face surrounds (a pipe's top at a ledge's height, in the middle of
    the front), are noise. Every cell left takes the label of the nearest labelled point.

    What surrounds a piece is what is beside it: the labelled points, and the points
    within reach of another face as well - those are on the edge that face shares with
    this one, and speak for it. Around a narrow face nearly every point is one of those
    (492 of the 519 around a pilaster's front on a real room): judged by the labelled
    few alone, the front was "surrounded" by whichever neighbour had 19 points to the
    other's 8, and was dropped. And a face surrounds a piece only from every side
    (`_all_round`): a face with one neighbour along one edge and nothing fitted along
    the other is beside that neighbour, not on it."""
    gh, gw = inside.shape
    res = np.stack([np.abs(pts @ n - d) for n, d in planes], 1)
    lab = res.argmin(1)
    near = res < LABEL_BANDS * band
    lab[near.sum(1) != 1] = -1
    grid = np.full((gh, gw), -1, np.int32)
    grid[idx[:, 0], idx[:, 1]] = lab
    reach = np.zeros((len(planes), gh, gw), bool)  # per face: the cells whose point is within reach of it
    reach[:, idx[:, 0], idx[:, 1]] = near.T
    k5 = np.ones((5, 5), np.uint8)
    for k in range(len(planes)):
        n_cc, cc, stats, _ = cv2.connectedComponentsWithStats((grid == k).astype(np.uint8), connectivity=8)
        if n_cc <= 1:
            continue
        sizes = stats[1:, cv2.CC_STAT_AREA]
        for c in range(1, n_cc):
            piece = cc == c
            if sizes[c - 1] < max(SPECK_MIN, SPECK_FRAC * sizes.max()):
                grid[piece] = -1
                continue
            ring = cv2.dilate(piece.astype(np.uint8), k5).astype(bool) & ~piece
            # each other face's points beside it: its own, and the unlabelled ones within its reach
            beside = [ring & ((grid == j) | ((grid < 0) & reach[j])) for j in range(len(planes)) if j != k]
            # of what is known around it (those, this face's own points, and the selection's outline)
            known_ring = int((np.any(beside, axis=0) | (ring & ((grid == k) | ~inside))).sum())
            most = max(beside, key=lambda b: int(b.sum()))
            if most.any() and int(most.sum()) >= ENCLOSED_FRAC * max(known_ring, 1) and _all_round(most, piece):
                grid[piece] = -1  # surrounded by one other face: a fixture on it
    known = grid >= 0
    if not known.any():
        return grid
    _, nearest = cv2.distanceTransformWithLabels((~known).astype(np.uint8), cv2.DIST_L2, 3,
                                                 labelType=cv2.DIST_LABEL_PIXEL)
    ys, xs = np.nonzero(known)
    lut = np.full(int(nearest.max()) + 1, -1, np.int32)
    lut[nearest[ys, xs]] = grid[ys, xs]
    return lut[nearest]


def _full_labels(grid: np.ndarray, stride: int, shape) -> np.ndarray:
    """The grid's labels at full resolution (each pixel takes its nearest grid cell)."""
    h, w = shape
    gh, gw = grid.shape
    iy = np.clip(np.rint(np.arange(h) / stride).astype(int), 0, gh - 1)
    ix = np.clip(np.rint(np.arange(w) / stride).astype(int), 0, gw - 1)
    return grid[np.ix_(iy, ix)]


def _edge_kind(a, b, pts_a, pts_b) -> str | None:
    """How faces a and b (normal, distance) meet, from which side of each other's plane
    they lie on (the camera is on the negative side). "convex": each behind the other's
    plane - a box's outside corner, where the ray's *last* plane is the visible one.
    "concave": each in front of the other's - an inside corner (a ledge's top against
    the wall behind it), where the *first* is. None: one in front, one behind (the nearer
    hides the farther: no shared edge), or parallel planes (they never meet)."""
    if abs(float(a[0] @ b[0])) > np.cos(np.radians(FACE_MIN_ANGLE_DEG)):
        return None
    sa = float(np.median(pts_a @ b[0] - b[1]))
    sb = float(np.median(pts_b @ a[0] - a[1]))
    if sa > 0 and sb > 0:
        return "convex"
    if sa < 0 and sb < 0:
        return "concave"
    return None


# sub-pixel samples of a seam pixel (a 4 x 4 grid)
_SUB = [((i + 0.5) / 4 - 0.5, (j + 0.5) / 4 - 0.5) for i in range(4) for j in range(4)]


def _seam_shares(labels: np.ndarray, planes, pairs, K: np.ndarray) -> list[np.ndarray]:
    """Each face's share of every pixel (float32, they add up to 1 where a face is).

    Away from the faces' edges it is the labels. Along the edge two faces share
    (`pairs`: (a, b, "convex" | "concave")) it is the line where their planes meet,
    anti-aliased: of the two planes the ray's last one is seen at a convex edge, its
    first at a concave one. Only within `SEAM_REACH_FRAC` of the photo from both that
    line and the labels' own boundary: farther along, the two faces are beside each
    other for another reason (one hides the other past the corner), and the line's
    rule would hand one face's pixels to the other."""
    f, cx, cy = K[0, 0], K[0, 2], K[1, 2]
    h, w = labels.shape
    reach = max(SEAM_REACH_MIN_PX, round(SEAM_REACH_FRAC * min(h, w)))
    kr = np.ones((2 * reach + 1,) * 2, np.uint8)
    own = [labels == k for k in range(len(planes))]
    grown = [cv2.dilate(o.astype(np.uint8), kr).astype(bool) for o in own]
    shares = [o.astype(np.float32) for o in own]
    exact = np.zeros(labels.shape, bool)  # pixels whose share comes from a seam line
    for a, b, kind in pairs:
        zone = (grown[a] & own[b]) | (grown[b] & own[a])
        if not zone.any():
            continue
        (na, da), (nb, db) = planes[a], planes[b]

        def a_wins(px, py):
            rx, ry = (px - cx) / f, (py - cy) / f
            ca = na[0] * rx + na[1] * ry + na[2]
            cb = nb[0] * rx + nb[1] * ry + nb[2]
            ok_a, ok_b = ca > 1e-9, cb > 1e-9
            ta = da / np.where(ok_a, ca, 1.0)
            tb = db / np.where(ok_b, cb, 1.0)
            return ok_a & (~ok_b | ((ta > tb) if kind == "convex" else (ta < tb)))

        # where the rule's answer changes is the planes' line: keep to its neighbourhood
        ys, xs = np.nonzero(zone)
        y0, y1 = max(0, ys.min() - reach), min(h, ys.max() + reach + 1)
        x0, x1 = max(0, xs.min() - reach), min(w, xs.max() + reach + 1)
        gy, gx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
        win = a_wins(gx, gy).astype(np.uint8)
        by_line = cv2.dilate(win, kr) != cv2.erode(win, kr)
        zone[y0:y1, x0:x1] &= by_line
        ys, xs = np.nonzero(zone)
        if not len(ys):
            continue
        centre = win[ys - y0, xs - x0].astype(bool)
        if float((centre == own[a][ys, xs]).mean()) < SEAM_AGREE:
            continue
        part = np.zeros(len(ys), np.float32)
        for ox, oy in _SUB:
            part += a_wins(xs + ox, ys + oy)
        part /= len(_SUB)
        both = shares[a][ys, xs] + shares[b][ys, xs]
        shares[a][ys, xs] = both * part
        shares[b][ys, xs] = both * (1.0 - part)
        exact[ys, xs] = True
    # Everywhere else the labels' own boundaries are the point grid's (stair-steps of a
    # few pixels): smoothed, and softened like any mask's edge.
    soft = [cv2.GaussianBlur(o.astype(np.float32), (0, 0), SEAM_SMOOTH_PX) for o in own]
    total = np.maximum(np.sum(soft, axis=0), 1e-6)
    inside = labels >= 0
    for k in range(len(planes)):
        shares[k] = np.where(exact | ~inside, shares[k], soft[k] / total)
    return shares


def is_level(normal: np.ndarray, down: np.ndarray | None) -> bool:
    """Whether a face is the object's top (level within TOP_DEG of gravity; without
    gravity, the camera's own vertical within 35 deg)."""
    n = np.asarray(normal, np.float64)
    if down is not None:
        return float(np.degrees(np.arccos(min(1.0, abs(float(n @ down)))))) < TOP_DEG
    return abs(float(n[1])) >= TOP_NY_NO_DOWN


def _roles(planes, areas, down) -> list[str]:
    """top: level; front: the largest of the rest; step: parallel to the front (a ledge,
    a recess); side: the others."""
    roles = ["top" if is_level(n, down) else "" for n, _ in planes]
    rest = [k for k, r in enumerate(roles) if not r]
    if rest:
        front = max(rest, key=lambda k: areas[k])
        for k in rest:
            if k == front:
                roles[k] = "front"
                continue
            ang = np.degrees(np.arccos(min(1.0, abs(float(planes[k][0] @ planes[front][0])))))
            roles[k] = "step" if ang < FACE_MIN_ANGLE_DEG else "side"
    return roles


def _straighten_hidden_edges(shares, own, hides, image_bgr: np.ndarray, lines, reach: int) -> list[np.ndarray]:
    """The faces' shares with the edge where one face hides another drawn straight.

    `hides`: (front, back) pairs of faces that touch without sharing an edge - a box's
    front ending before a ledge behind it, a pilaster before the wall. No two planes
    meet there, so that boundary is the depth grid's own: it wanders by a few pixels
    down the middle of the tiling. It is the front face's own edge in the photo, and
    the photo shows it: the front's outline is redrawn straight there
    (`straighten_alpha`: on the photo's line where there is one), and the face behind
    takes the rest, so the two still add up to what they did."""
    kr = np.ones((2 * reach + 1,) * 2, np.uint8)
    out = list(shares)
    for front, back in hides:
        zone = ((cv2.dilate(own[front].astype(np.uint8), kr).astype(bool) & own[back])
                | (cv2.dilate(own[back].astype(np.uint8), kr).astype(bool) & own[front]))
        if not zone.any():
            continue
        both = out[front] + out[back]
        redrawn = straighten_alpha(out[front], image_bgr, lines)
        new_front = np.where(zone, np.minimum(redrawn, both), out[front]).astype(np.float32)
        out[back] = np.where(zone, both - new_front, out[back]).astype(np.float32)
        out[front] = new_front
    return out


def split_faces(alpha: np.ndarray, geo: RoomGeometry, down: np.ndarray | None = None,
                usable: Callable[[np.ndarray, float, np.ndarray], bool] | None = None,
                image_bgr: np.ndarray | None = None, lines: np.ndarray | None = None) -> list[Face]:
    """The planar faces of the selected object, largest first; [] when the selection is
    one plane (or has too few points) - the caller then saves a single surface.

    `alpha`: the selection (float 0..1, photo size). `down`: gravity (camera frame), which
    says which face is the top; None: the camera's own vertical. `usable(normal, distance,
    mask)`: whether a face can be saved (a valid quad); a face that cannot is no face,
    and its pixels go to the faces that remain. `image_bgr` (the photo; `lines`: its
    straight edges if already found): with it the edge where one face hides another is
    drawn straight, on the photo's own line (`_straighten_hidden_edges`)."""
    alpha = np.clip(alpha.astype(np.float32), 0.0, 1.0)
    mask = alpha >= 0.5
    if not mask.any():
        return []
    inside, ok, idx, pts = _samples(alpha, geo)
    if len(pts) < 2 * MIN_FACE_POINTS:
        return []
    band = band_mm(pts[:, 2])
    down = None if down is None else np.asarray(down, np.float64) / max(float(np.linalg.norm(down)), 1e-9)
    fits = _fit_faces(pts, idx, band, np.random.default_rng(0), inside, down)
    planes = [(n, d) for n, d, _ in fits]
    h, w = alpha.shape
    K = intrinsics(geo.focal_px, w, h)
    support = alpha > 0
    while len(planes) >= 2:
        grid = _grid_labels(inside, ok, idx, pts, planes, band)
        labels = _full_labels(grid, geo.stride, (h, w))
        labels[~support] = -1
        own = [labels == k for k in range(len(planes))]
        if not all(o.any() for o in own):
            keep = [k for k, o in enumerate(own) if o.any()]
            planes = [planes[k] for k in keep]
            continue
        # the points each face labelled (for how its edges meet the others')
        lab_pts = grid[idx[:, 0], idx[:, 1]]
        convex = [set() for _ in planes]
        pairs = []
        hides = []  # (front, back): they touch, but share no edge
        rings = [cv2.dilate(o.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) for o in own]
        for a in range(len(planes)):
            for b in range(a + 1, len(planes)):
                pa, pb = pts[lab_pts == a], pts[lab_pts == b]
                if not (rings[a] & own[b]).any() or not len(pa) or not len(pb):
                    continue
                kind = _edge_kind(planes[a], planes[b], pa, pb)
                if kind is None:
                    # the one in front of the other's plane is the one whose edge is seen
                    a_front = (float(np.median(pa @ planes[b][0] - planes[b][1]))
                               < float(np.median(pb @ planes[a][0] - planes[a][1])))
                    hides.append((a, b) if a_front else (b, a))
                    continue
                pairs.append((a, b, kind))
                if kind == "convex":
                    convex[a].add(b)
                    convex[b].add(a)
        shares = _seam_shares(labels, planes, pairs, K)
        if image_bgr is not None and hides:
            reach = max(SEAM_REACH_MIN_PX, round(SEAM_REACH_FRAC * min(h, w)))
            shares = _straighten_hidden_edges(shares, own, hides, image_bgr, lines, reach)
        shares = [x * alpha for x in shares]
        if usable is not None:
            bad = [k for k in range(len(planes))
                   if not usable(np.asarray(planes[k][0]), float(planes[k][1]), shares[k] >= 0.5)]
            if bad:
                planes = [p for k, p in enumerate(planes) if k not in bad]
                continue
        areas = [float(s.sum()) for s in shares]
        roles = _roles(planes, areas, down)
        order = sorted(range(len(planes)), key=lambda k: -areas[k])
        rank = {k: r for r, k in enumerate(order)}
        return [Face(np.asarray(planes[k][0], np.float64), float(planes[k][1]),
                     shares[k].astype(np.float32), roles[k], {rank[j] for j in convex[k]})
                for k in order]
    return []
