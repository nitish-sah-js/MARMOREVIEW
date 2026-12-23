"""Loop edits of a hand selection ("Fix a surface"): the user circles roughly, the
model draws the exact outline.

Each edit is one closed freehand loop on the photo:
- `redraw`: a rough loop around the whole surface; the new selection is the surface
  inside the loop (never outside it).
- `add`: a loop around a part the selection missed; pixels inside it that look like
  the surface join the selection, which never shrinks.
- `cut`: a loop around something that is not the surface (furniture, a rug); pixels
  inside it that do not look like the surface leave the selection, which never grows.

Every loop is decided by GrabCut in the loop's box grown by a margin (`_decide`).
Outside the loop each pixel keeps its state (add / cut: the selection is surface, the
rest is not; redraw: nothing outside is surface) and teaches GrabCut the two colour
models. Inside, the pixels the edit may change start with the user's intent as
GrabCut's prior (add / redraw: probably surface, cut: probably not), except pixels the
room's labels call OBJECT (redraw: probably not). With SAM 2, SAM prompted with the
loop's box and points (`_sam_prior`) gives the prior instead and its interior (eroded
by `snap_px`) is fixed; SAM is ignored when its best candidate overlaps the loop less
than MIN_SAM_IOU. Regions larger than MAX_GRABCUT_PX are cut at a lower resolution and
their outline snapped back to the photo with a guided filter.

Objects inside an add / cut loop (`_objects_in_loop`, told apart by SAM 2 point prompts,
else by the labels' regions) count by whether the loop goes around them:
- circled whole = meant: add puts the object in whole (a rug or board to tile over), cut
  takes it out whole;
- crossed by the loop = drawn over: add never puts it in (the bucket next to a missed
  floor gap); cut takes out its part inside the loop.
With objects known, cut removes them and nothing else: GrabCut only snaps their outlines
(`snap_px`), surface farther away stays whatever its colour (a tap on a grey wall). A
redraw loop mostly full of OBJECT labels ignores them (a counter the labeller called an
object).

With the room's MoGe points (`geo`), what a redraw puts in must also lie on the
selection's plane (`gate_by_depth`, the scan's own depth gate): colour cannot tell a
window reveal in the wall's tiles from the wall. Add is not gated: it is the user saying
"this is surface" (MoGe's points bend at the photo's edges, and a gate there undid it).

With `snap=False` a shape is applied exactly as drawn (manual correction).

Removal is generous (an unsure pixel is the object's): cut grows what it removes by
CUT_GROW_PX inside the loop.
"""
from __future__ import annotations

import logging
import math
import time
from typing import Literal

import cv2
import numpy as np

from . import geometry
from .coverage import depth_gate, guided_filter
from .depth import RoomGeometry
from .labels import OBJECT
from .layout import ScanPlane, _ransac
from .objects import _dilate, _erode, _grabcut, _iou, band_px, snap_px

log = logging.getLogger("marble")

Mode = Literal["redraw", "add", "cut"]
MODES = ("redraw", "add", "cut")
MIN_LOOP_PX = 64  # smaller loops are a slip of the finger
EDGE_SNAP_FRAC, MIN_EDGE_SNAP_PX = 0.02, 6  # loop points this close to the photo's edge are on it
PAD_FRAC = 0.15  # GrabCut works in the loop's box grown by this much of its size (colour samples),
MIN_PAD_BANDS = 3  # ...and at least this many `band_px` (small loops need surface around them)
MIN_SAM_IOU = 0.25  # SAM's chosen candidate must overlap its target this much to be used
MAX_GRABCUT_PX = 350_000  # larger regions are cut at a lower resolution (~0.4 s on a CPU)
MIN_PIECE_FRAC = 0.0005  # pieces an edit leaves on their own, smaller than this of the photo...
MIN_PIECE_LOOP_FRAC = 0.05  # ...or of the loop (whichever is smaller), are dropped
MAX_HOLE_FRAC = 0.0001  # holes an edit leaves inside the selection up to this size are filled
CUT_GROW_PX = 1
OBJECT_DOMINANT_FRAC = 0.5  # a redraw loop this full of "object" labels ignores them
ENCLOSED_FRAC = 0.85  # an object this much inside the loop was circled (meant), else crossed
MAX_OBJECT_SEEDS = 6  # SAM point prompts per loop to tell the objects in it apart
MAX_INSTANCE_FRAC = 0.3  # a SAM mask larger than this of the photo is not one object
MIN_GATE_INLIERS = 0.5  # the depth gate needs a plane this much of the selection's points lie on
MIN_INSTANCE_OBJECT_FRAC = 0.3  # ...nor one mostly off the OBJECT labels (the floor under it;
# labels often cover only part of a thin object, a tap)


def snap_to_border(polygon, shape: tuple[int, ...]) -> list[tuple[float, float]]:
    """The loop with its points near the photo's edge moved onto it. A hand drawing along
    the edge stops a few px short; the strip it leaves would be outside the loop (lost), and
    a redraw would learn the surface there as "not surface"."""
    h, w = shape[:2]
    snap = max(MIN_EDGE_SNAP_PX, EDGE_SNAP_FRAC * min(h, w))
    out = []
    for x, y in np.asarray(polygon, np.float64).reshape(-1, 2):
        x = 0.0 if x <= snap else (float(w - 1) if x >= w - 1 - snap else float(x))
        y = 0.0 if y <= snap else (float(h - 1) if y >= h - 1 - snap else float(y))
        out.append((x, y))
    return out


def loop_mask(shape: tuple[int, ...], polygon) -> np.ndarray:
    """The loop's inside (bool, image-sized); the polygon is closed and clipped to the photo."""
    h, w = shape[:2]
    m = np.zeros((h, w), np.uint8)
    pts = np.round(np.asarray(polygon, np.float64).reshape(-1, 2)).astype(np.int32)
    if len(pts) >= 3:
        cv2.fillPoly(m, [pts.reshape(-1, 1, 2)], 1)
    return m.astype(bool)


def apply_loop(image_bgr: np.ndarray, polygon, mode: str, base: np.ndarray | None = None,
               labels: np.ndarray | None = None, segmenter=None, room_id: str = "",
               geo: RoomGeometry | None = None, snap: bool = True) -> np.ndarray:
    """The selection (bool, image-sized) after one loop edit of `base` (see the module doc).

    `labels`: the room's label map, if scanned (redraw keeps OBJECT pixels out unless the
    photo says otherwise). `segmenter`: the click segmenter; SAM 2 (`predict_boxes`) is
    used as a prior, anything else is ignored. `geo`: the room's MoGe points; what a
    redraw puts in must lie on the selection's plane (`gate_by_depth`; add is the user's
    word and is not gated). `snap=False`: the shape is applied exactly as drawn (manual
    correction: no model, no gate). Raises ValueError for unusable input."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    shape = image_bgr.shape[:2]
    if mode != "redraw":
        if base is None:
            raise ValueError(f"{mode} needs a selection to change")
        if base.shape != shape:
            raise ValueError("the selection does not belong to this photo")
    if len(polygon) < 3:
        raise ValueError("draw a loop around the area")
    loop = loop_mask(shape, snap_to_border(polygon, shape))
    if loop.sum() < MIN_LOOP_PX:
        raise ValueError("the loop is too small, draw it around the area")
    if labels is not None and labels.shape != shape:
        labels = None
    t = time.perf_counter()
    if not snap:
        base = np.zeros(shape, bool) if mode == "redraw" else base.astype(bool)
        out = loop if mode == "redraw" else (base | loop if mode == "add" else base & ~loop)
        log.debug("loop %s %s exact: %d px shape, %d -> %d px", room_id or "-", mode, int(loop.sum()),
                  int(base.sum()), int(out.sum()))
        return out.copy()

    base = np.zeros(shape, bool) if mode == "redraw" else base.astype(bool)
    roi = _roi(loop, shape)
    x0, y0, x1, y1 = roi
    L, B = loop[y0:y1, x0:x1], base[y0:y1, x0:x1]
    obj = labels[y0:y1, x0:x1] == OBJECT if labels is not None else None
    if obj is not None and mode == "redraw" and (obj & L).sum() > OBJECT_DOMINANT_FRAC * L.sum():
        obj = None  # the loop is mostly "object": the user is circling what the labeller got wrong
    # The pixels this edit may change; everything else is fixed for GrabCut.
    free = L if mode == "redraw" else (L & ~B if mode == "add" else L & B)
    out = base.copy()
    if not free.any():
        return out

    # Objects inside the loop (add / cut): circled whole = meant, crossed by the loop = drawn over.
    circled = crossed = None
    if mode != "redraw" and obj is not None and (obj & L).sum() >= MIN_LOOP_PX:
        circled, crossed = _objects_in_loop(image_bgr, loop, labels == OBJECT, segmenter, room_id,
                                            whole=mode == "cut")
        circled, crossed = circled[y0:y1, x0:x1] & L, crossed[y0:y1, x0:x1] & L

    # GrabCut in the roi: `sure` surface, `maybe` undecided with `prior` = probably surface.
    s = snap_px(shape)
    sure = np.zeros(L.shape, bool) if mode == "redraw" else B & ~free
    maybe = free.copy()
    if mode == "redraw":
        prior = free & ~obj if obj is not None else free.copy()
    elif mode == "add":
        prior = free.copy()
    else:  # cut: with objects in the loop, surface-labelled pixels stay unless they look different
        prior = free & ~obj if circled is not None else np.zeros_like(free)
    # SAM's surface (redraw / add) or object (cut) inside the loop; a cut loop with labelled
    # objects in it goes by those objects instead (the loop's centre may be on the surface).
    thing = None if circled is not None and mode == "cut" else \
        _sam_prior(segmenter, room_id, image_bgr, roi, L, B, obj if mode == "redraw" else None, mode)
    if thing is not None:
        if mode == "cut":
            prior = free & ~thing
            maybe &= ~_erode(thing, s)  # the object's interior is fixed: not surface
        else:
            prior = free & thing
            core = free & _erode(thing, s)
            sure |= core
            maybe &= ~core
    if circled is not None:
        core = free & _erode(circled, s)
        if mode == "add":
            maybe &= ~crossed  # an object the loop only crosses is never added
            sure &= ~(crossed & free)
            prior = (prior | circled) & ~crossed
            sure |= core  # a circled object goes in whole (its outline snapped)
            maybe &= ~core
        else:
            things = circled | crossed
            prior &= ~things
            maybe &= ~core  # a circled object comes out whole
            # The loop's objects are known: what is cut is them. GrabCut snaps their
            # outlines; surface farther from them stays, whatever its colour.
            keep = free & ~_dilate(things, s)
            sure |= keep
            maybe &= ~keep
    fg = _decide(image_bgr[y0:y1, x0:x1], sure, maybe, prior)

    area = shape[0] * shape[1]
    min_piece = max(1, min(MIN_PIECE_FRAC * area, MIN_PIECE_LOOP_FRAC * L.sum()))
    max_hole = MAX_HOLE_FRAC * area
    if mode == "redraw":
        new = _drop_pieces(fg & L, min_piece)
        new = _fill_holes(new, L, max_hole)
    elif mode == "add":
        new = B | (fg & free)
        new = _drop_pieces(new, min_piece, keep=B)
        new = _fill_holes(new, free, max_hole)
    else:
        lost = _dilate(free & ~fg, CUT_GROW_PX) & free
        new = B & ~lost
        new = _drop_pieces(new, min_piece, keep=~L)
    out[y0:y1, x0:x1] = new
    gated = 0
    if geo is not None and mode == "redraw":  # add is the user's own "this is surface"
        changed = out & ~base
        kept = gate_by_depth(image_bgr, out, changed, geo)
        gated = int((out & ~kept).sum())
        out = kept
    log.debug("loop %s %s: %d px loop, %d -> %d px in %.2fs (%s)", room_id or "-", mode, int(loop.sum()),
              int(base.sum()), int(out.sum()), time.perf_counter() - t, "sam" if thing is not None else "grabcut")
    if gated:
        log.debug("loop %s %s: depth gate took %d px off the plane", room_id or "-", mode, gated)
    return out


MIN_EDGE_PX = 10  # shorter edge lines are a slip of the finger
EDGE_TRIM_FRAC = 0.06  # an edge line trims the selection this far past it (of the photo's short side),
EDGE_FILL_FRAC = 0.03  # ...fills gaps up to it this deep,
EDGE_SIDE_FRAC = 0.10  # ...and looks this far either side for which side the selection is on


def apply_edge(base: np.ndarray, line) -> np.ndarray:
    """The selection (bool) with its edge along `line` (x1, y1, x2, y2, image px) made
    exactly straight: the "Edge" tool. Only beside the drawn segment (between its ends)
    anything changes. The selection's side is the one with more of it within
    EDGE_SIDE_FRAC of the line; past the line it is trimmed (up to EDGE_TRIM_FRAC away),
    and on its side the gap between the line and the selection is filled where the
    selection comes back within EDGE_FILL_FRAC (farther, it is not a gap but a doorway,
    a step: left alone). Pixels on the line belong to the selection. Ends near the
    photo's edge are snapped onto it (`snap_to_border`). Pure geometry, no model: the
    user drew where the edge is. Raises ValueError for unusable input."""
    base = np.asarray(base, bool)
    h, w = base.shape
    x1, y1, x2, y2 = (float(v) for v in line)
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
        raise ValueError("the line has no position")
    (x1, y1), (x2, y2) = snap_to_border([(x1, y1), (x2, y2)], base.shape)
    length = math.hypot(x2 - x1, y2 - y1)
    if length < MIN_EDGE_PX:
        raise ValueError("the line is too short, draw it along the whole edge")
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    short = min(h, w)
    trim, fill, side_band = EDGE_TRIM_FRAC * short, EDGE_FILL_FRAC * short, EDGE_SIDE_FRAC * short

    # Work in the segment's box grown by the widest band.
    pad = int(math.ceil(side_band)) + 1
    bx0, bx1 = max(int(min(x1, x2)) - pad, 0), min(int(max(x1, x2)) + pad + 1, w)
    by0, by1 = max(int(min(y1, y2)) - pad, 0), min(int(max(y1, y2)) + pad + 1, h)
    yy, xx = np.mgrid[by0:by1, bx0:bx1].astype(np.float64)
    t = (xx - x1) * ux + (yy - y1) * uy  # along the line, px from its start
    d = (yy - y1) * ux - (xx - x1) * uy  # across it, signed
    strip = (t >= 0) & (t <= length)
    sel = base[by0:by1, bx0:bx1]

    near = sel & strip & (np.abs(d) <= side_band)
    pos, neg = int((near & (d > 0)).sum()), int((near & (d < 0)).sum())
    if pos == neg == 0:
        raise ValueError("the line is not near the selection, draw it along the edge you want straight")
    s = d if pos >= neg else -d  # distance into the selection's side

    out = base.copy()
    crop = sel.copy()
    crop[strip & (s < 0) & (s >= -trim)] = False  # past the line: trimmed
    # The gap: per step along the line, the keep side up to the selection's nearest pixel.
    keep_side = strip & (s >= 0) & (s <= fill)
    bucket = np.floor(t).astype(np.int64)
    nb = int(math.floor(length)) + 1
    nearest = np.full(nb, np.inf)
    hit = keep_side & sel
    np.minimum.at(nearest, np.clip(bucket[hit], 0, nb - 1), s[hit])
    reach = nearest[np.clip(bucket, 0, nb - 1)]  # inf: the selection does not come back here
    crop[keep_side & (s < reach) & np.isfinite(reach)] = True
    out[by0:by1, bx0:bx1] = crop
    log.debug("edge: %.0f px line, %d px trimmed, %d px filled", length, int((base & ~out).sum()),
              int((out & ~base).sum()))
    return out


def gate_by_depth(image_bgr: np.ndarray, mask: np.ndarray, changed: np.ndarray,
                  geo: RoomGeometry) -> np.ndarray:
    """`mask` without the `changed` pixels whose MoGe point is off the selection's plane
    (a window reveal, a niche, furniture coloured like the wall), as the scan gates its
    surfaces (`coverage.depth_gate`, outlines snapped to the photo). The plane is fitted to
    the points under the whole selection, its band adapted to their noise (as the scan
    fits the floor: a small or blurry photo's points bend); without a clear plane (fewer
    than MIN_GATE_INLIERS of them on it) the mask is returned as it is. Pixels the edit
    did not change are never taken off."""
    if not changed.any() or geo.points.shape[:2] != geo.valid.shape:
        return mask
    pts = geometry.sample_points(geo.points, geo.valid, geo.stride, mask).astype(np.float64)
    res = _ransac(pts, lambda n: True, np.random.default_rng(0))
    if res is None or res[1].mean() < MIN_GATE_INLIERS:
        return mask
    fit = res[0]
    plane = ScanPlane("loop", "surface", fit.normal, fit.distance, mask, fit.band)
    gate = depth_gate(image_bgr, geo, plane, mask)
    return mask & ~(changed & (gate < 0.5))


def _roi(loop: np.ndarray, shape) -> tuple[int, int, int, int]:
    h, w = shape[:2]
    x, y, bw, bh = cv2.boundingRect(loop.astype(np.uint8))
    pad = max(MIN_PAD_BANDS * band_px(shape), int(PAD_FRAC * max(bw, bh)))
    return max(x - pad, 0), max(y - pad, 0), min(x + bw + pad, w), min(y + bh + pad, h)


def _decide(crop: np.ndarray, sure: np.ndarray, maybe: np.ndarray, prior: np.ndarray) -> np.ndarray:
    """Surface (bool, crop-sized): `sure` pixels, plus the `maybe` pixels GrabCut gives the
    surface. Large crops are cut at a lower resolution, then snapped back to the photo
    with a guided filter. Without usable colour samples the prior decides."""
    h, w = sure.shape
    fallback = sure | (maybe & prior)
    scale = min(1.0, math.sqrt(MAX_GRABCUT_PX / (h * w)))
    if scale < 1.0:
        size = (max(1, round(w * scale)), max(1, round(h * scale)))
        small = [cv2.resize(m.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST).astype(bool)
                 for m in (sure, maybe, prior)]
        img = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
        fg = _grabcut(img, (0, 0, size[0], size[1]), small[0], small[1], small[2], False)
        if fg is None:
            return fallback
        soft = cv2.resize(fg.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
        fg = guided_filter(crop, soft, radius=max(2, round(1 / scale))) >= 0.5
    else:
        fg = _grabcut(crop, (0, 0, w, h), sure, maybe, prior, False)
        if fg is None:
            return fallback
    return sure | (fg & maybe)


def _spread(m: np.ndarray, k: int) -> list[tuple[int, int]]:
    """Up to `k` points (x, y) deep inside `m` and apart: each the pixel farthest from
    both m's edge and the points already chosen."""
    if k <= 0 or not m.any():
        return []
    score = cv2.distanceTransform(np.pad(m, 1).astype(np.uint8), cv2.DIST_L2, 3)[1:-1, 1:-1]
    yy, xx = np.ogrid[: m.shape[0], : m.shape[1]]
    pts = []
    for _ in range(k):
        i = int(score.argmax())
        if score.flat[i] <= 0:
            break
        y, x = divmod(i, m.shape[1])
        pts.append((x, y))
        score = np.minimum(score, np.hypot(xx - x, yy - y))
    return pts


def _sam_prior(segmenter, room_id, image_bgr, roi, L, B, obj, mode) -> np.ndarray | None:
    """SAM 2's mask inside the loop (roi-sized bool): the surface (redraw / add) or the
    object (cut). Prompted with the loop's box, points on what is meant (redraw: inside
    the loop, off OBJECT labels; add: on the selection inside the loop; cut: the loop's
    centre) and points on what is not (redraw: OBJECT labels; cut: the selection just
    outside the loop). Of SAM's candidates the one that fills the loop best without
    running along its outline (the loop is drawn around the thing, so a candidate
    reaching the loop's line all round is the whole box). None without SAM or if SAM
    disagrees with the loop."""
    predict = getattr(segmenter, "predict_boxes", None)
    if predict is None:
        return None
    x0, y0, x1, y1 = roi
    bx, by, bw, bh = cv2.boundingRect(L.astype(np.uint8))
    box = [x0 + bx, y0 + by, x0 + bx + bw - 1, y0 + by + bh - 1]
    if mode == "redraw":
        pos = _spread(L & ~obj, 4) if obj is not None else []
        pos = pos or _spread(L, 4)
        neg = _spread(L & obj, 2) if obj is not None else []
    elif mode == "add":
        pos = _spread(L & B, 2) if (L & B).sum() >= MIN_LOOP_PX else []
        pos = pos or _spread(L, 2)
        neg = []
    else:
        pos = _spread(L, 1)
        neg = _spread(_dilate(L, band_px(image_bgr.shape)) & ~L & B, 2)
    pts = [(x0 + x, y0 + y) for x, y in pos + neg]
    lbl = [1] * len(pos) + [0] * len(neg)
    masks = predict(room_id, image_bgr, np.array([box], np.float32), np.array([pts], np.float32),
                    np.array([lbl], np.int32))
    if masks is None:  # SAM failed (e.g. out of GPU memory): GrabCut alone decides
        return None

    target = L & ~obj if obj is not None else L
    # The loop's line, except along the photo's border (a loop clipped there) and, for
    # add, across the selection (an add loop overlaps the part already selected).
    ring = L & ~_erode(L, 2)
    h, w = image_bgr.shape[:2]
    border = np.zeros((h, w), bool)
    border[:3], border[-3:], border[:, :3], border[:, -3:] = True, True, True, True
    ring &= ~border[y0:y1, x0:x1]
    if mode == "add":
        ring &= ~B
    best, best_score, best_iou = None, -1.0, 0.0
    for cand in masks[0]:
        c = cand[y0:y1, x0:x1] & L
        overlap = _iou(c, target)
        touch = (c & ring).sum() / max(ring.sum(), 1)
        score = overlap * (1.0 - touch)
        if score > best_score:
            best, best_score, best_iou = c, score, overlap
    if best is None or best_iou < MIN_SAM_IOU:
        return None
    return best


def _objects_in_loop(image_bgr: np.ndarray, loop: np.ndarray, obj: np.ndarray, segmenter,
                     room_id: str, whole: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """(circled, crossed): image-sized masks of the labelled objects inside the loop, split
    by whether the loop goes around the whole object (>= ENCLOSED_FRAC of it inside the loop
    grown by `band_px`) or only crosses it. The labels merge touching furniture (a board on
    the floor joins the cabinet behind it), so objects are told apart by SAM 2 (a point on
    each, SAM's most confident candidate that is partly OBJECT-labelled and not most of the photo);
    without SAM, and for labelled pixels SAM did not cover, by the label's connected regions.
    A crossed object counts by its labelled pixels only (SAM's outline may reach the floor),
    unless `whole` (cut: the scan may have called part of it the surface)."""
    shape = obj.shape
    near = _dilate(loop, band_px(shape))
    inside = obj & loop
    circled, crossed = np.zeros(shape, bool), np.zeros(shape, bool)

    predict = getattr(segmenter, "predict_points", None)
    seeds = _spread(inside, MAX_OBJECT_SEEDS) if predict is not None else []
    found = predict(room_id, image_bgr, np.array(seeds, np.float32)) if seeds else None
    for (x, y), (cands, scores) in zip(seeds, found or []):
        if circled[y, x] or crossed[y, x]:
            continue  # an object already found
        best, best_score = None, -1.0
        for c, score in zip(cands, scores):
            n = c.sum()
            if not c[y, x] or n > MAX_INSTANCE_FRAC * c.size or (c & obj).sum() < MIN_INSTANCE_OBJECT_FRAC * n:
                continue
            if score > best_score:  # SAM's own confidence: its largest guess often merges neighbours
                best, best_score = c, score
        if best is None:
            continue
        if (best & near).sum() >= ENCLOSED_FRAC * best.sum():
            circled |= best
        else:
            crossed |= best if whole else best & obj

    rest = inside & ~circled & ~crossed
    if rest.any():
        n, lab = cv2.connectedComponents(obj.astype(np.uint8), connectivity=8)
        ids = np.unique(lab[rest])
        size = np.bincount(lab.ravel(), minlength=n)
        within = np.bincount(lab[near & obj], minlength=n)
        enclosed = np.zeros(n, bool)
        enclosed[ids] = within[ids] >= ENCLOSED_FRAC * size[ids]
        enclosed[0] = False
        touched = np.zeros(n, bool)
        touched[ids] = True
        touched[0] = False
        circled |= enclosed[lab] & ~crossed
        crossed |= (touched & ~enclosed)[lab] & ~circled
    return circled, crossed


def _drop_pieces(m: np.ndarray, min_px: float, keep: np.ndarray | None = None) -> np.ndarray:
    """`m` without its components smaller than `min_px`, except those touching `keep`."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    drop = stats[:, cv2.CC_STAT_AREA] < min_px
    drop[0] = False
    if keep is not None:
        drop[np.unique(lab[keep & m])] = False
    return m & ~drop[lab] if drop.any() else m


def _fill_holes(m: np.ndarray, where: np.ndarray, max_px: float) -> np.ndarray:
    """`m` with its enclosed holes up to `max_px` filled, only at `where` pixels (holes
    reaching beyond `where` or the crop's border stay)."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats((~m).astype(np.uint8), connectivity=4)
    fill = stats[:, cv2.CC_STAT_AREA] <= max_px
    fill[0] = False
    fill[np.unique(lab[~where & ~m])] = False
    edge = np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    fill[np.unique(edge)] = False
    return m | fill[lab] if fill.any() else m
