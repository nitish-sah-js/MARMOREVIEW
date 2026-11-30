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

Every wrong pixel is also charged to a stage: `label` when the label model's own code
was already wrong there (a missed floor pixel it called OBJECT), else `after_label`
(the label was right and the layout / object cut / depth gate / straightening lost or
added it). That says whether to train the label model or to fix a later step.

    cd backend
    .venv/Scripts/python scripts/benchmark.py --list              # rooms with hand fixes
    .venv/Scripts/python scripts/benchmark.py --add 52bbcb6bf4f14932
    .venv/Scripts/python scripts/benchmark.py --run
    MARBLE_LABEL_MODEL=storage/models/oneformer-finetuned-... .venv/Scripts/python scripts/benchmark.py --run
    .venv/Scripts/python scripts/benchmark.py --compare results/A.json results/B.json

Run it with nothing else on the GPU (no tests, no server): see CLAUDE.md's 6 GB note.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.benchmark import KINDS, freeze, kind_masks  # noqa: E402
from app.pipeline import scan  # noqa: E402
from app.pipeline.labels import COUNTERTOP, FLOOR, WALL  # noqa: E402

KIND_CODES = {"floor": FLOOR, "wall": WALL, "countertop": COUNTERTOP}
BOUNDARY_PX = 3
SECRET_WORDS = ("PASSWORD", "SECRET", "KEY", "TOKEN")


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


def summarise(rooms: dict[str, dict]) -> dict:
    """Mean of every number per kind over the rooms that have the kind, and the stages'
    share of the wrong pixels (summed over every room)."""
    out = {"rooms": len(rooms), "kinds": {}}
    for k in KINDS:
        per = [r["kinds"][k] for r in rooms.values() if k in r["kinds"]]
        if not per:
            continue
        row = {m: float(np.mean([x[m] for x in per])) for m in ("iou", "missed", "extra", "boundary_f")}
        label = sum(x["missed_label_px"] + x["extra_label_px"] for x in per)
        after = sum(x["missed_after_label_px"] + x["extra_after_label_px"] for x in per)
        row["rooms"] = len(per)
        row["wrong_px_label_share"] = float(label / max(label + after, 1))
        row["wrong_px"] = int(label + after)
        out["kinds"][k] = row
    out["tile_on_object"] = float(np.mean([r["tile_on_object"] for r in rooms.values()])) if rooms else 0.0
    return out


# ------------------------------------------------------------------ the benchmark's rooms

def bench_root() -> Path:
    from app import benchmark

    return benchmark.root()


def load_truth(d: Path) -> dict[str, np.ndarray]:
    return {k: _read_mask(d / f"gt_{k}.png") for k in KINDS}


ScanFn = Callable[[str, np.ndarray, object], tuple[scan.RoomScan, np.ndarray]]


def app_scan(room_id: str, photo: np.ndarray, geo) -> tuple[scan.RoomScan, np.ndarray]:
    """The upload's scan (`services.scanning.scan_room`) without saving anything: the scan and the
    label model's own codes."""
    from app.pipeline import labels, objects

    labeler = labels.get_labeler()
    if labeler is None:
        raise SystemExit("the label model is not available: the benchmark needs it")
    label_full = getattr(labeler, "label_full", None)
    codes, hints = label_full(photo) if label_full else (labeler.label(photo), None)
    codes = np.asarray(codes).copy()  # the scan relabels its own copy's pixels
    result = scan.scan_room(photo, codes.copy(), geo, geo.focal_px,
                            objects.get_refiner(f"benchmark-{room_id}"), hints=hints)
    return result, codes


def switches() -> dict[str, str]:
    """The run's MARBLE_* settings (never a secret)."""
    return {k: v for k, v in sorted(os.environ.items())
            if k.startswith("MARBLE_") and not any(w in k for w in SECRET_WORDS)}


def run(root: Path, scan_fn: ScanFn = app_scan, only: str | None = None, log=print) -> dict:
    from app.pipeline.depth import RoomGeometry

    rooms_dir = root / "rooms"
    dirs = sorted(p for p in rooms_dir.iterdir() if (p / "meta.json").exists()) if rooms_dir.exists() else []
    if only:
        dirs = [d for d in dirs if d.name == only]
    if not dirs:
        raise SystemExit(f"no benchmark rooms in {rooms_dir}: add some with --add")
    per, failed = {}, {}
    started = time.perf_counter()
    for i, d in enumerate(dirs, 1):
        try:
            photo = cv2.imdecode(np.fromfile(d / "image.jpg", np.uint8), cv2.IMREAD_COLOR)
            geo = RoomGeometry.load(d / "geometry.npz")
            t = time.perf_counter()
            result, codes = scan_fn(d.name, photo, geo)
            if result.status != "ok":
                raise RuntimeError(f"scan status {result.status}")
            pred = kind_masks(result, photo.shape[:2])
            per[d.name] = score_room(load_truth(d), pred, codes)
            per[d.name]["seconds"] = round(time.perf_counter() - t, 2)
            log(f"[{i}/{len(dirs)}] {d.name}: " + ", ".join(
                f"{k} iou {m['iou']:.3f}" for k, m in per[d.name]["kinds"].items()))
        except Exception as e:  # one bad room must not stop the rest
            failed[d.name] = str(e)
            log(f"[{i}/{len(dirs)}] {d.name}: FAILED: {e}")
    report = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "scan_version": scan.SCAN_VERSION,
              "switches": switches(), "summary": summarise(per), "rooms": per, "failed": failed,
              "seconds": round(time.perf_counter() - started, 1)}
    out = root / "results"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(report, indent=1), encoding="utf-8")
    report["path"] = str(path)
    return report


# ------------------------------------------------------------------ printing

def table(summary: dict) -> str:
    lines = [f"{'kind':11s} {'rooms':>5s} {'iou':>6s} {'missed':>7s} {'extra':>7s} {'bndF':>6s} {'label share':>12s}"]
    for k, m in summary["kinds"].items():
        lines.append(f"{k:11s} {m['rooms']:5d} {m['iou']:6.3f} {100 * m['missed']:6.2f}% {100 * m['extra']:6.2f}% "
                     f"{m['boundary_f']:6.3f} {100 * m['wrong_px_label_share']:11.0f}%")
    lines.append(f"tile on object: {100 * summary['tile_on_object']:.2f}% of the non-surface pixels "
                 f"({summary['rooms']} rooms)")
    lines.append("label share = the wrong pixels the label model already had wrong; "
                 "the rest were lost after it")
    return "\n".join(lines)


def compare(a: dict, b: dict) -> str:
    sa, sb = a["summary"], b["summary"]
    common = sorted(set(a["rooms"]) & set(b["rooms"]))
    lines = [f"A {a['time']}  ->  B {b['time']}  ({len(common)} rooms in both)"]
    changed = {k: (a["switches"].get(k), b["switches"].get(k))
               for k in set(a["switches"]) | set(b["switches"]) if a["switches"].get(k) != b["switches"].get(k)}
    for k, (x, y) in sorted(changed.items()):
        lines.append(f"  {k}: {x} -> {y}")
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
    return "\n".join(lines)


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


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--list", action="store_true", help="rooms with hand fixes, and the benchmark's rooms")
    g.add_argument("--add", metavar="ROOM", help="freeze this room's corrected scan as ground truth")
    g.add_argument("--run", action="store_true", help="scan every benchmark room and score it")
    g.add_argument("--compare", nargs=2, type=Path, metavar=("A", "B"), help="two --run results")
    ap.add_argument("--room", help="with --run: only this room")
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
        report = run(bench_root(), only=a.room)
        print(table(report["summary"]))
        if report["failed"]:
            print(f"{len(report['failed'])} room(s) failed: {', '.join(report['failed'])}")
        print(f"-> {report['path']}")
    else:
        paths = [p if p.is_absolute() or p.exists() else bench_root() / p for p in a.compare]
        a_rep, b_rep = (json.loads(p.read_text(encoding="utf-8")) for p in paths)
        print(compare(a_rep, b_rep))


if __name__ == "__main__":
    main()
