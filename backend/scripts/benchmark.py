"""The real-room benchmark: today's scan, from the photo, against rooms a person corrected.

A fine-tune, another model or a changed threshold is only better if it is better on
real rooms, so this is the judge. Each room in it is ground truth that a person made
with the app's own editor: every surface of the room fixed ("Fix a surface") until it
is right, then frozen here with `--add`.

    storage/benchmark/
        rooms/{room_id}/
            image.jpg          the photo
            geometry.npz       its depth points (the scan needs them; MoGe is not re-run)
            gt_floor.png       the corrected surfaces, one mask per kind (255 = the surface):
            gt_wall.png          every wall together; the countertop's top and every
            gt_countertop.png    front face of it together
            meta.json          where it came from, when, the scan version it was fixed on
        results/{time}.json    one --run: the switches it ran with and every number

`--run` scans each photo exactly as an upload does (the label model's classes, the
layout, SAM, coverage), in memory: nothing of the room is written. Per kind it reports
  iou          the scan's surface against the truth
  missed       % of the true surface the scan left without tile
  extra        tile where the truth has none of this kind, % of the photo
  boundary_f   how well the outline lies on the true one (within 3 px)
and for the whole photo `tile_on_object`: % of the pixels that are no surface at all
which got tile (the worst error: the scan must err towards objects).

`wall_bare` is the share of the wall-labelled pixels the scan leaves under no surface
(`pipeline/leftover.py`), and `leftovers` says why, one reason per bare piece (`REASONS`): it
is how the switches that tile such wall are judged (`MARBLE_WALL_MIN_BAND`,
`MARBLE_WALL_LEFTOVERS`). It is read off the scan, not the truth, so it moves when a
switch does even where the truth has no wall there; `scripts/bare_walls.py` is the same
number over the stored scans, with no model.

`wall_pieces` is what the room view shows of the plain walls, in pieces (`pipeline/pieces.py`'s
`scattered`, on the drawn outlines with every surface laid): `pieces` the pieces beyond one a
wall, `apart` those of them that are not the wall (a speck, or a piece the floor's or another
wall's tile cuts off from it: a wall seen on both sides of a pillar is not apart), `px` their
pixels, `share` those over the walls' seen pixels (`wall apart` in --compare). It is read off the
picture, whether or not the truth has wall there; with `MARBLE_WALL_PIECES` on the scan and the
room view take such pieces out, and what is left is a wall a person made.

Every wrong pixel is also charged to a stage: `label` when the label model's own code
was already wrong there (a missed floor pixel it called OBJECT), else `after_label`
(the label was right and the layout / object cut / depth gate / straightening lost or
added it). That says whether to train the label model or to fix a later step.

The edge measures (`measures`, per room), each on the scan's alphas (`scan`) and on the
alphas the room view draws (`drawn`: `services.drawing.drawn_outlines`, the worktops
through `countertop.render_worktop`, exactly as `POST .../compose` draws them):
  outline        F-score of the outline within 1, 2 and 3 px (1 px is information only)
  seam           how far the floor's drawn edge is from the truth's floor/wall seam (px,
                 median and 90th percentile over the seam's pixels)
  gap            share of the seam's pixels with a pixel the truth tiles, left bare, within 2 px
  climb          floor tile on the truth's wall near the seam, in px of height
  halo           untiled weight in the ring around the label model's own objects, plus the
                 object pixels a person said are surface (px per megapixel)
  rim            `scripts/edge_acceptance.py`'s untiled ring outside the scan's final objects
                 (px per megapixel): it falls when objects grow, the halo does not
  object_eroded  pixels of the label model's object, eroded 1 px, that got tile (px per MP)
Every edge number is given over all truth edges (`all`) and over the edges a person drew
(`drawn`: the truth's outline within 1 px of what their add, cut or edge loops changed,
`app.benchmark.person_drawn`), with the count of those pixels; below MIN_JUDGED_PX it is
None ("too few to judge"). Summaries are medians over the rooms and, in `--compare`, the
counts of rooms that moved: never one total a single room dominates.

`--split holdout` / `--split tuning` scores only the rooms `benchmark_holdout.json` puts
in that half (12 rooms nothing is tuned on, and the rest); `--split countertop` the test
kitchens `scripts/split_countertop.py` drew. `--gate OLD NEW` (two --run results; given twice,
for `--split countertop` and `--split holdout`) says whether a new label model may be used
(`gate`): PASS, or FAIL and exit code 1 with the reasons. `--timing` also times every
step of an upload in memory (the depth model, the label model, the scan's steps, the
lighting model, the drawn outlines): run it with nothing else on the GPU.

    cd backend
    .venv/Scripts/python scripts/benchmark.py --list              # rooms with hand fixes
    .venv/Scripts/python scripts/benchmark.py --add 52bbcb6bf4f14932
    .venv/Scripts/python scripts/benchmark.py --run [--split holdout] [--timing]
    MARBLE_LABEL_MODEL=storage/models/oneformer-finetuned-... .venv/Scripts/python scripts/benchmark.py --run
    .venv/Scripts/python scripts/benchmark.py --compare results/A.json results/B.json
    .venv/Scripts/python scripts/benchmark.py --gate OLD-countertop.json NEW-countertop.json --gate OLD-holdout.json NEW-holdout.json

Run it with nothing else on the GPU (no tests, no server): see CLAUDE.md's 6 GB note.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.benchmark import KINDS, SURFACE_KIND, freeze, kind_masks, person_drawn, scan_fingerprint  # noqa: E402
from app.pipeline import leftover, pieces, scan  # noqa: E402
from app.pipeline.labels import COUNTERTOP, FLOOR, OBJECT, WALL  # noqa: E402

KIND_CODES = {"floor": FLOOR, "wall": WALL, "countertop": COUNTERTOP}
BOUNDARY_PX = 3
SECRET_WORDS = ("PASSWORD", "SECRET", "KEY", "TOKEN", "DATABASE", "DSN")  # a database address carries its password
HOLDOUT_FILE = Path(__file__).resolve().with_name("benchmark_holdout.json")
COUNTERTOP_HOLDOUT_FILE = HOLDOUT_FILE.with_name("countertop_holdout.json")
SPLITS = ("all", "holdout", "tuning", "countertop")


def _read_mask(p: Path) -> np.ndarray:
    m = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
    if m is None:
        raise FileNotFoundError(p)
    return m >= 128


# ------------------------------------------------------------------ metrics

def _boundary(m: np.ndarray) -> np.ndarray:
    if not m.any():
        return m
    eroded = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8), borderType=cv2.BORDER_REPLICATE)
    return m & ~eroded.astype(bool)


def boundary_f(pred: np.ndarray, truth: np.ndarray, px: int = BOUNDARY_PX) -> float:
    """F-score of the outlines: a boundary pixel counts when the other outline is within `px`."""
    bp, bt = _boundary(pred), _boundary(truth)
    if not bp.any() and not bt.any():
        return 1.0
    if not bp.any() or not bt.any():
        return 0.0
    dt = cv2.distanceTransform((~bt).astype(np.uint8), cv2.DIST_L2, 3)
    dp = cv2.distanceTransform((~bp).astype(np.uint8), cv2.DIST_L2, 3)
    precision = float((dt[bp] <= px).mean())
    recall = float((dp[bt] <= px).mean())
    return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)


def score_room(truth: dict[str, np.ndarray], pred: dict[str, np.ndarray], codes: np.ndarray) -> dict:
    """The numbers of one room. `codes` is the label model's own output (before the scan
    changed any pixel), which decides whether a wrong pixel is the label model's fault."""
    n = codes.size
    kinds = {}
    for k in KINDS:
        t, p = truth[k], pred[k]
        if not t.any() and not p.any():
            continue
        missed, extra = t & ~p, p & ~t
        said_k = codes == KIND_CODES[k]
        kinds[k] = {
            "iou": float((t & p).sum() / max((t | p).sum(), 1)),
            "missed": float(missed.sum() / max(t.sum(), 1)),
            "extra": float(extra.sum() / n),
            "boundary_f": boundary_f(p, t),
            "truth_px": int(t.sum()),
            # a missed pixel is the label model's when it did not call it this kind;
            # an extra one when it did
            "missed_label_px": int((missed & ~said_k).sum()),
            "missed_after_label_px": int((missed & said_k).sum()),
            "extra_label_px": int((extra & said_k).sum()),
            "extra_after_label_px": int((extra & ~said_k).sum()),
        }
    no_surface = ~(truth["floor"] | truth["wall"] | truth["countertop"])
    tiled = pred["floor"] | pred["wall"] | pred["countertop"]
    return {"kinds": kinds,
            "tile_on_object": float((tiled & no_surface).sum() / max(no_surface.sum(), 1))}


# ------------------------------------------------------------------ the edge measures
#
# Today's truth is mostly the scan's own outline (a fix starts from it and keeps it
# wherever nobody drew), so a sharper method scores worse against it along most edges.
# Every edge number is therefore also given over the edges a person drew.

OUTLINE_PX = (1, 2, 3)  # the outline score's tolerances; 1 px is information only
MIN_JUDGED_PX = 100  # fewer truth-edge pixels drawn by a person than this: too few to judge
GAP_PX = 2  # a seam pixel is a gap when a pixel the truth tiles, left bare, is this near
CLIMB_REACH_PX = 20  # floor tile on the truth's wall this near the seam is a climb
RING_PX = 4  # the rim / halo around an object (scripts/edge_acceptance.py's ring)
SURFACE_CODES = (FLOOR, WALL, COUNTERTOP)
COMPOSITE = {"floor": 1, "wall": 2, "countertop": 3}  # the drawing order: a later kind covers an earlier one


def _disk(r: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _dist(mask: np.ndarray) -> np.ndarray:
    """Every pixel's distance to the nearest pixel of `mask` (inf everywhere when it is empty)."""
    if not mask.any():
        return np.full(mask.shape, np.inf, np.float32)
    return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)


def _nearest_in(mask: np.ndarray, subset: np.ndarray) -> np.ndarray:
    """For every pixel: whether the pixel of `mask` nearest to it is one of `subset`."""
    if not (mask & subset).any():
        return np.zeros(mask.shape, bool)
    _, lab = cv2.distanceTransformWithLabels((~mask).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_5,
                                             labelType=cv2.DIST_LABEL_PIXEL)
    lut = np.zeros(int(lab.max()) + 1, bool)
    lut[lab[mask & subset]] = True
    return lut[lab]


def _f(precision: np.ndarray, recall: np.ndarray) -> float:
    """F of two hit arrays (an empty one scores 0)."""
    if not precision.size or not recall.size:
        return 0.0
    p, r = float(precision.mean()), float(recall.mean())
    return 0.0 if p + r == 0 else 2 * p * r / (p + r)


def outline_scores(pred: np.ndarray, truth: np.ndarray, drawn: np.ndarray) -> dict:
    """The outline's F within 1, 2 and 3 px, over every truth edge (`all`) and over the
    edges a person drew (`drawn`, with `drawn_px`; None when too few to judge). On the drawn
    edges recall is over the drawn truth-edge pixels and precision over the predicted edge
    pixels whose nearest truth-edge pixel is a drawn one."""
    bp, bt = _boundary(pred), _boundary(truth)
    bt_d = bt & drawn
    n_d = int(bt_d.sum())
    out = {"all": {}, "drawn": {}, "drawn_px": n_d, "judged": n_d >= MIN_JUDGED_PX}
    if not bp.any() and not bt.any():
        out["all"] = {f"{px}px": 1.0 for px in OUTLINE_PX}
        out["drawn"] = {f"{px}px": None for px in OUTLINE_PX}
        return out
    dt, dp = _dist(bt), _dist(bp)
    bp_d = bp & _nearest_in(bt, bt_d)
    for px in OUTLINE_PX:
        out["all"][f"{px}px"] = _f(dt[bp] <= px, dp[bt] <= px)
        out["drawn"][f"{px}px"] = _f(dt[bp_d] <= px, dp[bt_d] <= px) if out["judged"] else None
    return out


def composite(masks: dict[str, np.ndarray]) -> np.ndarray:
    """One code per pixel, as the room view shows it: 0 bare, 1 floor, 2 wall, 3 countertop
    (drawn in that order, so a later kind covers an earlier one)."""
    out = np.zeros(next(iter(masks.values())).shape, np.uint8)
    for k in KINDS:
        out[masks[k]] = COMPOSITE[k]
    return out


def _seam_block(dist: np.ndarray, gap: np.ndarray, bare_px: float, climb_px: int, n: int) -> dict:
    """The seam's numbers over `n` seam pixels (their distances, their gap hits, the bare
    weight and the climb's pixels charged to them)."""
    out = {"px": n, "judged": n >= MIN_JUDGED_PX, "median": None, "p90": None, "gap": None,
           "gap_width": None, "climb": None}
    if not n:
        return out
    finite = np.isfinite(dist)
    if finite.all():  # no floor drawn at all: no edge to measure
        out["median"], out["p90"] = float(np.median(dist)), float(np.percentile(dist, 90))
    out["gap"] = float(gap.mean())
    out["gap_width"] = float(bare_px / n)
    out["climb"] = float(climb_px / n)
    return out


def seam_scores(truth: dict[str, np.ndarray], pred: dict[str, np.ndarray], drawn: np.ndarray,
                tiled: np.ndarray | None = None) -> dict | None:
    """The floor's line against the wall. The seam is the truth's floor pixels that touch its
    wall (in the room view's composite).

    - `median` / `p90`: how far each seam pixel is from the predicted floor's edge, px;
    - `gap`: the share of seam pixels with a pixel the truth tiles but the prediction leaves
      bare within GAP_PX (a visible strip of photo between floor and wall). Bare is less
      than half tiled in all (`tiled`: every surface's alpha added up; without it, no kind's
      mask): two soft edges of 0.45 each meet without a gap. `gap_width` (information): the
      untiled weight of the truth's surface within CLIMB_REACH_PX of the seam, per seam
      pixel, so a hairline (under 1 px) and a strip (its width) can be told apart;
    - `climb`: floor tile shown on the truth's wall within CLIMB_REACH_PX of the seam, in px per
      seam pixel: the height the floor climbs up the wall.

    `all` over the whole seam; `drawn` over the seam pixels a person drew (`drawn`: within
    1 px of the floor's or the wall's edits), the climb charged to its nearest seam pixel.
    None when the truth has no seam."""
    tc, pc = composite(truth), composite(pred)
    seam = (tc == COMPOSITE["floor"]) & cv2.dilate((tc == COMPOSITE["wall"]).astype(np.uint8),
                                                    np.ones((3, 3), np.uint8)).astype(bool)
    if not seam.any():
        return None
    dist = _dist(_boundary(pc == COMPOSITE["floor"]))[seam]
    untiled = (pc == 0).astype(np.float32) if tiled is None else 1.0 - np.clip(tiled, 0, 1)
    gap = (_dist((tc > 0) & (untiled > 0.5)) <= GAP_PX)[seam]
    near = _dist(seam) <= CLIMB_REACH_PX
    bare = np.where((tc > 0) & near, untiled, 0.0)
    climb = (pc == COMPOSITE["floor"]) & (tc == COMPOSITE["wall"]) & near
    on_d = drawn[seam]
    to_d = _nearest_in(seam, seam & drawn)  # charged to a seam pixel a person drew
    return {"all": _seam_block(dist, gap, float(bare.sum()), int(climb.sum()), int(seam.sum())),
            "drawn": _seam_block(dist[on_d], gap[on_d], float(bare[to_d].sum()), int((climb & to_d).sum()),
                                 int(on_d.sum()))}


def untiled_weight(label_map: np.ndarray, tiled: np.ndarray, roi=None, pad: int = RING_PX + 2) -> float:
    """The not-yet-tiled weight of surface pixels within RING_PX outside the scan's objects:
    the sum of 1 - `tiled` (every surface's alpha but the ceiling's, added up) over the ring's
    pixels that `label_map` calls floor, wall or countertop. `roi` (x0, y0, x1, y1): only the
    objects in that box (with `pad`), as `scripts/edge_acceptance.py` measures one object."""
    h, w = label_map.shape
    if roi is None:
        x0, y0, x1, y1 = 0, 0, w, h
    else:
        x0, y0, x1, y1 = roi
        x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
    obj = label_map[y0:y1, x0:x1] == OBJECT
    ring = cv2.dilate(obj.astype(np.uint8), _disk(RING_PX)).astype(bool) & ~obj
    ring &= np.isin(label_map[y0:y1, x0:x1], SURFACE_CODES)
    return float((1.0 - np.clip(tiled[y0:y1, x0:x1], 0, 1))[ring].sum())


def object_scores(codes: np.ndarray, final_labels: np.ndarray | None, truth_tiled: np.ndarray,
                  tiled: np.ndarray) -> dict:
    """The rim of old surface around objects, and its counterweight.

    - `halo`: untiled weight (1 - `tiled`) over the ring within RING_PX outside the *label
      model's* objects (`codes`) on what it called surface, plus the object pixels within
      RING_PX of its outline that the truth tiles (a person said they are surface: the
      label model's own halo). Anchored on the label model's outline, so growing the scan's
      objects cannot lower it.
    - `rim`: `scripts/edge_acceptance.py`'s ring, outside the scan's *final* objects.
    - `object_eroded`: pixels of the label model's objects, eroded 1 px, that got tile.
    Per megapixel of the photo (`*_px`: the raw counts); `per_object`: the halo of each of
    the label model's objects that has one."""
    mp = codes.size / 1e6
    obj = codes == OBJECT
    untiled = 1.0 - np.clip(tiled, 0, 1)
    ring = cv2.dilate(obj.astype(np.uint8), _disk(RING_PX)).astype(bool) & ~obj & np.isin(codes, SURFACE_CODES)
    inside = obj & ~cv2.erode(obj.astype(np.uint8), _disk(RING_PX)).astype(bool) & truth_tiled
    halo_zone = ring | inside
    halo_px = float(untiled[halo_zone].sum())
    per_object = []
    if obj.any() and halo_zone.any():
        n, comp, stats, _ = cv2.connectedComponentsWithStats(obj.astype(np.uint8), connectivity=8)
        _, lab = cv2.distanceTransformWithLabels((~obj).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_5,
                                                 labelType=cv2.DIST_LABEL_PIXEL)
        lut = np.zeros(int(lab.max()) + 1, np.int32)
        lut[lab[obj]] = comp[obj]
        owner = lut[lab]  # every pixel's nearest object
        weights = np.bincount(owner[halo_zone], weights=untiled[halo_zone], minlength=n)
        for i in np.nonzero(weights >= 1.0)[0]:
            if i == 0:
                continue
            x, y, w, h, area = (int(v) for v in stats[i])
            per_object.append({"box": [x, y, x + w, y + h], "label_px": area, "halo": round(float(weights[i]), 1)})
    rim_px = untiled_weight(final_labels, tiled) if final_labels is not None else None
    eroded = cv2.erode(obj.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & (tiled >= 0.5)
    return {"halo": halo_px / mp, "halo_px": halo_px,
            "rim": None if rim_px is None else rim_px / mp, "rim_px": rim_px,
            "object_eroded": float(eroded.sum()) / mp, "object_eroded_px": int(eroded.sum()),
            "objects": len(per_object), "per_object": per_object}


Alphas = list[tuple[str, np.ndarray]]  # (the benchmark's kind, a surface's float alpha)


def masks_of(alphas: Alphas, shape) -> dict[str, np.ndarray]:
    """One bool mask per kind (alpha >= 0.5), like `app.benchmark.kind_masks`."""
    out = {k: np.zeros(shape, bool) for k in KINDS}
    for k, a in alphas:
        if a.shape == tuple(shape):
            out[k] |= a >= 0.5
    return out


def tiled_of(alphas: Alphas, shape) -> np.ndarray:
    """Every surface's alpha added up (the ceiling is never in `alphas`)."""
    out = np.zeros(shape, np.float32)
    for _, a in alphas:
        if a.shape == tuple(shape):
            out += np.asarray(a, np.float32)
    return out


def measure(truth: dict[str, np.ndarray], alphas: Alphas, codes: np.ndarray, final_labels: np.ndarray | None,
            drawn: dict[str, np.ndarray]) -> dict:
    """The edge measures of one room for one set of alphas (the scan's, or the drawn ones).
    `codes`: the label model's own output; `final_labels`: the scan's labels after its own
    steps; `drawn`: per kind, the pixels within 1 px of a person's edits."""
    shape = codes.shape
    pred = masks_of(alphas, shape)
    kinds = {}
    for k in KINDS:
        if truth[k].any() or pred[k].any():
            kinds[k] = {"outline": outline_scores(pred[k], truth[k], drawn[k])}
    truth_tiled = truth["floor"] | truth["wall"] | truth["countertop"]
    tiled = tiled_of(alphas, shape)
    return {"kinds": kinds, "seam": seam_scores(truth, pred, drawn["floor"] | drawn["wall"], tiled),
            "objects": object_scores(codes, final_labels, truth_tiled, tiled)}


# ------------------------------------------------------------------ the room as the app draws it

def wall_planes_in_memory(room_scan: scan.RoomScan, geo) -> dict:
    """The plain walls' planes the room view seams their corners with: what
    `services.geometry_cache.wall_frames` gives the compose (the floor refitted from the
    scan's labels, `geometry_cache.room_down`, then `level.wall_planes`), for a scan that
    was never saved. `tests/test_benchmark.py` holds the two equal."""
    from app.pipeline import labels, layout, level

    if geo is None or room_scan.labels is None or not any(
            s.kind == "wall" and not s.group for s in room_scan.surfaces):
        return {}
    pts = layout._class_points(room_scan.labels, labels.FLOOR, geo)
    fit = layout._fit_floor(pts, np.random.default_rng(0)) if len(pts) >= layout.MIN_POINTS else None
    if fit is None:
        return {}
    return level.wall_planes(room_scan.surfaces, geo, fit.normal)


def drawn_surfaces(room_scan: scan.RoomScan) -> list:
    """The scan's surfaces a tile can be laid on, in the order the room view draws them
    (`drawn_alphas` returns one alpha per surface, in this order)."""
    from app.products import PRODUCT_SURFACE
    from app.services import drawing

    return sorted((s for s in room_scan.surfaces if s.kind in PRODUCT_SURFACE), key=drawing.render_key)


def wall_pieces(room_scan: scan.RoomScan, drawn: Alphas) -> dict:
    """What the room view shows of the plain walls, in pieces (`pieces.scattered`): `drawn` as
    `drawn_alphas` gives it, every surface laid. A wall a later surface covers in part is counted
    by what is seen of it."""
    surfaces = drawn_surfaces(room_scan)
    plain = {s.id for s in surfaces if s.kind == "wall" and not s.group}
    return pieces.scattered([(s.id, alpha) for s, (_, alpha) in zip(surfaces, drawn)], plain,
                            plain | {s.id for s in surfaces if s.kind == "floor"})


def drawn_alphas(room_scan: scan.RoomScan, photo: np.ndarray, geo, skirting: str | None = None) -> Alphas:
    """Every surface's alpha as the room view draws it with every surface laid: the plain
    walls and the floor through `services.drawing.drawn_outlines` (the compose's own
    call, with the skirting's setting: None as with `MARBLE_SKIRTING` off, "on" / "off" as
    the request's; with every surface laid the two draw the same outlines: the walls closed
    down to their floor line, the floor under them), a clad object's faces as stored, each
    worktop through `countertop.render_worktop`.
    The slab is drawn at the thickness the truth's face was cut at (the scan's own band,
    `layout.SLAB_BAND_MM`), square, its front where the photo's is
    (`config.EDGE_REFERENCE_OVERHANG_MM`): a product's thinner slab would score its
    thickness, not the drawing. The room is unmeasured (scale 1)."""
    from app.pipeline import config, countertop, layout, straighten
    from app.services import drawing

    surfaces = drawn_surfaces(room_scan)
    lines = straighten.photo_lines(photo)
    outlines = drawing.drawn_outlines(room_scan, surfaces, photo, lines, wall_planes_in_memory(room_scan, geo), geo,
                                      skirting)
    drawn: dict[str, np.ndarray] = {}

    def record(img, surf, alpha, gain, cov):
        drawn[surf.id] = alpha
        return img

    spec = countertop.SlabSpec(layout.SLAB_BAND_MM, config.EDGE_REFERENCE_OVERHANG_MM, "square")
    by_id = {s.id: s for s in surfaces}
    canvas = photo.copy()
    for surf in surfaces:
        if surf.id in drawn:
            continue
        if surf.kind in ("countertop", "counter_edge"):  # as the compose draws a worktop
            top_id = surf.id if surf.kind == "countertop" else countertop.top_id_of(surf.id)
            top = by_id.get(top_id) if top_id else None
            faces = [s for s in surfaces if s.kind == "counter_edge" and countertop.top_id_of(s.id) == top_id]
            canvas = countertop.render_worktop(
                canvas, photo, top, faces, spec, record, render_top=top is not None,
                label_map=room_scan.labels, geo=geo, lines=lines, covered=drawing.covered(room_scan.labels, photo.shape[:2]),
                not_this=lambda kind: drawing.not_this_surface(room_scan.labels, kind))
            for s in faces + ([top] if top is not None else []):
                drawn.setdefault(s.id, np.zeros(photo.shape[:2], np.float32))  # a face with no band
        elif surf.group:  # a clad object's face: stored straightened
            drawn[surf.id] = surf.alpha
        else:
            drawn[surf.id] = outlines[surf.id]
    return [(SURFACE_KIND[s.kind], drawn[s.id]) for s in surfaces]


def scan_alphas(room_scan: scan.RoomScan) -> Alphas:
    return [(SURFACE_KIND[s.kind], s.alpha) for s in room_scan.surfaces if s.kind in SURFACE_KIND]


# ------------------------------------------------------------------ summaries

def _median(values) -> float | None:
    v = [x for x in values if x is not None]
    return float(np.median(v)) if v else None


def summarise(rooms: dict[str, dict]) -> dict:
    """Mean of every number per kind over the rooms that have the kind (and the IoU's
    median), and the stages' share of the wrong pixels (summed over every room); the edge
    measures as medians over the rooms, with the count of rooms each median is over."""
    out = {"rooms": len(rooms), "kinds": {}}
    for k in KINDS:
        per = [r["kinds"][k] for r in rooms.values() if k in r["kinds"]]
        if not per:
            continue
        row = {m: float(np.mean([x[m] for x in per])) for m in ("iou", "missed", "extra", "boundary_f")}
        row["iou_median"] = float(np.median([x["iou"] for x in per]))
        label = sum(x["missed_label_px"] + x["extra_label_px"] for x in per)
        after = sum(x["missed_after_label_px"] + x["extra_after_label_px"] for x in per)
        row["rooms"] = len(per)
        row["wrong_px_label_share"] = float(label / max(label + after, 1))
        row["wrong_px"] = int(label + after)
        out["kinds"][k] = row
    out["tile_on_object"] = float(np.mean([r["tile_on_object"] for r in rooms.values()])) if rooms else 0.0
    # a result written before the bare wall was counted has neither
    bare = [r for r in rooms.values() if "wall_bare" in r]
    if bare:
        out["wall_bare"] = _median(r["wall_bare"] for r in bare)
        reasons: dict[str, int] = {}
        for r in bare:
            for p in r.get("leftovers") or []:
                reasons[p["reason"]] = reasons.get(p["reason"], 0) + 1
        out["leftovers"] = reasons
    # a result written before the walls' pieces were counted has none
    apart = [r["wall_pieces"] for r in rooms.values() if "wall_pieces" in r]
    if apart:
        out["wall_pieces"] = {"rooms": sum(1 for w in apart if w["apart"]), "of": len(apart),
                              "apart": sum(w["apart"] for w in apart), "px": sum(w["px"] for w in apart),
                              "walls": sum(w["walls"] for w in apart),
                              "pieces": sum(w.get("pieces", w["apart"]) for w in apart)}
    measured = [r["measures"] for r in rooms.values() if "measures" in r]
    if measured:
        out["measures"] = {v: _summarise_variant([m[v] for m in measured if isinstance(m.get(v), dict)
                                                  and "error" not in m[v]])
                           for v in ("scan", "drawn")}
    return out


def _summarise_variant(rooms: list[dict]) -> dict:
    out: dict = {"outline": {}, "seam": {}, "objects": {}}
    for k in KINDS:
        per = [r["kinds"][k]["outline"] for r in rooms if k in r["kinds"]]
        if per:
            judged = [o for o in per if o["judged"]]
            out["outline"][k] = {
                "all": {**{f"{px}px": _median(o["all"][f"{px}px"] for o in per) for px in OUTLINE_PX},
                        "rooms": len(per)},
                "drawn": {**{f"{px}px": _median(o["drawn"][f"{px}px"] for o in judged) for px in OUTLINE_PX},
                          "rooms": len(judged), "too_few": len(per) - len(judged)}}
    for part in ("all", "drawn"):
        blocks = [r["seam"][part] for r in rooms if r.get("seam") and r["seam"][part]["px"]]
        blocks = [b for b in blocks if b["judged"]] if part == "drawn" else blocks
        out["seam"][part] = {m: _median(b[m] for b in blocks) for m in ("median", "p90", "gap", "gap_width", "climb")}
        out["seam"][part]["rooms"] = len(blocks)
    objs = [r["objects"] for r in rooms]
    out["objects"] = {m: _median(o[m] for o in objs) for m in ("halo", "rim", "object_eroded")}
    out["objects"]["rooms"] = len(objs)
    return out


def room_values(room: dict) -> dict[str, float]:
    """One room's edge measures as flat named numbers (`variant kind measure`), for --compare:
    only the numbers the room has (a drawn number too few to judge is left out)."""
    out = {}
    for v, m in (room.get("measures") or {}).items():
        if not isinstance(m, dict) or "error" in m:
            continue
        for k, km in m["kinds"].items():
            o = km["outline"]
            for px in OUTLINE_PX:
                out[f"{v} {k} outline {px}px all"] = o["all"][f"{px}px"]
                if o["judged"]:
                    out[f"{v} {k} outline {px}px drawn"] = o["drawn"][f"{px}px"]
        for part in ("all", "drawn"):
            b = (m.get("seam") or {}).get(part)
            if b and b["px"] and (part == "all" or b["judged"]):
                for name in ("median", "gap", "climb"):
                    if b[name] is not None:
                        out[f"{v} seam {name} {part}"] = b[name]
        for name in ("halo", "rim", "object_eroded"):
            if m["objects"][name] is not None:
                out[f"{v} {name}"] = m["objects"][name]
    # the room's own numbers, not a variant's (and a result from before the bare wall has no `wall_bare`)
    wall = (room.get("kinds") or {}).get("wall") or {}
    out["wall bare"] = room.get("wall_bare")
    out["wall missed"] = wall.get("missed")
    out["wall extra"] = wall.get("extra")
    out["tile on object"] = room.get("tile_on_object")
    out["wall apart"] = (room.get("wall_pieces") or {}).get("share")
    return {k: float(x) for k, x in out.items() if x is not None}


# how far a room's number must move to count as moved, and whether up is better
TOLERANCE = {"outline": 0.005, "seam median": 0.25, "gap": 0.005, "climb": 0.1,
             "halo": 20.0, "rim": 20.0, "object_eroded": 5.0,
             "wall bare": 0.01, "wall missed": 0.01, "wall extra": 0.002, "tile on object": 0.002,
             "wall apart": 0.002}
HIGHER_IS_BETTER = ("outline",)


def _rule(name: str) -> tuple[float, bool]:
    for key, tol in TOLERANCE.items():
        if key in name:
            return tol, any(h in name for h in HIGHER_IS_BETTER)
    return 0.0, False


def moved(a: dict, b: dict) -> dict[str, dict]:
    """Per measure, over the rooms in both runs that have it: the medians, and how many
    rooms got better, worse or stayed (within TOLERANCE)."""
    common = sorted(set(a["rooms"]) & set(b["rooms"]))
    va = {r: room_values(a["rooms"][r]) for r in common}
    vb = {r: room_values(b["rooms"][r]) for r in common}
    names = sorted({n for r in common for n in va[r]} & {n for r in common for n in vb[r]})
    out = {}
    for n in names:
        rooms = [r for r in common if n in va[r] and n in vb[r]]
        tol, up = _rule(n)
        better = worse = 0
        for r in rooms:
            d = vb[r][n] - va[r][n]
            if abs(d) > tol:
                better, worse = (better + 1, worse) if (d > 0) == up else (better, worse + 1)
        out[n] = {"a": _median(va[r][n] for r in rooms), "b": _median(vb[r][n] for r in rooms),
                  "rooms": len(rooms), "better": better, "worse": worse, "same": len(rooms) - better - worse}
    return out


# ------------------------------------------------------------------ the benchmark's rooms

def bench_root() -> Path:
    from app import benchmark

    return benchmark.root()


def load_truth(d: Path) -> dict[str, np.ndarray]:
    return {k: _read_mask(d / f"gt_{k}.png") for k in KINDS}


ScanFn = Callable[..., tuple[scan.RoomScan, np.ndarray]]


def app_scan(room_id: str, photo: np.ndarray, geo, times: dict | None = None) -> tuple[scan.RoomScan, np.ndarray]:
    """The upload's scan (`services.scanning.scan_room`) without saving anything: the scan and the
    label model's own codes. `times`, when given, gets the label model's seconds."""
    from app.pipeline import labels, objects

    labeler = labels.get_labeler()
    if labeler is None:
        raise SystemExit("the label model is not available: the benchmark needs it")
    t = time.perf_counter()
    label_full = getattr(labeler, "label_full", None)
    codes, hints = label_full(photo) if label_full else (labeler.label(photo), None)
    if times is not None:
        times["label"] = time.perf_counter() - t
    codes = np.asarray(codes).copy()  # the scan relabels its own copy's pixels
    result = scan.scan_room(photo, codes.copy(), geo, geo.focal_px,
                            objects.get_refiner(f"benchmark-{room_id}"), hints=hints)
    return result, codes


class _ScanSteps(logging.Handler):
    """Picks the scan's own step timings out of its log line (`scan.scan_room`)."""

    def __init__(self):
        super().__init__(logging.INFO)
        self.steps: dict[str, float] = {}

    def emit(self, record):
        if isinstance(record.msg, str) and record.msg.startswith("scan: planes") and len(record.args) >= 4:
            self.steps = dict(zip(("planes", "objects", "alphas", "quads"), map(float, record.args[:4])))


def upload_models(photo: np.ndarray, times: dict) -> None:
    """Time the upload's two other models on the photo, in memory (nothing is kept): the
    depth model (`scanning.estimate_geometry`) and the lighting (`scanning.decompose_room`)."""
    from app.pipeline import depth, intrinsic

    est = depth.get_estimator()
    if est is not None:
        t = time.perf_counter()
        est.estimate(photo, None)
        times["depth"] = time.perf_counter() - t
    dec = intrinsic.get_decomposer()
    if dec is not None:
        t = time.perf_counter()
        dec.shading(photo)
        times["shading"] = time.perf_counter() - t


def switches() -> dict[str, str]:
    """The run's MARBLE_* settings (never a secret: a key that names one is left out, and the
    credentials of an address in a value that is kept are masked, `scheme://***@host`)."""
    return {k: re.sub(r"(://)[^/@\s]*@", r"\1***@", v) for k, v in sorted(os.environ.items())
            if k.startswith("MARBLE_") and not any(w in k for w in SECRET_WORDS)}


def load_holdout(path: Path = HOLDOUT_FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def split_rooms(split: str, path: Path = HOLDOUT_FILE) -> set[str] | None:
    """The rooms of a split (`all`: None, every room)."""
    if split == "all":
        return None
    if split == "countertop":
        if not COUNTERTOP_HOLDOUT_FILE.exists():
            raise SystemExit("the test kitchens are not drawn yet: run scripts/split_countertop.py")
        return set(load_holdout(COUNTERTOP_HOLDOUT_FILE)["holdout"])
    h = load_holdout(path)
    held = set(h["holdout"])
    return held if split == "holdout" else set(h["rooms"]) - held


def choose_holdout(rooms, kitchens, missed_kitchens, edge_rooms, seed: int, size: int) -> list[str]:
    """The holdout's rule (`benchmark_holdout.json` says it in words): the edge rooms never;
    the missed kitchens, the other kitchens and the other rooms each in proportion
    (`size` of the eligible rooms, rounded), each group sorted then shuffled with `seed`."""
    edge = set(edge_rooms)
    eligible = [r for r in sorted(rooms) if r not in edge]
    groups = [[r for r in eligible if r in set(missed_kitchens)],
              [r for r in eligible if r in set(kitchens) and r not in set(missed_kitchens)],
              [r for r in eligible if r not in set(kitchens)]]
    rng = np.random.default_rng(seed)
    out: list[str] = []
    for i, g in enumerate(groups):
        n = round(len(g) * size / len(eligible)) if i < len(groups) - 1 else size - len(out)
        out += [g[j] for j in rng.permutation(len(g))[:n]]
    return sorted(out)


def run(root: Path, scan_fn: ScanFn = app_scan, only: str | None = None, log=print,
        rooms: set[str] | None = None, split: str = "all", timing: bool = False,
        training: Path | None = None, fresh_depth: bool = False) -> dict:
    """Scan and score every benchmark room (`only`: one; `rooms`: those of a split).
    `training`: the training log the edges a person drew are read from (the server's).
    `fresh_depth`: estimate each room's depth again with today's depth model
    (`MARBLE_GEOMETRY`), without a focal as an upload without EXIF, instead of the
    frozen points: how a depth model swap is judged."""
    from app.pipeline import config, depth
    from app.pipeline.depth import RoomGeometry

    est = depth.get_estimator() if fresh_depth else None
    if fresh_depth and est is None:
        raise SystemExit("--fresh-depth: no depth model loaded (see the log)")

    skirting = "on" if config.skirting_enabled() else None  # as the room view draws it (`MARBLE_SKIRTING`)
    rooms_dir = root / "rooms"
    dirs = sorted(p for p in rooms_dir.iterdir() if (p / "meta.json").exists()) if rooms_dir.exists() else []
    if only:
        dirs = [d for d in dirs if d.name == only]
    if rooms is not None:
        dirs = [d for d in dirs if d.name in rooms]
    if not dirs:
        raise SystemExit(f"no benchmark rooms in {rooms_dir}: add some with --add")
    per, failed, changed = {}, {}, []
    steps = _ScanSteps()
    if timing:
        logging.getLogger("marble").addHandler(steps)
        logging.getLogger("marble").setLevel(logging.INFO)
    started = time.perf_counter()
    try:
        for i, d in enumerate(dirs, 1):
            try:
                photo = cv2.imdecode(np.fromfile(d / "image.jpg", np.uint8), cv2.IMREAD_COLOR)
                geo = est.estimate(photo, None) if est is not None else RoomGeometry.load(d / "geometry.npz")
                meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
                saved, now = meta.get("scan_fingerprint"), scan_fingerprint(d.name)
                if saved and now and saved != now:
                    changed.append(d.name)
                    log(f"  {d.name}: fixed again after it was saved: check it and press \"Save again\"")
                times: dict[str, float] = {}
                if timing:
                    upload_models(photo, times)
                t = time.perf_counter()
                result, codes = scan_fn(d.name, photo, geo, times=times) if timing else scan_fn(d.name, photo, geo)
                seconds = time.perf_counter() - t
                if result.status != "ok":
                    raise RuntimeError(f"scan status {result.status}")
                shape = photo.shape[:2]
                truth = load_truth(d)
                per[d.name] = score_room(truth, kind_masks(result, shape), codes)
                per[d.name]["wall_bare"] = leftover.bare_wall_share(result.labels, result.surfaces)
                per[d.name]["leftovers"] = [{k: p[k] for k in ("reason", "px", "group")} for p in result.leftovers]
                per[d.name]["seconds"] = round(seconds, 2)
                per[d.name]["size"] = [shape[1], shape[0]]
                drawn, fixes = person_drawn(d.name, shape, until=meta.get("frozen_at"), training=training)
                per[d.name]["person_drawn"] = {"fixes": fixes, **{k: int(m.sum()) for k, m in drawn.items()}}
                measures = {"scan": measure(truth, scan_alphas(result), codes, result.labels, drawn)}
                try:
                    t = time.perf_counter()
                    alphas = drawn_alphas(result, photo, geo, skirting)
                    times["drawn"] = time.perf_counter() - t
                    measures["drawn"] = measure(truth, alphas, codes, result.labels, drawn)
                    per[d.name]["wall_pieces"] = wall_pieces(result, alphas)
                except Exception as e:  # the scan's numbers still count
                    measures["drawn"] = {"error": str(e)}
                    log(f"  {d.name}: the drawn outlines FAILED: {e}")
                per[d.name]["measures"] = measures
                if timing:
                    per[d.name]["timing"] = {**times, **steps.steps, "scan": round(seconds, 3)}
                log(f"[{i}/{len(dirs)}] {d.name}: " + ", ".join(
                    f"{k} iou {m['iou']:.3f}" for k, m in per[d.name]["kinds"].items()))
            except Exception as e:  # one bad room must not stop the rest
                failed[d.name] = str(e)
                log(f"[{i}/{len(dirs)}] {d.name}: FAILED: {e}")
    finally:
        logging.getLogger("marble").removeHandler(steps)
    report = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "scan_version": scan.SCAN_VERSION,
              "switches": switches(), "skirting": skirting or "none", "split": split,
              "depth": est.name if est is not None else "stored",
              "summary": summarise(per), "rooms": per, "failed": failed, "changed": changed,
              "seconds": round(time.perf_counter() - started, 1)}
    if timing:
        report["timing"] = {s: _median(r["timing"].get(s) for r in per.values() if "timing" in r)
                            for s in ("depth", "label", "planes", "objects", "alphas", "quads", "shading", "drawn")}
    out = root / "results"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(report, indent=1), encoding="utf-8")
    report["path"] = str(path)
    return report


# ------------------------------------------------------------------ printing

def _num(x, fmt="{:.3f}") -> str:
    return "-" if x is None else fmt.format(x)


def table(summary: dict) -> str:
    lines = [f"{'kind':11s} {'rooms':>5s} {'iou':>6s} {'missed':>7s} {'extra':>7s} {'bndF':>6s} {'label share':>12s}"]
    for k, m in summary["kinds"].items():
        lines.append(f"{k:11s} {m['rooms']:5d} {m['iou']:6.3f} {100 * m['missed']:6.2f}% {100 * m['extra']:6.2f}% "
                     f"{m['boundary_f']:6.3f} {100 * m['wrong_px_label_share']:11.0f}%")
    lines.append(f"tile on object: {100 * summary['tile_on_object']:.2f}% of the non-surface pixels "
                 f"({summary['rooms']} rooms)")
    lines.append("label share = the wrong pixels the label model already had wrong; "
                 "the rest were lost after it")
    if summary.get("wall_bare") is not None:
        why = summary.get("leftovers") or {}
        order = [r for r in leftover.REASONS if r in why] + sorted(r for r in why if r not in leftover.REASONS)
        lines.append(f"wall left bare: median {100 * summary['wall_bare']:.1f} % of the wall-labelled pixels"
                     + ("; " + ", ".join(f"{r} {why[r]}" for r in order) if order else ""))
    if summary.get("wall_pieces") is not None:
        w = summary["wall_pieces"]
        lines.append(f"walls in pieces, as drawn: {w['apart']} pieces apart from their wall ({w['px']} px) "
                     f"in {w['rooms']} of {w['of']} rooms; {w['walls']} walls, "
                     f"{w['pieces'] - w['apart']} more pieces behind what stands before them")
    for v, s in (summary.get("measures") or {}).items():
        lines.append(f"\n{v}: medians over the rooms (all edges | edges a person drew, rooms judged)")
        for k, o in s["outline"].items():
            lines.append(f"  {k:10s} outline 1/2/3 px  " + "/".join(_num(o["all"][f"{p}px"]) for p in OUTLINE_PX)
                         + f" ({o['all']['rooms']})  |  " + "/".join(_num(o["drawn"][f"{p}px"]) for p in OUTLINE_PX)
                         + f" ({o['drawn']['rooms']}, {o['drawn']['too_few']} too few to judge)")
        for part in ("all", "drawn"):
            sm = s["seam"][part]
            lines.append(f"  seam {part:5s}  median {_num(sm['median'], '{:.2f}')} px, p90 {_num(sm['p90'], '{:.2f}')} px, "
                         f"gap {_num(sm['gap'])} (width {_num(sm['gap_width'], '{:.2f}')} px), "
                         f"climb {_num(sm['climb'], '{:.2f}')} px ({sm['rooms']} rooms)")
        ob = s["objects"]
        lines.append(f"  halo {_num(ob['halo'], '{:.0f}')}, rim {_num(ob['rim'], '{:.0f}')}, "
                     f"object eroded {_num(ob['object_eroded'], '{:.0f}')} px per megapixel ({ob['rooms']} rooms)")
    return "\n".join(lines)


def compare(a: dict, b: dict) -> str:
    sa, sb = a["summary"], b["summary"]
    common = sorted(set(a["rooms"]) & set(b["rooms"]))
    lines = [f"A {a['time']}  ->  B {b['time']}  ({len(common)} rooms in both)"]
    changed = {k: (a["switches"].get(k), b["switches"].get(k))
               for k in set(a["switches"]) | set(b["switches"]) if a["switches"].get(k) != b["switches"].get(k)}
    for k, (x, y) in sorted(changed.items()):
        lines.append(f"  {k}: {x} -> {y}")
    if a.get("split", "all") != b.get("split", "all"):
        lines.append(f"  warning: split {a.get('split', 'all')} -> {b.get('split', 'all')}")
    if len(common) != max(len(a["rooms"]), len(b["rooms"])):
        lines.append("  warning: not the same rooms: compare the per-room numbers, not only the means")
    for k in KINDS:
        if k not in sa["kinds"] or k not in sb["kinds"]:
            continue
        x, y = sa["kinds"][k], sb["kinds"][k]
        lines.append(f"{k:11s} iou {x['iou']:.3f} -> {y['iou']:.3f} ({y['iou'] - x['iou']:+.3f}), "
                     f"missed {100 * (y['missed'] - x['missed']):+.2f}%, extra {100 * (y['extra'] - x['extra']):+.2f}%, "
                     f"bndF {y['boundary_f'] - x['boundary_f']:+.3f}")
    lines.append(f"tile on object {100 * sa['tile_on_object']:.2f}% -> {100 * sb['tile_on_object']:.2f}%")
    if sa.get("wall_bare") is not None and sb.get("wall_bare") is not None:
        lines.append(f"wall left bare (median) {100 * sa['wall_bare']:.1f}% -> {100 * sb['wall_bare']:.1f}%")
    if sa.get("wall_pieces") is not None and sb.get("wall_pieces") is not None:
        x, y = sa["wall_pieces"], sb["wall_pieces"]
        lines.append(f"pieces apart from their wall {x['apart']} ({x['px']} px, {x['rooms']} rooms) -> "
                     f"{y['apart']} ({y['px']} px, {y['rooms']} rooms)")
    rows = moved(a, b)
    if rows:
        lines.append(f"\n{'measure':40s} {'median A':>9s} {'median B':>9s} {'rooms':>5s} {'better':>6s} {'worse':>5s}")
        for n, r in rows.items():
            lines.append(f"{n:40s} {_num(r['a']):>9s} {_num(r['b']):>9s} {r['rooms']:5d} {r['better']:6d} {r['worse']:5d}")
        lines.append("better / worse: rooms whose number moved by more than " + ", ".join(
            f"{k} {v:g}" for k, v in TOLERANCE.items()) + " (halo, rim, object eroded: px per megapixel)")
    return "\n".join(lines)


# ------------------------------------------------------------------ the gate

FOUND_IOU = 0.6  # a countertop is found from here
GATE_FALL = 0.01  # the most the mean floor or wall IoU may fall, in each split
GATE_TOP_FALL = 0.05  # the most the mean IoU of the countertops the old model found may fall
GATE_SPLITS = ["countertop", "holdout"]
# Settings that may differ between the two runs: what is being judged, and addresses.
GATE_FREE = {"MARBLE_LABEL_MODEL", "MARBLE_PUBLIC_URL", "MARBLE_SERVER", "MARBLE_ADMIN_EMAIL"}


def _same_run(a: dict, b: dict) -> None:
    """Two results are compared only when nothing but the label model differs."""
    for k in ("split", "scan_version", "skirting", "depth"):
        if a.get(k) != b.get(k):
            raise SystemExit(f"--gate: the two runs differ in {k}: {a.get(k)} and {b.get(k)}")
    for k in sorted((set(a["switches"]) | set(b["switches"])) - GATE_FREE):
        if a["switches"].get(k) != b["switches"].get(k):
            raise SystemExit(f"--gate: the two runs differ in {k}: {a['switches'].get(k)} and {b['switches'].get(k)}")


def _one_model(reports: list[dict], which: str) -> str | None:
    """The label model all of `reports` ran with (None: the app's built-in one)."""
    names = {r["switches"].get("MARBLE_LABEL_MODEL") for r in reports}
    if len(names) > 1:
        raise SystemExit(f"--gate: the {which} results are of more than one model: {', '.join(sorted(map(str, names)))}")
    return names.pop()


def _judged(old: list[dict], new: list[dict]) -> tuple[str, str]:
    """The names of the old and the new model, once the results are the right ones: both test
    splits, one model on each side, and not the wrong way round."""
    for a, b in zip(old, new, strict=True):
        _same_run(a, b)
    if sorted(r["split"] for r in old) != GATE_SPLITS:
        raise SystemExit("--gate: give the results of --split countertop and of --split holdout, one pair each "
                         f"(got {', '.join(r['split'] for r in old)}): only on those rooms was nothing trained")
    a, b = _one_model(old, "old"), _one_model(new, "new")
    if a == b:
        raise SystemExit(f"--gate: the old and the new results are of the same model: {a or 'the built-in one'}")
    if b is None:
        raise SystemExit(f"--gate: the new results are the built-in model's and the old ones {a}'s: the files are "
                         "the wrong way round")
    return a or "the built-in one", b


def gate(old: list[dict], new: list[dict]) -> tuple[bool, list[str]]:
    """Whether a new label model may replace the old one: `--run` results of the test kitchens
    and of the holdout, the old and the new model's in the same order. Every rule must hold:
    at least one countertop more is found (IoU from FOUND_IOU), none that was found is lost
    and their mean IoU falls by at most GATE_TOP_FALL, none is drawn in a room without one,
    the mean floor and wall IoU fall by at most GATE_FALL in each split, and every room was
    scanned in both runs, against an outline that is still the person's last."""
    names = _judged(old, new)
    before, after, reasons = {}, {}, []
    for a, b in zip(old, new):
        reasons += [f"{r} was fixed again after it was saved: check it, press \"Save again\" and run again"
                    for r in sorted({*a.get("changed", []), *b.get("changed", [])})]
        for r in sorted(set(a["rooms"]) | set(b["rooms"]) | set(a["failed"]) | set(b["failed"])):
            if r in a["rooms"] and r in b["rooms"]:
                before[r], after[r] = a["rooms"][r]["kinds"], b["rooms"][r]["kinds"]
            else:
                why = b["failed"].get(r) or a["failed"].get(r) or "not in both runs"
                reasons.append(f"{r} was not scored by both models: {why}")

    def has(kinds, kind):
        return kinds.get(kind, {}).get("truth_px", 0) > 0

    def found(kinds):
        return kinds["countertop"]["iou"] >= FOUND_IOU

    def false_top(kinds):
        return "countertop" in kinds and not has(kinds, "countertop")

    kitchens = [r for r in before if has(before[r], "countertop")]
    was_missed = [r for r in kitchens if not found(before[r])]
    gained = [r for r in was_missed if found(after[r])]
    lost = [r for r in kitchens if found(before[r]) and not found(after[r])]
    false = [r for r in before if false_top(after[r]) and not false_top(before[r])]
    lines = [f"old model: {names[0]}", f"new model: {names[1]}",
             f"rooms scored by both: {len(before)}, {len(kitchens)} with a countertop",
             f"missed countertops now found: {len(gained)} of {len(was_missed)}",
             f"found countertops now lost: {len(lost)} of {len(kitchens) - len(was_missed)}",
             f"new countertops in a room without one: {len(false)} of {len(before) - len(kitchens)}"]
    if not gained:
        reasons.append("no missed countertop is found now")
    reasons += [f"{r}: its countertop was found and is lost (IoU {before[r]['countertop']['iou']:.2f} -> "
                f"{after[r]['countertop']['iou']:.2f})" for r in lost]
    reasons += [f"{r}: a countertop where there is none" for r in false]

    def mean_iou(what, kind, rooms, most):
        if not rooms:
            return
        x, y = (float(np.mean([kinds[r][kind]["iou"] for r in rooms])) for kinds in (before, after))
        lines.append(f"mean IoU, {what}: {x:.3f} -> {y:.3f} ({len(rooms)} rooms)")
        if x - y > most + 1e-9:
            reasons.append(f"the mean IoU of {what} fell by {x - y:.3f}, more than {most}")

    mean_iou("the countertops the old model found", "countertop", [r for r in kitchens if found(before[r])],
             GATE_TOP_FALL)
    spill = [100 * float(np.mean([kinds[r].get("countertop", {}).get("extra", 0) for r in before] or [0]))
             for kinds in (before, after)]
    lines.append(f"countertop tile where there is none, % of the photo: {spill[0]:.2f} -> {spill[1]:.2f} "
                 "(shown, not judged)")
    for a in old:
        for k in ("floor", "wall"):
            mean_iou(f"{k} in {a['split']}", k, [r for r in a["rooms"] if r in before and has(before[r], k)],
                     GATE_FALL)
    lines.append("FAIL" if reasons else "PASS")
    return not reasons, lines + [f"  - {r}" for r in reasons]


# ------------------------------------------------------------------ main

def _candidates() -> list[tuple[str, int]]:
    from app import storage

    out = []
    for fixes in sorted((storage.root() / "training").glob("*/fixes")):
        n = sum(1 for f in fixes.iterdir() if (f / "meta.json").exists())
        if n:
            out.append((fixes.parent.name, n))
    return out


def _add(room_id: str, force: bool, note: str) -> None:
    from sqlmodel import select

    from app import models, storage

    with models.session() as session:
        room = session.exec(select(models.Room).where(models.Room.id == room_id)).first()
    if room is None:
        raise SystemExit(f"no room {room_id}")
    room_scan = scan.load_scan(room_id)
    if room_scan is None or room_scan.status != "ok":
        raise SystemExit(f"{room_id} has no scan to freeze")
    hand = [s.id for s in room_scan.surfaces if s.source == "hand"]
    if not hand and not force:
        raise SystemExit(f"{room_id}: no surface was fixed by hand. Fix every surface in the editor first, "
                         "or pass --force if the scan is already right everywhere")
    geo = storage.path("geometry", f"{room_id}.npz")
    if not geo.exists():
        raise SystemExit(f"{room_id} has no cached depth points")
    freeze(room_id, room_scan, storage.load_image("rooms", room.image), geo, bench_root(), note, by="script")
    print(f"froze {room_id} -> {bench_root() / 'rooms' / room_id}")
    print("  surfaces: " + ", ".join(f"{s.id} ({s.source})" for s in room_scan.surfaces))
    print("  check that EVERY surface is right: the benchmark trusts these masks completely")


def _result(p: Path) -> dict:
    p = p if p.is_absolute() or p.exists() else bench_root() / p
    return json.loads(p.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--list", action="store_true", help="rooms with hand fixes, and the benchmark's rooms")
    g.add_argument("--add", metavar="ROOM", help="freeze this room's corrected scan as ground truth")
    g.add_argument("--run", action="store_true", help="scan every benchmark room and score it")
    g.add_argument("--compare", nargs=2, type=Path, metavar=("A", "B"), help="two --run results")
    g.add_argument("--gate", nargs=2, type=Path, metavar=("OLD", "NEW"), action="append",
                   help="may the new label model be used? two --run results; "
                                                          "given twice, for --split countertop and holdout")
    ap.add_argument("--room", help="with --run: only this room")
    ap.add_argument("--split", choices=SPLITS, default="all",
                    help="with --run: only the rooms of this half of benchmark_holdout.json, "
                         "or the test kitchens (countertop)")
    ap.add_argument("--timing", action="store_true",
                    help="with --run: also time every step of an upload (depth, labels, scan, lighting)")
    ap.add_argument("--fresh-depth", action="store_true",
                    help="with --run: estimate the depth again with today's model (MARBLE_GEOMETRY), not the frozen points")
    ap.add_argument("--force", action="store_true", help="with --add: freeze a room nobody fixed by hand")
    ap.add_argument("--note", default="", help="with --add: who checked it, what to know")
    a = ap.parse_args(argv)

    if a.list:
        have = {p.name for p in (bench_root() / "rooms").glob("*")} if (bench_root() / "rooms").exists() else set()
        print(f"benchmark rooms: {len(have)}")
        for room_id, n in _candidates():
            print(f"  {room_id}: {n} fix(es){'  [in the benchmark]' if room_id in have else ''}")
    elif a.add:
        _add(a.add, a.force, a.note)
    elif a.run:
        report = run(bench_root(), only=a.room, rooms=split_rooms(a.split), split=a.split, timing=a.timing,
                     fresh_depth=a.fresh_depth)
        print(table(report["summary"]))
        if report.get("timing"):
            print("timing, median seconds per room: " + ", ".join(
                f"{k} {_num(v, '{:.2f}')}" for k, v in report["timing"].items()))
        if report["failed"]:
            print(f"{len(report['failed'])} room(s) failed: {', '.join(report['failed'])}")
        print(f"-> {report['path']}")
    elif a.gate:
        ok, lines = gate(*([_result(pair[i]) for pair in a.gate] for i in (0, 1)))
        print("\n".join(lines))
        if not ok:
            raise SystemExit(1)
    else:
        print(compare(*map(_result, a.compare)))


if __name__ == "__main__":
    main()
