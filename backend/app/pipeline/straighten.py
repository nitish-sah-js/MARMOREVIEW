"""Straight surface edges: where a surface's outline runs along something straight (a
cabinet base, a skirting, a counter's edge), the labels and GrabCut leave it wobbling by a
few pixels, which reads as a ragged cut in the render. Such stretches are redrawn as one
clean anti-aliased straight edge; curved outlines (a bucket, a chair leg) stay as they are.

For each outline of the surface (alpha >= 0.5, holes included):
- the outline is simplified (Douglas-Peucker, tolerance `tol`); an edge of that polygon at
  least `min_run` long whose outline points do not bend one way (a fitted parabola's
  sagitta under MAX_SAG_TOLS x tol: a wobble zig-zags around a line, an arc does not) is a
  straight run;
- each run's line is the photo's own straight edge if LSD finds one close to it and
  parallel (`geometry._line_segments`: the cabinet's real base line, not the labels'
  guess; kept SAFE_PX inside the surface), else a robust fit through the run's outline
  (which may not tile the scan's objects more than before: `forbid`);
- consecutive runs meet at their lines' intersection (sharp corners); the outline is
  redrawn as a polygon with the runs replaced by their lines, filled anti-aliased, and
  replaces the alpha only in a band around each run. Everywhere else the alpha is kept
  (soft seams, object cut-outs).

Applied at render time (compose, render): every surface, scanned or hand-made, old or
new, gets it; the stored alphas stay as computed. MARBLE_STRAIGHTEN=off disables it.
"""
from __future__ import annotations

import logging
import os

import cv2
import numpy as np

from .geometry import _line_segments

log = logging.getLogger("marble")

TOL_FRAC, MIN_TOL_PX = 0.012, 4.0  # an outline within this of a line is straight (its wobble)
MIN_RUN_FRAC, MIN_RUN_PX = 0.08, 40.0  # straight runs at least this long are redrawn
MAX_SAG_TOLS, MIN_SAG_PX = 0.6, 1.5  # ...unless they bend one way more than this (an arc)
SNAP_ANGLE_DEG = 4.0  # a photo line this parallel...
SNAP_DIST_TOLS = 1.5  # ...this close (x tol)...
SNAP_OVERLAP = 0.4  # ...and along this much of the run replaces the fitted line,
SNAP_COVER = 0.75  # if with its collinear pieces it runs along this much of the run
SAME_LINE_DEG, SAME_LINE_PX = 2.0, 2.0  # pieces this parallel and close are one line
SNAP_WINDOW, SNAP_MAX_DEV_PX = 0.15, 2.0  # ...and if no stretch of the outline strays from it
EDGE_PROBE_PX, EDGE_SAMPLES = 3.0, 40  # a snapped line is re-placed on the photo's edge (sub-pixel)
MERGE_TOLS = 1.3  # consecutive pieces within this x tol of one line are one run
COLLINEAR_MIN_RUNS, COLLINEAR_TOLS, COLLINEAR_REACH = 0.3, 0.5, 5  # see `_extend_collinear`
NOTCH_PROBE_PX, NOTCH_MAX_INSIDE = 3.0, 0.5  # see `_is_notch`
COLLINEAR_MIN_ON_PX = 3.0  # a point this close to a run's line is on it (at least)
CORNER_MIN_DEG = 10.0  # consecutive runs meet at their intersection if they turn this much
CORNER_PIECE_RUNS = 1.5  # a ragged piece up to this x min_run between two runs becomes their corner
BORDER_PX = 1  # runs along the photo's border are left alone
SHIFT = 4  # sub-pixel bits of the polygon fill
SUPERSAMPLE = 4  # edges are anti-aliased by filling at this resolution and averaging
BAND_PAD_PX = 2  # the redrawn band reaches this far past the old and new edge
SAFE_PX = 1.0  # an edge on a line of the photo stays this far inside the surface
MIN_ISLAND_PX, MIN_ISLAND_FRAC = 64, 0.0002  # smaller islands left in the bands are dropped
INSIDE_PROBE_PX = 4  # which side of a run is the surface: probed this far off it


def enabled() -> bool:
    return os.environ.get("MARBLE_STRAIGHTEN", "on").strip().lower() not in ("off", "0", "false", "no")


def photo_lines(image_bgr: np.ndarray) -> np.ndarray:
    """The photo's straight edges (N, 4: x1, y1, x2, y2), as the runs snap to them."""
    return _line_segments(image_bgr)


def straighten_alpha(alpha: np.ndarray, image_bgr: np.ndarray, lines: np.ndarray | None = None,
                     forbid: np.ndarray | None = None) -> np.ndarray:
    """`alpha` (float 0..1) with its straight-ish edges redrawn straight (see the module doc).
    `lines`: the photo's segments if already found (`photo_lines`), else found here.
    `forbid` (bool): pixels a fitted edge must not tile more than before (the scan's
    objects); an edge on a line of the photo follows that line, SAFE_PX inside it."""
    if not enabled():
        return alpha
    mask = (alpha >= 0.5).astype(np.uint8)
    if not mask.any():
        return alpha
    h, w = mask.shape
    short = min(h, w)
    tol = max(MIN_TOL_PX, TOL_FRAC * short)
    min_run = max(MIN_RUN_PX, MIN_RUN_FRAC * short)
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hierarchy is None:
        return alpha

    polys, holes, runs = [], [], []
    gray = None
    for k, c in enumerate(contours):
        pts = c[:, 0, :].astype(np.float64)
        poly, found = _redraw(pts, tol, min_run, mask)
        if found:
            if lines is None:
                lines = photo_lines(image_bgr)
            if gray is None:
                gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
            poly, found = _redraw(pts, tol, min_run, mask, lines, gray)
        is_hole = hierarchy[0][k][3] >= 0
        (holes if is_hole else polys).append(poly)
        runs.extend(found)
    if not runs:
        return alpha

    out = alpha.astype(np.float32).copy()
    kernel = np.ones((2 * BAND_PAD_PX + 1,) * 2, np.uint8)
    bands = {}
    for snapped in (True, False):  # where the redrawn polygon replaces the alpha
        band = np.zeros((h, w), np.uint8)
        cv2.fillPoly(band, [np.round(r).astype(np.int32) for r, sn in runs if sn == snapped and len(r) >= 3], 1)
        bands[snapped] = cv2.dilate(band, kernel).astype(bool)
    band = bands[True] | bands[False]
    if not band.any():
        return alpha
    ys, xs = np.nonzero(band)
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    cov = _coverage(polys, holes, box)
    x0, y0, x1, y1 = box
    sub = band[y0:y1, x0:x1]
    out[y0:y1, x0:x1][sub] = cov[sub]
    if forbid is not None:  # a fitted edge has no evidence to tile objects: never more than before
        guard = bands[False] & ~bands[True] & forbid
        out[guard] = np.minimum(out[guard], alpha[guard])
    # Specks a straight line cut off a corner go: small pieces that were part of a larger
    # piece before, or not there at all (small pieces of their own, a gap between furniture,
    # stay).
    n, lab, stats, _ = cv2.connectedComponentsWithStats((out >= 0.5).astype(np.uint8), connectivity=8)
    if n > 2:
        min_px = max(MIN_ISLAND_PX, MIN_ISLAND_FRAC * h * w)
        _, before, bstats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for i in range(1, n):
            if stats[i, cv2.CC_STAT_AREA] >= min_px:
                continue
            piece = lab == i
            src = before[piece]
            src = src[src > 0]
            if not len(src) or bstats[np.bincount(src).argmax(), cv2.CC_STAT_AREA] > 2 * stats[i, cv2.CC_STAT_AREA]:
                out[cv2.dilate(piece.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)] = 0.0
    return out


def _coverage(polys, holes, box) -> np.ndarray:
    """Exact-ish area coverage (float 0..1) of the polygons minus the holes, for the pixels of
    `box` (x0, y0, x1, y1): filled at SUPERSAMPLE x and averaged. Polygon coordinates are
    pixel centres (pixel i spans i - 0.5 .. i + 0.5)."""
    x0, y0, x1, y1 = box
    k = SUPERSAMPLE
    big = np.zeros(((y1 - y0) * k, (x1 - x0) * k), np.uint8)
    scale = 1 << SHIFT

    def tr(poly):
        q = (poly - [x0, y0] + 0.5) * k - 0.5
        return np.round(q * scale).astype(np.int32)

    cv2.fillPoly(big, [tr(p) for p in polys], 255, cv2.LINE_8, SHIFT)
    if holes:
        cv2.fillPoly(big, [tr(p) for p in holes], 0, cv2.LINE_8, SHIFT)
    return cv2.resize(big, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0


def _redraw(pts: np.ndarray, tol: float, min_run: float, mask: np.ndarray, lines: np.ndarray | None = None,
            gray: np.ndarray | None = None):
    """One outline (contour points, in order) as a polygon with its straight runs replaced
    by lines, and the bands (polygons) where it changed. Without `lines` only finds out
    whether there are runs (the photo's lines are only looked for then)."""
    n = len(pts)
    if n < 8:
        return pts, []
    approx = cv2.approxPolyDP(pts.astype(np.float32).reshape(-1, 1, 2), tol, True)[:, 0, :]
    idx = _vertex_indices(pts, approx)
    if len(idx) < 2:
        return pts, []
    # Consecutive polygon edges that together still follow one line (a wobble as large as
    # `tol` breaks a straight edge into pieces) are merged into one run.
    spans = []
    for a, b in zip(idx, idx[1:] + idx[:1]):
        if spans and _straight(_take(pts, spans[-1][0], b), tol):
            spans[-1] = (spans[-1][0], b)
        else:
            spans.append((a, b))
    if len(spans) > 1 and _straight(_take(pts, spans[-1][0], spans[0][1]), tol):
        spans[0] = (spans[-1][0], spans[0][1])  # the outline's start is no corner
        spans.pop()
    edges = []  # (i, j, line or None): contour indices i -> j (cyclic)
    for a, b in spans:
        seg = _take(pts, a, b)
        line = _run_line(seg, tol, min_run, mask, lines, gray) if len(seg) >= 2 else None
        edges.append((a, b, line))
    if not any(e[2] is not None for e in edges):
        return pts, []
    if lines is None:
        return pts, [(np.zeros((0, 2)), False)]
    edges = _extend_collinear(pts, edges, tol, min_run, mask)

    # Endpoints of each run on its line; consecutive runs meet at their intersection.
    ends = {}
    for k, (a, b, line) in enumerate(edges):
        if line is None:
            continue
        p, d, _ = line
        ends[k] = [_project(pts[a], p, d), _project(pts[b], p, d)]
    m = len(edges)
    absorbed = set()  # short ragged pieces between two runs that meet there: a corner
    for k in range(m):
        mid, nk = (k + 1) % m, (k + 2) % m
        if k in ends and mid not in ends and nk in ends and len({k, mid, nk}) == 3:
            piece = _take(pts, edges[mid][0], edges[mid][1])
            if np.linalg.norm(piece[-1] - piece[0]) > CORNER_PIECE_RUNS * min_run:
                continue
            (p1, d1, _), (p2, d2, _) = edges[k][2], edges[nk][2]
            turn = np.degrees(np.arccos(np.clip(abs(d1 @ d2), 0, 1)))
            x = _intersect(p1, d1, p2, d2) if turn >= CORNER_MIN_DEG else None
            if x is not None and np.linalg.norm(piece - x, axis=1).min() <= 2 * tol:
                ends[k][1] = x
                ends[nk][0] = x
                absorbed.add(mid)
    for k in range(m):
        nk = (k + 1) % m
        if k in ends and nk in ends and nk != k:
            (p1, d1, _), (p2, d2, _) = edges[k][2], edges[nk][2]
            turn = np.degrees(np.arccos(np.clip(abs(d1 @ d2), 0, 1)))
            if turn >= CORNER_MIN_DEG:
                x = _intersect(p1, d1, p2, d2)
                if x is not None and np.linalg.norm(x - pts[edges[k][1]]) < 3 * tol:
                    ends[k][1] = x
                    ends[nk][0] = x

    out, runs = [], []
    for k, (a, b, line) in enumerate(edges):
        if k in absorbed:  # replaced by the corner; its pixels are redrawn too
            piece = _take(pts, a, b)
            # piece to corner: a corner has no evidence of its own, it stays guarded
            runs.append((np.vstack([piece, ends[(k + 1) % m][0][None]]), False))
            continue
        if line is None:
            out.extend(_take(pts, a, b)[:-1])
            continue
        s, e = ends[k]
        out.extend([s, e])
        seg = _take(pts, a, b)
        p, d, snapped = line
        normal = np.array([-d[1], d[0]])
        half = (float(np.abs((seg - p) @ normal).max()) if len(seg) else tol) + BAND_PAD_PX
        rect = np.array([s + normal * half, e + normal * half, e - normal * half, s - normal * half])
        runs.append((rect, snapped))
    return np.array(out, np.float64), runs


def _extend_collinear(pts: np.ndarray, edges: list, tol: float, min_run: float, mask: np.ndarray) -> list:
    """Short pieces on the line of a run beyond a notch take that run's line: an edge
    interrupted by a notch (a cup on the floor in front of a cabinet base) is one line on
    both sides of it, though one side alone is shorter than `min_run`.

    For a piece without a line, the runs up to COLLINEAR_REACH edges away are tried, the
    nearest first. The part of the piece that lies on the run's line (within tol, centred:
    median offset under COLLINEAR_TOLS x tol), counted from the end facing the run, takes the
    line if it is at least COLLINEAR_MIN_RUNS x min_run long, runs the same way as the run (the far side of a
    thin strip runs the other way) and the gap between them is a notch (`_is_notch`); the
    rest of the piece (where it turns into a corner) keeps its outline."""
    out = []
    m = len(edges)
    for k, (a, b, line) in enumerate(edges):
        if line is not None:
            out.append((a, b, line))
            continue
        seg = _take(pts, a, b)
        split = None
        for step in range(1, COLLINEAR_REACH + 1):
            for j, facing_start in (((k - step) % m, True), ((k + step) % m, False)):
                run = edges[j]
                if j == k or run[2] is None:
                    continue
                p, d, _ = run[2]
                rseg = _take(pts, run[0], run[1])
                if ((seg[-1] - seg[0]) @ d) * ((rseg[-1] - rseg[0]) @ d) <= 0:
                    continue  # runs the other way: the far side of a strip
                n = np.array([-d[1], d[0]])
                r = (seg - p) @ n
                on = np.abs(r) <= max(COLLINEAR_MIN_ON_PX, COLLINEAR_TOLS * tol)  # on the line
                # the on-line part, from the end facing the run
                order = on if facing_start else on[::-1]
                count = int(np.argmin(order)) if not order.all() else len(order)
                if count < 2:
                    continue
                part = seg[:count] if facing_start else seg[len(seg) - count:]
                if np.linalg.norm(part[-1] - part[0]) < COLLINEAR_MIN_RUNS * min_run:
                    continue
                rp = r[:count] if facing_start else r[len(seg) - count:]
                if abs(float(np.median(rp))) > COLLINEAR_TOLS * tol:
                    continue  # beside the line, not on it
                if _is_notch(part, rseg, p, d, n, mask):
                    split = (count, facing_start, run[2])
                    break
            if split:
                break
        if not split:
            out.append((a, b, None))
            continue
        count, facing_start, found = split
        n_pts = len(pts)
        if count >= len(seg):
            out.append((a, b, found))
        elif facing_start:
            c = (a + count - 1) % n_pts
            out.extend([(a, c, found), (c, b, None)])
        else:
            c = (b - count + 1) % n_pts
            out.extend([(a, c, None), (c, b, found)])
    return out


def _is_notch(seg: np.ndarray, rseg: np.ndarray, p: np.ndarray, d: np.ndarray, n: np.ndarray,
              mask: np.ndarray) -> bool:
    """Whether the stretch of the line between a run and a piece beyond it is a bite out of
    the surface: the pieces do not overlap along the line, and just inside the line across
    the gap at most NOTCH_MAX_INSIDE of the samples are the surface."""
    st, rt = (seg - p) @ d, (rseg - p) @ d
    if st.min() > rt.max():
        lo, hi = rt.max(), st.min()
    elif st.max() < rt.min():
        lo, hi = st.max(), rt.min()
    else:
        return False
    if hi - lo < 2:
        return False
    inside = _inside_sign(rseg, n, mask)
    h, w = mask.shape
    ts = np.linspace(lo, hi, max(8, int(hi - lo) // 2))
    q = np.round(p + np.outer(ts, d) + inside * n * NOTCH_PROBE_PX).astype(int)
    ok = (q[:, 0] >= 0) & (q[:, 0] < w) & (q[:, 1] >= 0) & (q[:, 1] < h)
    if not ok.any():
        return False
    return float(mask[q[ok, 1], q[ok, 0]].mean()) <= NOTCH_MAX_INSIDE


def _vertex_indices(pts: np.ndarray, approx: np.ndarray) -> list[int]:
    """Indices of the simplified polygon's vertices among the contour points, in order."""
    out, start = [], 0
    n = len(pts)
    for v in approx:
        hits = np.nonzero((pts[:, 0] == v[0]) & (pts[:, 1] == v[1]))[0]
        if not len(hits):
            continue
        after = hits[hits >= start]
        i = int(after[0]) if len(after) else int(hits[0])
        if out and i == out[-1]:
            continue
        out.append(i)
        start = i
    return out if len(out) < n else out


def _straight(seg: np.ndarray, tol: float) -> bool:
    """Whether outline points stay within MERGE_TOLS x tol of one line (a robust fit).
    Whether they bend one way is judged on the whole run (`_run_line`): a short piece of a
    wobble looks like an arc."""
    if len(seg) < 3:
        return True
    vx, vy, x0, y0 = cv2.fitLine(seg.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    d, p = np.array([vx, vy], np.float64), np.array([x0, y0], np.float64)
    r = (seg - p) @ np.array([-d[1], d[0]])
    return bool(np.abs(r).max() <= MERGE_TOLS * tol)


def _take(pts: np.ndarray, a: int, b: int) -> np.ndarray:
    """Contour points a..b inclusive, wrapping around."""
    if b >= a:
        return pts[a:b + 1]
    return np.vstack([pts[a:], pts[:b + 1]])


def _run_line(seg: np.ndarray, tol: float, min_run: float, mask: np.ndarray, lines, gray=None):
    """(point, unit direction, snapped to the photo) of the straight line a run of outline
    points follows, or None if the run is short, bent one way, or along the photo's border."""
    p0, p1 = seg[0], seg[-1]
    length = float(np.linalg.norm(p1 - p0))
    if length < min_run:
        return None
    h, w = mask.shape
    on_border = ((seg[:, 0] <= BORDER_PX) | (seg[:, 0] >= w - 1 - BORDER_PX)
                 | (seg[:, 1] <= BORDER_PX) | (seg[:, 1] >= h - 1 - BORDER_PX))
    if on_border.mean() > 0.5:
        return None
    vx, vy, x0, y0 = cv2.fitLine(seg.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    d = np.array([vx, vy], np.float64)
    d /= np.linalg.norm(d)
    p = np.array([x0, y0], np.float64)
    t = (seg - p) @ d
    r = (seg - p) @ np.array([-d[1], d[0]])
    if len(seg) >= 5:
        a = np.polyfit(t, r, 2)[0]
        if abs(a) * (length / 2) ** 2 > max(MIN_SAG_PX, MAX_SAG_TOLS * tol):
            return None  # an arc, not a wobbly line
    if lines is None:
        return p, d, False
    normal = np.array([-d[1], d[0]])
    inside = _inside_sign(seg, normal, mask)
    snapped = _snap(p, d, t.min(), t.max(), tol, lines, seg)
    if snapped is not None:  # the photo's edge, kept SAFE_PX inside the surface
        sp, sd = snapped
        sp = _on_edge(gray, sp, sd, t.min(), t.max(), p, d) if gray is not None else sp
        sn = np.array([-sd[1], sd[0]])
        sn = sn if sn @ normal >= 0 else -sn
        return sp + inside * sn * SAFE_PX, sd, True
    # Through the outline's pixel centres: the fill counts pixels on the polygon as inside.
    return p, d, False


def _inside_sign(seg: np.ndarray, normal: np.ndarray, mask: np.ndarray) -> float:
    """+1 if the surface lies on the normal's side of the run, else -1 (sampled a few px to
    either side along the run: outlines and holes run in opposite directions)."""
    h, w = mask.shape
    sample = seg[np.linspace(0, len(seg) - 1, min(len(seg), 15)).astype(int)]
    votes = 0
    for side in (1, -1):
        q = np.round(sample + side * INSIDE_PROBE_PX * normal).astype(int)
        q[:, 0] = np.clip(q[:, 0], 0, w - 1)
        q[:, 1] = np.clip(q[:, 1], 0, h - 1)
        votes += side * int(mask[q[:, 1], q[:, 0]].sum())
    return 1.0 if votes >= 0 else -1.0


def _snap(p: np.ndarray, d: np.ndarray, t0: float, t1: float, tol: float, lines: np.ndarray,
          seg: np.ndarray | None = None):
    """The photo's line closest to the run (parallel, near, overlapping it), if any."""
    if lines is None or not len(lines):
        return None
    a, b = lines[:, :2], lines[:, 2:]
    ld = b - a
    ll = np.linalg.norm(ld, axis=1)
    ok = ll > 1e-6
    a, b, ld, ll = a[ok], b[ok], ld[ok], ll[ok]
    ld = ld / ll[:, None]
    cos = np.abs(ld @ d)
    parallel = cos >= np.cos(np.radians(SNAP_ANGLE_DEG))
    mid = p + d * (t0 + t1) / 2
    ln = np.stack([-ld[:, 1], ld[:, 0]], 1)
    dist = np.abs(((mid - a) * ln).sum(1))
    near = dist <= SNAP_DIST_TOLS * tol
    ta, tb = (a - p) @ d, (b - p) @ d
    lo, hi = np.maximum(np.minimum(ta, tb), t0), np.minimum(np.maximum(ta, tb), t1)
    overlap = np.clip(hi - lo, 0, None) / max(t1 - t0, 1e-6)
    good = parallel & near & (overlap >= SNAP_OVERLAP)
    if not good.any():
        return None
    k = int(np.argmin(np.where(good, dist, np.inf)))
    dk = ld[k] if ld[k] @ d >= 0 else -ld[k]
    # The line must run along most of the run (with its collinear pieces: LSD splits long
    # edges): an edge that bends (a box's top corner) is two lines, and either one extended
    # past the bend would cut into the object.
    nk = np.array([-dk[1], dk[0]])
    same = parallel & (np.abs((ld @ dk)) >= np.cos(np.radians(SAME_LINE_DEG)))
    same &= np.abs(((a + b) / 2 - a[k]) @ nk) <= SAME_LINE_PX
    spans = sorted((float(x), float(y)) for x, y, ok in zip(lo, hi, same) if ok and y > x)
    covered, end = 0.0, t0
    for x, y in spans:
        x = max(x, end)
        if y > x:
            covered += y - x
            end = y
    if covered < SNAP_COVER * max(t1 - t0, 1e-6):
        return None
    # The outline must zig-zag around the line, not bulge away from it: labels wobbling around
    # a real edge do the former; an outline following an edge that bends (two box edges
    # meeting at a corner, which LSD's coarse pass may see as one line) the latter.
    if seg is not None and len(seg) >= 5:
        # Over any stretch of the run (SNAP_WINDOW of it) the outline's mean offset from the
        # line stays within SNAP_MAX_DEV_PX of its typical offset: a wobble averages out, a
        # step or bulge (part of the run following another edge) does not. A constant offset
        # (labels drawn a few px off the real edge) is fine.
        rt, rr = (seg - a[k]) @ dk, (seg - a[k]) @ nk
        rr = rr[np.argsort(rt)]
        win = max(5, int(SNAP_WINDOW * len(rr)))
        if len(rr) > win:
            smooth = np.convolve(rr, np.ones(win) / win, mode="valid")
            if np.abs(smooth - np.median(rr)).max() > SNAP_MAX_DEV_PX:
                return None
    return a[k].astype(np.float64), dk.astype(np.float64)


def _on_edge(gray: np.ndarray, sp: np.ndarray, sd: np.ndarray, t0: float, t1: float,
             p: np.ndarray, d: np.ndarray) -> np.ndarray:
    """The snapped line moved across itself onto the photo's edge, sub-pixel: at EDGE_SAMPLES
    points along the run, the offset (within EDGE_PROBE_PX) of the steepest intensity step
    across the line; the median offset is applied. LSD's segments (found at a coarser scale
    too) can sit a pixel off the edge."""
    n = np.array([-sd[1], sd[0]])
    ts = np.linspace(t0, t1, EDGE_SAMPLES)
    base = np.array([_project(p + d * t, sp, sd) for t in ts])
    offs = np.arange(-EDGE_PROBE_PX, EDGE_PROBE_PX + 0.01, 0.25, dtype=np.float32)
    xs = (base[:, 0:1] + n[0] * offs[None]).astype(np.float32)
    ys = (base[:, 1:2] + n[1] * offs[None]).astype(np.float32)
    prof = cv2.remap(gray, xs, ys, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    grad = np.abs(np.diff(prof, axis=1))
    best = offs[:-1][grad.argmax(1)] + 0.125
    strong = grad.max(1) > max(4.0, 0.3 * float(grad.max()))
    if strong.sum() < 0.5 * len(best):
        return sp
    return sp + n * float(np.median(best[strong]))


def _project(x: np.ndarray, p: np.ndarray, d: np.ndarray) -> np.ndarray:
    return p + d * float((x - p) @ d)


def _intersect(p1, d1, p2, d2) -> np.ndarray | None:
    m = np.array([d1, -d2]).T
    if abs(np.linalg.det(m)) < 1e-9:
        return None
    s = np.linalg.solve(m, p2 - p1)
    return p1 + d1 * s[0]
