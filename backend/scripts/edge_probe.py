"""The straight-edge probe (plan stage 5.3b): of the outline that wobbles in the room view
today, how much lies where a repair is allowed, and what made the rest. Read-only.

Every benchmark room is scanned in memory exactly as `scripts/benchmark.py --run` scans it
(the label model's own codes kept), and every outline the room view draws is measured: the
floor, every plain wall, every countertop's top (as `render_worktop` straightens it).

1. The outline is cut into stretches that "should be straight": Douglas-Peucker pieces at
   REACH_TOLS x the straightener's tolerance (`straighten.TOL_FRAC`, the plan's
   `SEAM_REACH`), consecutive pieces merged while they stay that close to one line, at
   least the straightener's `min_run` long, and not bent one way (the straightener's own
   arc test, at today's tolerance). The photo's border, a worktop's front edge and the
   holes in a worktop (its sink) are left out. Each stretch is measured on a line of
   samples 1 px apart (trimmed by one tolerance at each end, the corner's reach): where the
   drawn alpha crosses 0.5 along the line's normal, sub-pixel. Its wobble is the crossing's
   distance from the best straight line through it (a Huber fit; max and rms, px). A
   sample within ON_SEAM_PX of the line where its own plane meets the found surface across
   (the scan's planes or the upright refits) is on a straight line and does not wobble: a
   floor's edge that runs along two walls is two straight seams, not one wobbly edge. The
   wobbling length at a threshold is the samples further than that from their line (1 px
   of outline each); `_stretch` tables count every sample of a stretch that strays that far
   anywhere. The outline is the one the room view shows: each surface's alpha with every
   surface laid after it (`drawing.render_key`) taken off, so a wall's underlap under its
   neighbour is not measured.
2. What is across, per sample: walking outward from the drawn edge, past this surface's own
   scan alpha and past the strip the depth gate removed (a pixel some surface had before
   the gate and none has after it), the first of the next BRIDGE_PX + 1 pixels that is
   another found surface (scan alpha >= 0.5; the ceiling counts) or an object (the scan's
   final OBJECT label, for a floor or a wall also COUNTERTOP, with its margin:
   `drawing.not_this_surface`) decides; else the first pixel past the strip is an
   `opening` (its depth point lies more than GATE_CLEAR x GATE_TOL_FRAC of the plane's
   distance behind this surface's plane, and it is no object), an `unowned` label (floor,
   wall or ceiling that no surface owns), `unknown` (no depth point there) or a `thing`
   (none of these: on or in front of the plane, no object label). The `surface` row is
   also given by the kinds that meet (`surface_pairs`): plan 5.3b leaves the seam of two
   walls to `level.corner_seams`, so the share is given with and without it.
3. Which step made the wobble, per sample: the same crossing is found on the outline after
   every step (the label model's codes; the scan's final labels: relabelling and object
   refinement; the planes' ownership with no cut and no gate; with the cut around objects;
   the scan's alpha, gated; straightened; the seams: for walls the corner seams, and for
   every surface the ones laid over it), each measured from
   its own best line over the stretch (a step that only moves or turns the line adds no
   wobble; no crossing within the reach counts as no wobble yet). The sample's final
   deviation is the sum of what each step changed; the step that pushed it furthest the
   way it ends up made it. A sample within ON_LINE_PX of the line takes the stretch's
   most common step.
4. The strip the depth gate removed, in px, where the other side is a found surface.
5. Where the other side is a found surface with a plane: the distance of the scan's seam
   (and the drawn one, and where a person drew the edge the truth's) from the line where
   the scan's own planes meet, and from the line the upright refits meet
   (`level.wall_planes`, the floor refitted as `geometry_cache.room_down` does).

    cd backend
    .venv/Scripts/python scripts/edge_probe.py --split tuning --out storage/diag/edge-probe
    .venv/Scripts/python scripts/edge_probe.py --rooms 0994311656544cae --out storage/diag/edge-probe-holdout

Writes only into --out: `edge-probe.json` (every number) and per room two overlays,
`<room>-across.png` (the drawn outline coloured by what is across it, the wobbling samples
thick, the planes' lines drawn) and `<room>-steps.png` (the wobbling samples coloured by
the step that made them).
Loads the label model and SAM: take the GPU lock first (CLAUDE.md's 6 GB note).
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.pipeline import coverage, straighten  # noqa: E402
from app.pipeline.depth import RoomGeometry  # noqa: E402
from app.pipeline.geometry import intrinsics  # noqa: E402
from app.pipeline.labels import CEILING, COUNTERTOP, FLOOR, OBJECT, WALL  # noqa: E402
from app.services.drawing import not_this_surface  # noqa: E402

REACH_TOLS = 3.0  # the plan's SEAM_REACH: a stretch stays within this x tol of one line
THRESHOLDS = (1.0, 3.0)  # a stretch wobbles when it strays more than this from its line (px)
PRIMARY = 3.0  # the threshold the first table is given at
PROFILE_STEP = 0.25  # px between samples along a normal
ON_LINE_PX = 0.5  # a sample this near its stretch's line takes the stretch's most common step
ON_SEAM_PX = 1.0  # a sample this near its seam's planes' line is on a straight line
HUBER_PX, HUBER_ITERS = 1.0, 6  # the stretch's line: a Huber fit at this scale
BRIDGE_PX = 2  # past the strip, another surface or an object this near decides
HAIRLINE_PX = 3  # a bare pixel this near, then another drawn surface: a hairline
BORDER_PX = 2  # outline pixels this near the photo's border are not measured
FRONT_PX = 3  # a worktop's outline this near its front edge or its faces is not measured
MIN_FOUND = 0.8  # a stretch whose drawn crossing is found on fewer samples is not measured
CLEAR_FRAC = coverage.GATE_CLEAR * coverage.GATE_TOL_FRAC  # "clearly behind" (the gate's own)
CODE = {"floor": FLOOR, "wall": WALL, "countertop": COUNTERTOP}
ACROSS = ("surface", "opening", "object", "unowned", "unknown", "thing")
REPAIRABLE = ("surface", "opening")
STEPS = ("label", "relabel", "planes", "cut", "gate", "straighten", "seams")
STEP_NAMES = {"label": "the label model", "relabel": "relabelling + object refinement",
              "planes": "the planes' ownership", "cut": "the cut around objects", "gate": "the depth gate",
              "straighten": "the straightener", "seams": "the walls' corner seams and the surfaces laid over it"}
MEASURED = ("floor", "wall", "countertop")
SWITCHES_UNSET = ("MARBLE_FLOOR_RECLAIM", "MARBLE_WALL_MERGE_GUARD", "MARBLE_BENT_WALL_MERGE", "MARBLE_WALL_TOPS",
            "MARBLE_SEAM_ENDS")
COLOURS = {"surface": (80, 220, 80), "opening": (255, 200, 0), "object": (60, 60, 255), "unowned": (255, 0, 255),
           "unknown": (160, 160, 160), "thing": (0, 200, 255)}  # BGR
STEP_COLOURS = {"label": (60, 60, 255), "relabel": (255, 0, 255), "planes": (255, 200, 0), "cut": (0, 140, 255),
                "gate": (0, 220, 220), "straighten": (80, 220, 80), "seams": (255, 255, 255)}

Plane3 = tuple[np.ndarray, float]  # (unit normal, distance) in the depth model's mm: normal @ X == distance


@dataclass
class Surf:
    """One outline the room view draws, and the same outline after every step."""
    id: str
    kind: str  # floor | wall | countertop
    drawn: np.ndarray  # the alpha the room view draws
    scan: np.ndarray  # the scan's alpha
    stages: list[tuple[str, np.ndarray]]  # (step, alpha after it) in pipeline order; the last is `drawn`
    plane: Plane3 | None = None
    exclude: np.ndarray | None = None  # outline pixels not measured (a worktop's front)
    holes: bool = True  # a worktop's holes (its sink) are not measured


@dataclass
class ProbeRoom:
    id: str
    labels: np.ndarray  # the scan's final labels
    surfaces: dict[str, Surf]  # the measured outlines
    found: dict[str, tuple[str, np.ndarray]]  # every found surface: kind, scan alpha (the ceiling too)
    pregate: np.ndarray  # the largest alpha any surface had before the depth gate
    drawn_total: np.ndarray  # every drawn alpha added up
    geo: RoomGeometry | None
    focal: float
    planes: dict[str, Plane3] = field(default_factory=dict)  # the scan's own, by found surface id
    uprights: dict[str, Plane3] = field(default_factory=dict)  # the room view's upright refits
    truth: dict[str, np.ndarray] | None = None  # per kind, the benchmark's truth
    person: dict[str, np.ndarray] | None = None  # per kind, where a person drew it


def tolerances(shape) -> tuple[float, float]:
    """The straightener's own tolerance and minimum run for a photo of this size."""
    short = min(shape[:2])
    return (max(straighten.MIN_TOL_PX, straighten.TOL_FRAC * short),
            max(straighten.MIN_RUN_PX, straighten.MIN_RUN_FRAC * short))


# ------------------------------------------------------------------ the stretches

def _length(pts: np.ndarray) -> float:
    return float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()) if len(pts) > 1 else 0.0


def _fit(seg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    vx, vy, x0, y0 = cv2.fitLine(seg.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    d = np.array([vx, vy], np.float64)
    return np.array([x0, y0], np.float64), d / np.linalg.norm(d)


def _within(seg: np.ndarray, reach: float) -> bool:
    if len(seg) < 3:
        return True
    p, d = _fit(seg)
    return bool(np.abs((seg - p) @ np.array([-d[1], d[0]])).max() <= reach)


def _runs(good: np.ndarray) -> list[np.ndarray]:
    """Index runs of the cyclic `good` mask (the whole cycle when nothing is bad)."""
    n = len(good)
    if good.all():
        return [np.arange(n)]
    start = int(np.argmin(good))  # a bad index: no run wraps past it
    order = (np.arange(n) + start) % n
    out, cur = [], []
    for i in order:
        if good[i]:
            cur.append(i)
        elif cur:
            out.append(np.array(cur))
            cur = []
    if cur:
        out.append(np.array(cur))
    return out


def _spans(seg: np.ndarray, reach: float, closed: bool) -> list[np.ndarray]:
    """Pieces of the polyline that stay within `reach` of one line (Douglas-Peucker, then
    consecutive pieces merged while they still do)."""
    approx = cv2.approxPolyDP(seg.astype(np.float32).reshape(-1, 1, 2), reach, closed)[:, 0, :]
    idx, start = [], 0
    for v in approx:
        hits = np.nonzero((seg[:, 0] == v[0]) & (seg[:, 1] == v[1]))[0]
        hits = hits[hits >= start]
        if len(hits) and (not idx or hits[0] != idx[-1]):
            idx.append(int(hits[0]))
            start = int(hits[0])
    if not closed:
        if not idx or idx[0] != 0:
            idx.insert(0, 0)
        if idx[-1] != len(seg) - 1:
            idx.append(len(seg) - 1)
    n = len(seg)

    def take(a, b):
        return seg[a:b + 1] if b >= a else np.vstack([seg[a:], seg[:b + 1]])

    pairs = list(zip(idx, idx[1:] + (idx[:1] if closed else [])))
    spans: list[tuple[int, int]] = []
    for a, b in pairs:
        if spans and _within(take(spans[-1][0], b), reach):
            spans[-1] = (spans[-1][0], b)
        else:
            spans.append((a, b))
    if closed and len(spans) > 1 and _within(take(spans[-1][0], spans[0][1]), reach):
        spans[0] = (spans[-1][0], spans[0][1])
        spans.pop()
    if closed and len(spans) == 1 and n:
        return [seg]
    return [take(a, b) for a, b in spans]


def outline_stretches(alpha: np.ndarray, tol: float, min_run: float, exclude: np.ndarray | None = None,
                      holes: bool = True) -> tuple[list[dict], dict[str, float]]:
    """The drawn outline's stretches ({"p", "d", "t0", "t1", "status"}: "ok", "short" or
    "arc") and the outline length left out, by reason."""
    mask = (alpha >= 0.5).astype(np.uint8)
    h, w = mask.shape
    left = {"border": 0.0, "front": 0.0, "hole": 0.0}
    if not mask.any():
        return [], left
    contours, hier = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    reach = REACH_TOLS * tol
    sag_max = max(straighten.MIN_SAG_PX, straighten.MAX_SAG_TOLS * tol)
    out = []
    for k, c in enumerate(contours):
        pts = c[:, 0, :].astype(np.float64)
        if len(pts) < 8:
            continue
        if hier[0][k][3] >= 0 and not holes:
            left["hole"] += _length(np.vstack([pts, pts[:1]]))
            continue
        x, y = pts[:, 0].astype(int), pts[:, 1].astype(int)
        border = (x < BORDER_PX) | (x >= w - BORDER_PX) | (y < BORDER_PX) | (y >= h - BORDER_PX)
        front = exclude[y, x] & ~border if exclude is not None else np.zeros(len(pts), bool)
        step = np.linalg.norm(np.diff(np.vstack([pts, pts[:1]]), axis=0), axis=1)
        left["border"] += float(step[border].sum())
        left["front"] += float(step[front].sum())
        good = ~(border | front)
        for run in _runs(good):
            seg = pts[run]
            if len(seg) < 8:
                continue
            for piece in _spans(seg, reach, closed=len(run) == len(pts)):
                if len(piece) < 5:
                    continue
                p, d = _fit(piece)
                t = (piece - p) @ d
                r = (piece - p) @ np.array([-d[1], d[0]])
                t0, t1 = float(t.min()), float(t.max())
                status = "ok"
                if t1 - t0 < min_run:
                    status = "short"
                elif abs(np.polyfit(t, r, 2)[0]) * ((t1 - t0) / 2) ** 2 > sag_max:
                    status = "arc"
                out.append({"p": p, "d": d, "t0": t0, "t1": t1, "status": status})
    return out, left


# ------------------------------------------------------------------ crossings along normals

def _sample(img: np.ndarray, xy: np.ndarray) -> np.ndarray:
    """Bilinear samples of `img` at float pixel positions, (n, 2) or (n, m, 2) (n and m
    each below OpenCV's 32767)."""
    grid = xy[:, None, :] if xy.ndim == 2 else xy
    g = grid.astype(np.float32)
    v = cv2.remap(img.astype(np.float32), g[..., 0], g[..., 1], cv2.INTER_LINEAR,
                  borderMode=cv2.BORDER_REPLICATE)
    return v[:, 0] if xy.ndim == 2 else v


def crossings(alpha: np.ndarray, pts: np.ndarray, n: np.ndarray, reach: float,
              near: np.ndarray | None = None) -> np.ndarray:
    """Per point, the offset along `n` (outward) where `alpha` falls through 0.5 going
    outward, sub-pixel: the one nearest `near` (default 0) within +-`reach`; NaN if none."""
    s = np.arange(-reach, reach + 1e-9, PROFILE_STEP)
    v = _sample(alpha, pts[:, None, :] + s[None, :, None] * n[None, None, :])
    inside = v >= 0.5
    fall = inside[:, :-1] & ~inside[:, 1:]
    a, b = v[:, :-1], v[:, 1:]
    with np.errstate(divide="ignore", invalid="ignore"):
        frac = np.where(fall, (a - 0.5) / (a - b), 0.0)
    pos = s[None, :-1] + frac * PROFILE_STEP
    target = np.zeros(len(pts)) if near is None else np.where(np.isfinite(near), near, 0.0)
    dist = np.where(fall, np.abs(pos - target[:, None]), np.inf)
    j = dist.argmin(1)
    out = pos[np.arange(len(pts)), j]
    return np.where(np.isfinite(dist[np.arange(len(pts)), j]), out, np.nan)


def residual(ts: np.ndarray, r: np.ndarray, min_found: int = 10) -> np.ndarray:
    """`r` less its own best straight line over `ts` (NaN stays NaN); all NaN when too few.
    The line is a Huber fit (HUBER_PX): a notch in one place must not tilt the line under
    the straight rest of the stretch and make it read as wobbling too."""
    ok = np.isfinite(r)
    if ok.sum() < max(min_found, 0.2 * len(r)):
        return np.full(len(r), np.nan)
    t, y = ts[ok], r[ok]
    wgt = np.ones(len(t))
    for _ in range(HUBER_ITERS):
        a, b = np.polyfit(t, y, 1, w=np.sqrt(wgt))
        res = np.abs(y - (a * t + b))
        wgt = np.where(res <= HUBER_PX, 1.0, HUBER_PX / np.maximum(res, 1e-9))
    return r - (a * ts + b)


def attribute(steps: list[str], devs: list[np.ndarray], final: np.ndarray) -> np.ndarray:
    """Per sample, the step that pushed it furthest the way it ends up (`final`, its
    deviation): each step's change is its deviation less the step before's (no crossing:
    no deviation yet). Samples within ON_LINE_PX take the most common step of the rest."""
    e = np.stack([np.nan_to_num(x, nan=0.0) for x in devs])
    change = np.diff(np.vstack([np.zeros((1, e.shape[1])), e]), axis=0)
    sign = np.sign(final)
    best = np.argmax(change * sign[None, :], axis=0)
    out = np.array(steps, dtype=object)[best]
    off = np.abs(final) > ON_LINE_PX
    if off.any():
        vals, counts = np.unique(out[off], return_counts=True)
        out[~off] = vals[counts.argmax()]
    return out.astype(str)


# ------------------------------------------------------------------ across the edge

def _plane_line(a: Plane3, b: Plane3, K: np.ndarray) -> np.ndarray | None:
    """The image line (a, b, c: a x + b y + c = 0, (a, b) unit) where two planes meet."""
    n1, d1 = np.asarray(a[0], np.float64), float(a[1])
    n2, d2 = np.asarray(b[0], np.float64), float(b[1])
    v = np.cross(n1, n2)
    if np.linalg.norm(v) < 1e-6:
        return None
    x0 = np.linalg.lstsq(np.array([n1, n2]), np.array([d1, d2]), rcond=None)[0]
    m = np.cross(x0, v)  # the plane through the camera and the line
    line = np.linalg.inv(K).T @ m
    norm = np.hypot(line[0], line[1])
    return None if norm < 1e-12 else line / norm


def _line_dist(line: np.ndarray | None, pts: np.ndarray) -> np.ndarray:
    if line is None:
        return np.full(len(pts), np.nan)
    return np.abs(pts @ line[:2] + line[2])


def _behind(room: ProbeRoom, plane: Plane3 | None, x: int, y: int) -> bool | None:
    """Whether the depth point at the pixel lies clearly behind the plane (None: no point)."""
    geo = room.geo
    if geo is None:
        return None
    i = min(max(int(round(y / geo.stride)), 0), geo.points.shape[0] - 1)
    j = min(max(int(round(x / geo.stride)), 0), geo.points.shape[1] - 1)
    if not geo.valid[i, j]:
        return None
    if plane is None:
        return False
    n, d = plane
    return bool((float(np.asarray(n) @ geo.points[i, j]) - d) / d > CLEAR_FRAC)


def classify_across(room: ProbeRoom, surf: Surf, pts: np.ndarray, n: np.ndarray, reach: float) -> dict:
    """What lies across the edge at each of `pts` (on the drawn outline), looking along `n`."""
    h, w = room.labels.shape
    forbid = not_this_surface(room.labels, surf.kind)
    others = [(sid, kind, a) for sid, (kind, a) in room.found.items() if sid != surf.id]
    other_drawn = room.drawn_total - surf.drawn
    plane = room.planes.get(surf.id, surf.plane)
    m = len(pts)
    across = np.empty(m, dtype=object)
    other = np.full(m, "", dtype=object)
    other_id = np.full(m, "", dtype=object)
    strip = np.zeros(m, np.int32)
    hair = np.zeros(m, bool)
    steps = int(np.ceil(reach))

    def at(q):
        x, y = int(round(q[0])), int(round(q[1]))
        return (x, y) if 0 <= x < w and 0 <= y < h else None

    def surface_at(xy):
        for sid, kind, a in others:
            if a[xy[1], xy[0]] >= 0.5:
                return sid, kind
        return None

    for i in range(m):
        q0, cls, last = pts[i], None, None
        own = True
        k = 1
        while k <= steps:
            xy = at(q0 + k * n[i])
            if xy is None:
                cls = "unknown"
                break
            last = xy
            if own and (surf.scan[xy[1], xy[0]] >= 0.5 or surf.drawn[xy[1], xy[0]] >= 0.5):
                k += 1
                continue
            own = False
            if surface_at(xy) is None and not forbid_at(forbid, xy) and room.pregate[xy[1], xy[0]] >= 0.5:
                strip[i] += 1  # the strip the depth gate removed
                k += 1
                continue
            for j in range(BRIDGE_PX + 1):  # the first surface or object within the bridge
                qj = at(q0 + (k + j) * n[i])
                if qj is None:
                    break
                hit = surface_at(qj)
                if hit is not None:
                    cls, other_id[i], other[i] = "surface", hit[0], hit[1]
                    break
                if forbid_at(forbid, qj):
                    cls = "object"
                    break
            if cls is None:
                cls = _past(room, plane, xy)
            break
        if cls is None:  # the reach ended inside the strip: what the depth says there
            cls = _past(room, plane, last) if last is not None else "unknown"
        across[i] = cls
        if cls == "surface":
            bare = False
            for k in range(1, HAIRLINE_PX + 1):
                xy = at(q0 + k * n[i])
                if xy is None:
                    break
                if other_drawn[xy[1], xy[0]] >= 0.5:
                    hair[i] = bare
                    break
                if room.drawn_total[xy[1], xy[0]] < 0.5:
                    bare = True
    return {"across": across.astype(str), "other": other.astype(str), "other_id": other_id.astype(str),
            "strip": strip, "hairline": hair}


def forbid_at(forbid: np.ndarray | None, xy) -> bool:
    return bool(forbid is not None and forbid[xy[1], xy[0]])


def _past(room: ProbeRoom, plane: Plane3 | None, xy) -> str:
    """The first pixel past the strip, with no surface and no object near: an opening, an
    unowned label, no depth, or a thing."""
    x, y = xy
    behind = _behind(room, plane, x, y)
    label = int(room.labels[y, x])
    if behind and label != OBJECT:
        return "opening"
    if label in (FLOOR, WALL, CEILING):
        return "unowned"
    if behind is None:
        return "unknown"
    return "thing"


# ------------------------------------------------------------------ one surface

def probe_surface(room: ProbeRoom, sid: str) -> list[dict]:
    """Every stretch of one drawn outline, measured (see the module doc)."""
    surf = room.surfaces[sid]
    shape = surf.drawn.shape
    tol, min_run = tolerances(shape)
    reach = REACH_TOLS * tol
    stretches, _ = outline_stretches(surf.drawn, tol, min_run, surf.exclude, surf.holes)
    K = intrinsics(room.focal, shape[1], shape[0])
    out = []
    for st in stretches:
        rec = {"surface": sid, "kind": surf.kind, "status": st["status"], "length": st["t1"] - st["t0"]}
        out.append(rec)
        if st["status"] not in ("ok", "arc"):  # an arc is measured for the sensitivity table only
            continue
        p, d = st["p"], st["d"]
        ts = np.arange(st["t0"] + tol, st["t1"] - tol + 1e-9, 1.0)
        if len(ts) < 10:
            rec["status"] = "short" if rec["status"] == "ok" else rec["status"]
            continue
        line_pts = p[None, :] + ts[:, None] * d[None, :]
        n = np.array([-d[1], d[0]])
        probe_in = _sample(surf.drawn, line_pts - 3 * n).mean()
        probe_out = _sample(surf.drawn, line_pts + 3 * n).mean()
        if probe_in < probe_out:
            n = -n  # outward: the surface lies on the -n side
        r_d = crossings(surf.drawn, line_pts, n, reach)
        if np.isfinite(r_d).mean() < MIN_FOUND:
            rec["status"] = "unmeasured" if rec["status"] == "ok" else rec["status"]
            continue
        e_d = residual(ts, r_d)
        ok = np.isfinite(e_d)
        ts, line_pts, r_d, e_d = ts[ok], line_pts[ok], r_d[ok], e_d[ok]
        rec.update(length=float(len(ts)), max_dev=float(np.abs(e_d).max()),
                   rms_dev=float(np.sqrt(np.mean(e_d ** 2))))
        edge = line_pts + r_d[:, None] * n[None, :]
        devs = [residual(ts, crossings(a, line_pts, n, reach, near=r_d)) for _, a in surf.stages]
        devs[-1] = e_d
        step = attribute([name for name, _ in surf.stages], devs, e_d)
        nn = np.repeat(n[None, :], len(ts), 0)
        ac = classify_across(room, surf, edge, nn, reach)
        # the seam's place against the planes' lines (where across is a found surface)
        seam = {k: np.full(len(ts), np.nan) for k in ("seam_scan_px", "seam_up_px", "seam_drawn_px",
                                                       "seam_drawn_up_px", "truth_scan_px", "truth_up_px")}
        r_scan = crossings(surf.scan, line_pts, n, reach, near=r_d)
        scan_pts = line_pts + r_scan[:, None] * n[None, :]
        truth = room.truth.get(surf.kind) if room.truth else None
        r_truth = crossings(truth.astype(np.float32), line_pts, n, reach, near=r_d) if truth is not None else None
        for oid in set(ac["other_id"]) - {""}:
            sel = ac["other_id"] == oid
            pairs = {"scan": (room.planes.get(sid, surf.plane), room.planes.get(oid)),
                     "up": (room.uprights.get(sid), room.uprights.get(oid))}
            lines = {k: _plane_line(a, b, K) if a is not None and b is not None else None
                     for k, (a, b) in pairs.items()}
            rec.setdefault("lines", {})[oid] = (lines["scan"], lines["up"])
            seam["seam_scan_px"][sel] = _line_dist(lines["scan"], scan_pts[sel])
            seam["seam_up_px"][sel] = _line_dist(lines["up"], scan_pts[sel])
            seam["seam_drawn_px"][sel] = _line_dist(lines["scan"], edge[sel])
            seam["seam_drawn_up_px"][sel] = _line_dist(lines["up"], edge[sel])
            if r_truth is not None and room.person is not None:
                tp = line_pts + r_truth[:, None] * n[None, :]
                drawn_here = np.zeros(len(ts), bool)
                fin = np.isfinite(r_truth)
                xy = np.round(tp[fin]).astype(int)
                hh, ww = shape
                inside = (xy[:, 0] >= 0) & (xy[:, 0] < ww) & (xy[:, 1] >= 0) & (xy[:, 1] < hh)
                idx = np.nonzero(fin)[0][inside]
                drawn_here[idx] = room.person[surf.kind][xy[inside, 1], xy[inside, 0]]
                both = sel & drawn_here
                seam["truth_scan_px"][both] = _line_dist(lines["scan"], tp[both])
                seam["truth_up_px"][both] = _line_dist(lines["up"], tp[both])
        on_seam = np.fmin(seam["seam_drawn_px"], seam["seam_drawn_up_px"]) <= ON_SEAM_PX  # NaN: False
        weight = np.where((ac["across"] == "surface") & np.isin(ac["other"], MEASURED)
                          & np.isin(ac["other_id"], list(room.surfaces)), 0.5, 1.0)
        eff = np.where(on_seam, 0.0, np.abs(e_d))
        rec.update(points=edge, step=step, weight=weight, deviation=e_d, on_seam=on_seam, effective=eff,
                   max_eff=float(eff.max()), reach=reach, p0=p, d=d, normal=n,
                   t0=float(ts[0]), t1=float(ts[-1]), **ac, **seam)
    return out


# ------------------------------------------------------------------ totals

def _table(records: list[dict], thr: float, weighted: bool, mode: str = "point",
           statuses: tuple[str, ...] = ("ok",)) -> dict:
    """Wobbling length by what is across x the step. `point`: the samples (1 px of outline
    each) more than `thr` off their stretch's line; `stretch`: every sample of a stretch that
    strays more than `thr` anywhere. `weighted`: a seam between two measured outlines counts
    once (each side half). `statuses`: "arc" too for the sensitivity table."""
    tab = {a: {s: 0.0 for s in STEPS} for a in ACROSS}
    for r in records:
        if r["status"] not in statuses or "max_eff" not in r or r["max_eff"] <= thr:
            continue
        wgt = r["weight"] if weighted else np.ones(len(r["across"]))
        sel = r["effective"] > thr if mode == "point" else np.ones(len(r["across"]), bool)
        for a, s, x in zip(r["across"][sel], r["step"][sel], wgt[sel]):
            tab[a][s] += float(x)
    return tab


def _surface_pairs(records: list[dict], thr: float, weighted: bool, mode: str = "point",
                   statuses: tuple[str, ...] = ("ok",)) -> dict[str, float]:
    """The `surface` row of `_table` by the pair of kinds that meet there ("floor-wall",
    "wall-wall", ...): plan 5.3b leaves the seam of two walls to `level.corner_seams`."""
    out: dict[str, float] = {}
    for r in records:
        if r["status"] not in statuses or "max_eff" not in r or r["max_eff"] <= thr:
            continue
        wgt = r["weight"] if weighted else np.ones(len(r["across"]))
        sel = r["effective"] > thr if mode == "point" else np.ones(len(r["across"]), bool)
        sel &= r["across"] == "surface"
        for o, x in zip(r["other"][sel], wgt[sel]):
            key = "-".join(sorted((r["kind"], str(o))))
            out[key] = out.get(key, 0.0) + float(x)
    return out


def _total(tab: dict) -> float:
    return sum(sum(v.values()) for v in tab.values())


def _repairable(tab: dict) -> float:
    return sum(sum(tab[a].values()) for a in REPAIRABLE)


def table_keys() -> dict[str, tuple[float, bool, str]]:
    """Every table the report gives: `3px` (samples off the line, per outline), `3px_seam_once`
    (a seam between two measured outlines counted once), and the same by whole stretches."""
    keys = {f"{thr:g}px" + ("_stretch" if mode == "stretch" else "") + ("_seam_once" if w else ""): (thr, w, mode)
            for mode in ("point", "stretch") for thr in THRESHOLDS for w in (False, True)}
    keys.update({f"{thr:g}px_with_arcs": (thr, False, "arcs") for thr in THRESHOLDS})
    return keys


def room_summary(records: list[dict], left: dict[str, float]) -> dict:
    ok = [r for r in records if r["status"] == "ok"]
    out = {"outline": {"measured_px": sum(r["length"] for r in ok),
                       **{f"{s}_px": sum(r["length"] for r in records if r["status"] == s)
                          for s in ("short", "arc", "unmeasured")},
                       **{f"{k}_px": v for k, v in left.items()}},
           "stretches": len(ok)}
    for key, (thr, weighted, mode) in table_keys().items():
        args = (thr, weighted, "point", ("ok", "arc")) if mode == "arcs" else (thr, weighted, mode)
        tab = _table(records, *args)
        out[key] = {"table": tab, "surface_pairs": _surface_pairs(records, *args),
                    "wobbling_px": _total(tab), "repairable_px": _repairable(tab),
                    "stretches": sum(r["max_eff"] > thr for r in ok)}
    across_all = {a: 0.0 for a in ACROSS}
    for r in ok:
        for a in ACROSS:
            across_all[a] += float((r["across"] == a).sum())
    out["across_all_px"] = across_all
    strips = np.concatenate([r["strip"][r["across"] == "surface"] for r in ok]) if ok else np.zeros(0)
    out["gate_strip"] = {"points": int(len(strips)),
                         "median": float(np.median(strips)) if len(strips) else None,
                         "p95": float(np.percentile(strips, 95)) if len(strips) else None,
                         "share_with_strip": float((strips > 0).mean()) if len(strips) else None}
    hair = np.concatenate([r["hairline"][r["across"] == "surface"] for r in ok]) if ok else np.zeros(0, bool)
    hair_fw = np.concatenate([r["hairline"][(r["across"] == "surface") & np.isin(r["other"], MEASURED)]
                              for r in ok if r["kind"] in MEASURED]) if ok else np.zeros(0, bool)
    out["hairline"] = {"seam_px": int(len(hair)), "hairline_px": int(hair.sum()),
                       "between_drawn_px": int(len(hair_fw)), "between_drawn_hairline_px": int(hair_fw.sum())}
    out["seams"] = seam_summary(ok)
    return out


SEAM_KEYS = ("seam_scan_px", "seam_up_px", "seam_drawn_px", "seam_drawn_up_px", "truth_scan_px", "truth_up_px")


def seam_summary(ok: list[dict]) -> dict:
    """Measurement 5 per pair of kinds: of the seam samples with a scan-planes' line, how many
    the scan drew on it (1 px) and how many lie within the reach of it (`meet`: there the two
    planes really meet; beyond it one surface only hides the other, or the line is far off);
    on the `meet` samples every distance (`samples`, for pooling) and which line the
    person's edge is nearer."""
    acc: dict[str, dict[str, list]] = {}
    for r in ok:
        for oid_kind in set(r["other"][r["across"] == "surface"]):
            key = "-".join(sorted((r["kind"], oid_kind)))
            sel = (r["across"] == "surface") & (r["other"] == oid_kind)
            a = acc.setdefault(key, {k: [] for k in SEAM_KEYS + ("reach",)})
            for k in SEAM_KEYS:
                a[k].append(r[k][sel])
            a["reach"].append(np.full(int(sel.sum()), r["reach"]))
    out = {}
    for key, a in acc.items():
        v = {k: np.concatenate(parts) for k, parts in a.items()}
        has = np.isfinite(v["seam_scan_px"])
        meet = has & (v["seam_scan_px"] <= v["reach"])
        row = {"samples_px": int(len(has)), "with_line": int(has.sum()),
               "on_line_1px": int((has & (v["seam_scan_px"] <= 1.0)).sum()), "meet": int(meet.sum())}
        row["samples"] = {k: [round(float(x), 2) if np.isfinite(x) else None for x in v[k][meet]]
                          for k in SEAM_KEYS}
        ts_, tu = v["truth_scan_px"][meet], v["truth_up_px"][meet]
        both = np.isfinite(ts_) & np.isfinite(tu)
        row["person_nearer"] = {"scan": int((ts_[both] < tu[both] - 0.5).sum()),
                                "upright": int((tu[both] < ts_[both] - 0.5).sum()),
                                "tie": int((np.abs(ts_[both] - tu[both]) <= 0.5).sum())}
        out[key] = row
    return out


def pooled_seams(rooms: dict[str, dict]) -> dict:
    """Measurement 5 over every room: the `meet` samples pooled per pair of kinds."""
    out = {}
    for r in rooms.values():
        for key, row in r["seams"].items():
            o = out.setdefault(key, {"rooms": 0, "samples_px": 0, "with_line": 0, "on_line_1px": 0, "meet": 0,
                                     "person_nearer": {"scan": 0, "upright": 0, "tie": 0},
                                     **{k: [] for k in SEAM_KEYS}})
            o["rooms"] += 1
            for k in ("samples_px", "with_line", "on_line_1px", "meet"):
                o[k] += row[k]
            for k in o["person_nearer"]:
                o["person_nearer"][k] += row["person_nearer"][k]
            for k in SEAM_KEYS:
                o[k] += [x for x in row["samples"][k] if x is not None]
    for o in out.values():
        for k in SEAM_KEYS:
            x = np.asarray(o[k], np.float64)
            o[k] = {"n": int(len(x)), "median": float(np.median(x)) if len(x) else None,
                    "p90": float(np.percentile(x, 90)) if len(x) else None,
                    "within_1px": float((x <= 1.0).mean()) if len(x) else None,
                    "within_3px": float((x <= 3.0).mean()) if len(x) else None}
    return out


def overall(rooms: dict[str, dict]) -> dict:
    """The tables summed over the rooms, the kill rule's share, and what carries it."""
    out = {}
    for key in table_keys():
        tab = {a: {s: 0.0 for s in STEPS} for a in ACROSS}
        per = {}
        for rid, r in rooms.items():
            for a in ACROSS:
                for s in STEPS:
                    tab[a][s] += r[key]["table"][a][s]
            per[rid] = (r[key]["repairable_px"], r[key]["wobbling_px"])
        total, rep = _total(tab), _repairable(tab)
        top = sorted(per, key=lambda k: -per[k][0])[:3]
        loo = {k: (rep - per[k][0]) / max(total - per[k][1], 1e-9) for k in top}
        shares = [p[0] / p[1] for p in per.values() if p[1] > 0]
        pairs: dict[str, float] = {}
        for r in rooms.values():
            for k, v in r[key]["surface_pairs"].items():
                pairs[k] = pairs.get(k, 0.0) + v
        out[key] = {"table": tab, "wobbling_px": total, "repairable_px": rep,
                    "share": rep / total if total else None,
                    "surface_pairs": pairs,
                    "share_without_wall_wall": (rep - pairs.get("wall-wall", 0.0)) / total if total else None,
                    "rooms_with_repairable": sum(p[0] > 0 for p in per.values()),
                    "rooms_with_wobble": sum(p[1] > 0 for p in per.values()),
                    "top3": {k: per[k][0] for k in top},
                    "top3_share_of_repairable": sum(per[k][0] for k in top) / rep if rep else None,
                    "share_without": loo,
                    "median_room_share": float(np.median(shares)) if shares else None}
    return out


# ------------------------------------------------------------------ the real rooms

def _bench():
    spec = importlib.util.spec_from_file_location("_benchmark_script", Path(__file__).with_name("benchmark.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def _patched(module, **names):
    old = {k: getattr(module, k) for k in names}
    try:
        for k, v in names.items():
            setattr(module, k, v)
        yield
    finally:
        for k, v in old.items():
            setattr(module, k, v)


def _front_exclude(top_alpha: np.ndarray, faces: list[np.ndarray]) -> np.ndarray:
    """A worktop's outline pixels not measured: near its front edge (its lowest row per
    column, `slab_edge.front_boundary`) or near any of its front faces as drawn."""
    from app.pipeline import slab_edge

    h, w = top_alpha.shape
    ex = np.zeros((h, w), np.uint8)
    cols, rows = slab_edge.front_boundary(top_alpha >= 0.5)
    ex[rows.astype(int), cols] = 1
    for f in faces:
        ex |= (f >= 0.5).astype(np.uint8)
    k = 2 * FRONT_PX + 1
    return cv2.dilate(ex, np.ones((k, k), np.uint8)).astype(bool)


def visible_alphas(order: list[str], drawn: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """What the room view shows of each surface: its alpha with every surface laid after it
    (in `order`, the compose's) taken off, as the compose blends them."""
    out: dict[str, np.ndarray] = {}
    above = np.ones(next(iter(drawn.values())).shape, np.float32) if drawn else None
    for sid in reversed(order):
        out[sid] = (drawn[sid] * above).astype(np.float32)
        above = above * (1.0 - drawn[sid])
    return out


def scan_in_memory(d: Path, bench, training: Path | None = None) -> ProbeRoom:
    """One benchmark room scanned as `benchmark.py --run` scans it, with the outline after
    every step kept."""
    from app import benchmark as appbench
    from app.pipeline import layout, level, scan
    from app.pipeline.labels import FLOOR as FLOOR_CODE
    from app.products import PRODUCT_SURFACE
    from app.services import drawing

    photo = cv2.imdecode(np.fromfile(d / "image.jpg", np.uint8), cv2.IMREAD_COLOR)
    geo = RoomGeometry.load(d / "geometry.npz")
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    shape = photo.shape[:2]
    seen = {}
    real = scan.surface_alphas

    def capture(image_bgr, labels, planes, f, geo_=None):
        seen.update(image=image_bgr, labels=labels.copy(), planes=list(planes), f=f, geo=geo_)
        seen["alphas"] = real(image_bgr, labels, planes, f, geo_)
        return seen["alphas"]

    with _patched(scan, surface_alphas=capture):
        result, codes = bench.app_scan(d.name, photo, geo)
    if result.status != "ok":
        raise RuntimeError(f"scan status {result.status}")
    planes, final = seen["planes"], seen["labels"]
    ones = lambda image_bgr, geo_, p, owned, sampler=None: np.ones(owned.shape, np.float32)  # noqa: E731
    zeros = lambda image_bgr, labels, *a, **k: np.zeros(labels.shape, np.float32)  # noqa: E731
    with _patched(coverage, depth_gate=ones):
        cut = coverage.surface_alphas(seen["image"], final, planes, seen["f"], seen["geo"])
        with _patched(coverage, refined_object_alpha=zeros, object_alpha=zeros):
            own = coverage.surface_alphas(seen["image"], final, planes, seen["f"], seen["geo"])
    plane_of = {}  # surface id -> its ScanPlane
    for s in result.surfaces:
        for p in planes:
            if seen["alphas"].get(p.id) is s.alpha:
                plane_of[s.id] = p

    surfaces = sorted((s for s in result.surfaces if s.kind in PRODUCT_SURFACE), key=drawing.render_key)
    drawn_list = bench.drawn_alphas(result, photo, geo)
    drawn = {s.id: a for s, (_, a) in zip(surfaces, drawn_list)}
    visible = visible_alphas([s.id for s in surfaces], drawn)
    lines = straighten.photo_lines(photo)
    straight = {s.id: straighten.straighten_alpha(s.alpha, photo, lines, drawing.not_this_surface(final, s.kind))
                for s in result.surfaces if s.kind == "wall" and not s.group}

    found = {s.id: (s.kind if not s.group else "clad", s.alpha) for s in result.surfaces}
    for p in planes:
        if p.kind == "ceiling" and seen["alphas"][p.id].any():
            found[p.id] = ("ceiling", seen["alphas"][p.id])
    pregate = np.max(np.stack([cut[p.id] for p in planes]), axis=0) if planes else np.zeros(shape, np.float32)
    total = np.zeros(shape, np.float32)
    for a in visible.values():
        total += a  # the laid cover: each pixel's visible shares add up to it

    measured = {}
    for s in result.surfaces:
        if s.kind not in MEASURED or s.group or s.id not in drawn or s.id not in plane_of:
            continue
        pid = plane_of[s.id].id
        stages = [("label", (codes == CODE[s.kind]).astype(np.float32)),
                  ("relabel", (final == CODE[s.kind]).astype(np.float32)),
                  ("planes", own[pid]), ("cut", cut[pid]), ("gate", s.alpha)]
        exclude, holes = None, True
        if s.kind == "wall":
            stages += [("straighten", straight[s.id]), ("seams", visible[s.id])]
        else:
            stages += [("straighten", drawn[s.id]), ("seams", visible[s.id])]
        if s.kind == "countertop":
            faces = [drawn[f.id] for f in result.surfaces
                     if f.kind == "counter_edge" and f.id in drawn and f.id.startswith(s.id + "-")]
            exclude, holes = _front_exclude(drawn[s.id], faces), False
        measured[s.id] = Surf(s.id, s.kind, visible[s.id], s.alpha, stages, exclude=exclude, holes=holes)

    planes3 = {sid: (np.asarray(p.normal, np.float64), float(p.distance)) for sid, p in plane_of.items()}
    for p in planes:
        if p.kind == "ceiling":
            planes3[p.id] = (np.asarray(p.normal, np.float64), float(p.distance))
    uprights = {}
    pts = layout._class_points(final, FLOOR_CODE, geo)
    fit = layout._fit_floor(pts, np.random.default_rng(0)) if len(pts) >= layout.MIN_POINTS else None
    if fit is not None:
        if "floor" in plane_of:
            uprights["floor"] = (np.asarray(fit.normal, np.float64), float(fit.distance))
        for wid, wp in level.wall_planes(result.surfaces, geo, fit.normal).items():
            uprights[wid] = (np.asarray(wp.normal, np.float64), float(wp.distance))
    truth = bench.load_truth(d)
    person, _ = appbench.person_drawn(d.name, shape, until=meta.get("frozen_at"), training=training)
    return ProbeRoom(d.name, final, measured, found, pregate, total, geo, float(geo.focal_px),
                     planes3, uprights, truth, person)


def overlays(room: ProbeRoom, photo: np.ndarray, records: list[dict], out: Path) -> None:
    """`<room>-across.png`: every measured stretch's drawn edge coloured by what is across,
    the samples more than PRIMARY off their line thick, and where two found surfaces meet
    the line of the scan's planes (white) and of the upright refits (orange), the stretches
    the arc test leaves out dark grey; `<room>-steps.png`: the wobbling stretches coloured by
    the step that made each sample."""
    base = (photo.astype(np.float32) * 0.45).astype(np.uint8)
    across, steps = base.copy(), base.copy()
    for r in records:
        if r["status"] == "arc" and "points" in r:
            for x, y in r["points"]:
                cv2.circle(across, (int(round(x)), int(round(y))), 0, (90, 90, 90), -1)
        if r["status"] != "ok":
            continue
        for (x, y), a, s, e in zip(r["points"], r["across"], r["step"], r["effective"]):
            c = (int(round(x)), int(round(y)))
            wob = e > PRIMARY
            cv2.circle(across, c, 2 if wob else 0, COLOURS[a], -1)
            if wob:
                cv2.circle(steps, c, 2, STEP_COLOURS[s], -1)
        for scan_line, up_line in r.get("lines", {}).values():  # where the planes meet
            for line, col in ((scan_line, (255, 255, 255)), (up_line, (0, 165, 255))):
                _draw_line(across, line, col)
    for img, legend in ((across, COLOURS), (steps, STEP_COLOURS)):
        for i, (name, col) in enumerate(legend.items()):
            cv2.rectangle(img, (8, 8 + 18 * i), (22, 22 + 18 * i), col, -1)
            cv2.putText(img, name, (28, 21 + 18 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
    cv2.imwrite(str(out / f"{room.id}-across.png"), across)
    cv2.imwrite(str(out / f"{room.id}-steps.png"), steps)


def _draw_line(img: np.ndarray, line: np.ndarray | None, col) -> None:
    """An image line (a x + b y + c = 0) across the whole picture."""
    if line is None:
        return
    h, w = img.shape[:2]
    if abs(line[1]) >= abs(line[0]):
        ys = [-(line[0] * x + line[2]) / line[1] for x in (0, w)]
        cv2.line(img, (0, int(np.clip(ys[0], -1e5, 1e5))), (w, int(np.clip(ys[1], -1e5, 1e5))), col, 1, cv2.LINE_AA)
    else:
        xs = [-(line[1] * y + line[2]) / line[0] for y in (0, h)]
        cv2.line(img, (int(np.clip(xs[0], -1e5, 1e5)), 0), (int(np.clip(xs[1], -1e5, 1e5)), h), col, 1, cv2.LINE_AA)


def _jsonable(records: list[dict]) -> list[dict]:
    keep = ("surface", "kind", "status", "length", "max_dev", "max_eff", "rms_dev")
    return [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items() if k in keep} for r in records]


def plane_diffs(room: ProbeRoom) -> dict[str, dict]:
    """Per surface with both: the angle between the scan's own plane and the upright refit,
    and how far apart they are (mm, along the ray through the drawn outline's centre)."""
    out = {}
    for sid, up in room.uprights.items():
        scan_plane = room.planes.get(sid)
        surf = room.surfaces.get(sid)
        if scan_plane is None or surf is None or not (surf.drawn >= 0.5).any():
            continue
        ys, xs = np.nonzero(surf.drawn >= 0.5)
        h, w = surf.drawn.shape
        ray = np.array([(xs.mean() - w / 2) / room.focal, (ys.mean() - h / 2) / room.focal, 1.0])
        depth = [d / float(np.asarray(n) @ ray) for n, d in (scan_plane, up)]
        cos = abs(float(np.asarray(scan_plane[0]) @ np.asarray(up[0])))
        out[sid] = {"angle_deg": float(np.degrees(np.arccos(min(cos, 1.0)))),
                    "apart_mm": float(abs(depth[0] - depth[1]) * np.linalg.norm(ray))}
    return out


def run(rooms: list[str], out: Path, log=print) -> dict:
    for name in SWITCHES_UNSET:
        if os.environ.get(name):
            raise SystemExit(f"{name} is set: the probe measures today's app; unset it")
    bench = _bench()
    root = bench.bench_root() / "rooms"
    out.mkdir(parents=True, exist_ok=True)
    per, failed = {}, {}
    started = time.perf_counter()
    for i, rid in enumerate(rooms, 1):
        d = root / rid
        if not (d / "meta.json").exists():
            failed[rid] = "not a benchmark room"
            continue
        try:
            t = time.perf_counter()
            room = scan_in_memory(d, bench)
            records, left = [], {"border": 0.0, "front": 0.0, "hole": 0.0}
            for sid, surf in room.surfaces.items():
                records += probe_surface(room, sid)
                tol, min_run = tolerances(surf.drawn.shape)
                _, lf = outline_stretches(surf.drawn, tol, min_run, surf.exclude, surf.holes)
                for k in left:
                    left[k] += lf[k]
            summary = room_summary(records, left)
            summary["surfaces"] = {sid: s.kind for sid, s in room.surfaces.items()}
            summary["plane_diffs"] = plane_diffs(room)
            summary["tolerance_px"], summary["min_run_px"] = tolerances(room.labels.shape)
            summary["stretch_list"] = _jsonable(records)
            summary["seconds"] = round(time.perf_counter() - t, 1)
            per[rid] = summary
            photo = cv2.imdecode(np.fromfile(d / "image.jpg", np.uint8), cv2.IMREAD_COLOR)
            overlays(room, photo, records, out)
            p = summary[f"{PRIMARY:g}px"]
            log(f"[{i}/{len(rooms)}] {rid}: wobbling {p['wobbling_px']:.0f} px, repairable "
                f"{p['repairable_px']:.0f} px ({summary['seconds']} s)")
        except Exception as e:  # one bad room must not stop the rest
            failed[rid] = f"{type(e).__name__}: {e}"
            log(f"[{i}/{len(rooms)}] {rid}: FAILED: {failed[rid]}")
    report = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "switches": bench.switches(), "rooms": per,
              "failed": failed, "overall": overall(per), "seams": pooled_seams(per), "seconds": round(time.perf_counter() - started, 1),
              "definitions": {"reach_tols": REACH_TOLS, "thresholds": THRESHOLDS, "primary": PRIMARY,
                              "bridge_px": BRIDGE_PX, "clear_frac": CLEAR_FRAC, "on_line_px": ON_LINE_PX}}
    (out / "edge-probe.json").write_text(json.dumps(report, indent=1, default=float), encoding="utf-8")
    return report


def print_table(report: dict, key: str = f"{PRIMARY:g}px") -> str:
    o = report["overall"][key]
    lines = [f"{key}: wobbling {o['wobbling_px']:.0f} px, repairable {o['repairable_px']:.0f} px, "
             f"share {o['share'] if o['share'] is None else round(o['share'], 3)}"]
    lines.append(f"{'across':10s}" + "".join(f"{s:>11s}" for s in STEPS) + f"{'total':>11s}")
    for a in ACROSS:
        row = o["table"][a]
        lines.append(f"{a:10s}" + "".join(f"{row[s]:11.0f}" for s in STEPS) + f"{sum(row.values()):11.0f}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--rooms", nargs="+", metavar="ROOM", help="benchmark rooms to measure")
    g.add_argument("--split", choices=("all", "holdout", "tuning"), help="a half of benchmark_holdout.json")
    ap.add_argument("--out", type=Path, required=True, help="where the report and the overlays go")
    a = ap.parse_args(argv)
    bench = _bench()
    if a.rooms:
        rooms = a.rooms
    else:
        chosen = bench.split_rooms(a.split)
        have = sorted(p.name for p in (bench.bench_root() / "rooms").iterdir() if (p / "meta.json").exists())
        rooms = [r for r in have if chosen is None or r in chosen]
    report = run(rooms, a.out)
    for key in report["overall"]:
        print(print_table(report, key))
        print()
    if report["failed"]:
        print(f"failed: {report['failed']}")
    print(f"-> {a.out / 'edge-probe.json'}")


if __name__ == "__main__":
    main()
