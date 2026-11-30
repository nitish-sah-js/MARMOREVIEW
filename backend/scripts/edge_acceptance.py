"""The rim of old surface around objects, measured on real rooms.

Scans each room again in memory (nothing is written under `storage/`) with today's
scan and its trace (`refine_objects(..., trace=)`), then prints, per refined object,
what the refinement did (the trace's counts) and two measures taken from the scan's
result, so they do not depend on how the cut is made:

- `untiled_weight`: how much of the ring within 4 px outside the object's final OBJECT
  pixels is still not tiled: the sum of 1 - (the alphas of every surface but the
  ceiling) over the ring's pixels that are labelled floor, wall or countertop;
- `halo`: `blocked_px + untiled_weight`.

Then the room's totals. One image per object goes to `--out`, named `<room>-<index>.png`:
the photo's crop at 4x, the final OBJECT outline in red and the label model's outline
in green. The green line is the label model's outline before the scan's own relabelling
(floor specks, furniture walls), so it is close to what refinement started from, not
exactly it.

    cd backend
    .venv/Scripts/python scripts/edge_acceptance.py --rooms <id> [<id> ...] \
        --out storage/diag/edges-before --json storage/diag/edges-before.json

Needs the label model and the depth model's cached points; SAM refines the objects as
the upload does. Run it with no test running: one 6 GB card.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import logging  # noqa: E402

# The app's own log lines (the timings, which model ran): the server sets this in app/main.py,
# and a script that does not import the server has to say it itself.
logging.basicConfig(level=logging.INFO)

from app import models, storage  # noqa: E402
from app.services.geometry_cache import load_geometry  # noqa: E402
from app.pipeline import labels, objects, scan  # noqa: E402
from app.pipeline.labels import COUNTERTOP, FLOOR, OBJECT, WALL  # noqa: E402

RING_PX = 4  # how far outside an object's final pixels the rim is looked for
ZOOM = 4  # the picture's crop scale
COLUMNS = ("label_px", "proposed_px", "cut_px", "dropped_px", "released_px", "blocked_px",
           "added_px", "untiled_weight", "halo")


def untiled_weight(room_scan: scan.RoomScan, roi, pad: int = RING_PX + 2) -> float:
    """The not-yet-tiled weight of surface pixels within RING_PX outside the object in `roi`."""
    lab = room_scan.labels
    h, w = lab.shape
    x0, y0, x1, y1 = roi
    x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
    obj = lab[y0:y1, x0:x1] == OBJECT
    ring = cv2.dilate(obj.astype(np.uint8), cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (2 * RING_PX + 1, 2 * RING_PX + 1))).astype(bool) & ~obj
    ring &= np.isin(lab[y0:y1, x0:x1], (FLOOR, WALL, COUNTERTOP))
    tiled = np.zeros(obj.shape, np.float32)
    for s in room_scan.surfaces:
        if s.kind != "ceiling":
            tiled += np.asarray(s.alpha, np.float32)[y0:y1, x0:x1]
    return float((1.0 - np.clip(tiled, 0, 1))[ring].sum())


def picture(photo, before_codes, room_scan, roi) -> np.ndarray:
    """The crop around `roi` at ZOOM x: green = the label model's outline, red = the final one."""
    h, w = photo.shape[:2]
    x0, y0, x1, y1 = roi
    pad = 12
    x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
    crop = cv2.resize(photo[y0:y1, x0:x1], None, fx=ZOOM, fy=ZOOM, interpolation=cv2.INTER_CUBIC)
    for mask, colour in ((before_codes, (0, 200, 0)), (room_scan.labels, (0, 0, 230))):
        m = cv2.resize(((mask[y0:y1, x0:x1] == OBJECT) * 255).astype(np.uint8), None, fx=ZOOM, fy=ZOOM,
                       interpolation=cv2.INTER_NEAREST)
        found, _ = cv2.findContours(m, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(crop, found, -1, colour, 1)
    return crop


def measure_room(room, labeler, out_dir: Path) -> list[dict]:
    photo = storage.load_image("rooms", room.image)
    geo = load_geometry(room.id)
    label_full = getattr(labeler, "label_full", None)
    codes, hints = label_full(photo) if label_full else (labeler.label(photo), None)
    trace: list[dict] = []
    room_scan = scan.scan_room(photo, codes, geo, geo.focal_px, objects.get_refiner(f"edges-{room.id}"),
                               hints=hints, trace=trace)
    if room_scan.status != "ok":
        raise RuntimeError(f"the scan says {room_scan.status}")
    rows = []
    for i, t in enumerate(trace):
        row = dict(t, roi=list(map(int, t["roi"])), index=i)
        row["untiled_weight"] = round(untiled_weight(room_scan, t["roi"]), 1)
        row["halo"] = round(row["blocked_px"] + row["untiled_weight"], 1)
        rows.append(row)
        cv2.imwrite(str(out_dir / f"{room.id}-{i}.png"), picture(photo, codes, room_scan, t["roi"]))
    return rows


def print_room(room_id: str, rows: list[dict]) -> None:
    print(f"\nroom {room_id}: {len(rows)} refined object(s)")
    head = f"{'#':>2} {'roi':<20} {'via':<8}" + "".join(f"{c:>15}" for c in COLUMNS)
    print(head)
    for r in rows:
        print(f"{r['index']:>2} {str(tuple(r['roi'])):<20} {str(r['via']):<8}"
              + "".join(f"{r[c]:>15}" for c in COLUMNS))
    totals = {c: round(sum(r[c] for r in rows), 1) for c in COLUMNS}
    print(f"{'':>2} {'total':<20} {'':<8}" + "".join(f"{totals[c]:>15}" for c in COLUMNS))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rooms", nargs="+", required=True, help="room ids")
    ap.add_argument("--out", required=True, help="folder for the pictures")
    ap.add_argument("--json", help="write {room_id: [region rows]} here")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    labeler = labels.get_labeler()
    if labeler is None:
        raise SystemExit("the label model is not available: a scan needs it")
    result: dict[str, list[dict]] = {}
    for room_id in args.rooms:
        with models.session() as session:
            room = session.get(models.Room, room_id)
        if room is None:
            print(f"room {room_id}: not found")
            continue
        try:
            result[room_id] = measure_room(room, labeler, out_dir)
            print_room(room_id, result[room_id])
        except Exception as e:  # one bad room must not stop the rest
            print(f"room {room_id}: FAILED: {e}")
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(result, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
