"""Scan existing rooms again with today's scan (`scan.SCAN_VERSION`).

The scans made before version 3 have the countertop bugs baked in: the labels
they stored already call a toilet's lid or a basin's rim a countertop, an
L-shaped worktop's second arm has no top, and a face's tile grid can start
kilometres away. Rendering cannot repair that; scanning again can - from the
photo, with the label model's classes (`labels.label_full`), because the stored
labels are already wrong.

A room the customer worked on is never touched: one with a surface drawn by
hand, split lines or part tiles, or a hand fix in the training log. Those are
listed, so they can be looked at.

    cd backend
    .venv/Scripts/python scripts/rescan_rooms.py                 # what would be scanned again (nothing changes)
    .venv/Scripts/python scripts/rescan_rooms.py --run           # scan them again
    .venv/Scripts/python scripts/rescan_rooms.py --run --room ID # just this room

Needs the label model and the depth model's cached points
(`storage/geometry/{room}.npz`); SAM refines the objects as the upload does.
A room's surface ids can change (a worktop the old scan missed, a false one
gone): the report lists the ids that disappear, since a shared room link that
names one drops that layer.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import logging  # noqa: E402

# The app's own log lines (the timings, which model ran): the server sets this in app/main.py,
# and a script that does not import the server has to say it itself.
logging.basicConfig(level=logging.INFO)

from sqlmodel import select  # noqa: E402

from app import models, storage, training  # noqa: E402
from app.services.geometry_cache import load_geometry  # noqa: E402
from app.pipeline import labels, objects, scan  # noqa: E402


def customer_work(room_id: str, room_scan: scan.RoomScan) -> list[str]:
    """What the customer did in the room (a reason not to scan it again)."""
    why = []
    hand = [s.id for s in room_scan.surfaces if s.source == "hand"]
    if hand:
        why.append("drawn by hand: " + ", ".join(hand))
    split = [s.id for s in room_scan.surfaces if s.splits or s.parts]
    if split:
        why.append("split: " + ", ".join(split))
    if (training._dir(room_id) / "fixes").exists():
        why.append("hand fixes in the training log")
    return why


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--run", action="store_true", help="scan the rooms again (without it: only list them)")
    ap.add_argument("--room", help="only this room")
    args = ap.parse_args()

    with models.session() as session:
        rooms = session.exec(select(models.Room)).all()
    todo, kept = [], []
    for room in rooms:
        if args.room and room.id != args.room:
            continue
        room_scan = scan.load_scan(room.id)
        if room_scan is None or room_scan.status != "ok":
            continue  # never scanned (or no model then): the upload's own business
        if room_scan.version >= scan.SCAN_VERSION:
            continue
        why = customer_work(room.id, room_scan)
        if why:
            kept.append((room, why))
        elif not storage.path("geometry", f"{room.id}.npz").exists():
            kept.append((room, ["no cached depth points"]))
        else:
            todo.append((room, room_scan))
    print(f"{len(todo)} room(s) to scan again with version {scan.SCAN_VERSION}; "
          f"{len(kept)} left alone")
    for room, why in kept:
        print(f"  left alone {room.id}: {'; '.join(why)}")
    if not args.run:
        for room, room_scan in todo:
            print(f"  would scan {room.id} (version {room_scan.version}: "
                  f"{', '.join(s.id for s in room_scan.surfaces)})")
        print("(a dry run: add --run to scan them again)")
        return

    labeler = labels.get_labeler()
    if labeler is None:
        raise SystemExit("the label model is not available: a scan needs it")
    started = time.perf_counter()
    done = failed = 0
    for i, (room, old) in enumerate(todo, 1):
        try:
            photo = storage.load_image("rooms", room.image)
            geo = load_geometry(room.id)
            label_full = getattr(labeler, "label_full", None)
            codes, hints = label_full(photo) if label_full else (labeler.label(photo), None)
            new = scan.scan_room(photo, codes, geo, geo.focal_px, objects.get_refiner(room.id), hints=hints)
            with scan.room_lock(room.id):
                current = scan.load_scan(room.id)
                if current is not None and customer_work(room.id, current):
                    print(f"[{i}/{len(todo)}] {room.id}: the customer changed it meanwhile; left alone")
                    continue
                scan.save_scan(room.id, new)
            training.save_auto(room.id, refresh=True)
            gone = sorted({s.id for s in old.surfaces} - {s.id for s in new.surfaces})
            print(f"[{i}/{len(todo)}] {room.id}: {', '.join(s.id for s in new.surfaces)}"
                  + (f"  (gone: {', '.join(gone)})" if gone else ""))
            done += 1
        except Exception as e:  # one bad room must not stop the rest
            failed += 1
            print(f"[{i}/{len(todo)}] {room.id}: FAILED: {e}")
    print(f"scanned {done} room(s) again ({failed} failed) in {time.perf_counter() - started:.0f}s")


if __name__ == "__main__":
    main()
