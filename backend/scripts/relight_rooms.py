"""Recompute the cached lighting of existing rooms with today's model.

A room's cached shading (`storage/scans/{room}/shading.npy`) records which model made
it, and a map from another model is ignored - so after the model changes, the rooms
uploaded before fall back to the blurred-photo lighting until they are decomposed
again. This does that.

    cd backend
    .venv/Scripts/python scripts/relight_rooms.py            # rooms whose light is another model's
    .venv/Scripts/python scripts/relight_rooms.py --all      # every room
    .venv/Scripts/python scripts/relight_rooms.py --dry-run  # only list them
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from sqlmodel import select  # noqa: E402

from app import models, storage  # noqa: E402
from app.pipeline import intrinsic  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--all", action="store_true", help="also rooms already lit by today's model")
    parser.add_argument("--dry-run", action="store_true", help="list the rooms, change nothing")
    args = parser.parse_args()

    if not intrinsic.enabled():
        raise SystemExit("MARBLE_INTRINSIC is off: there is no model to relight with")
    want = intrinsic.MODEL
    with models.session() as session:
        rooms = session.exec(select(models.Room)).all()
    todo = []
    for room in rooms:
        if not (storage.root() / "scans" / room.id).is_dir():
            continue  # never scanned: nothing renders it from a scan
        has = intrinsic.shading_path(room.id).exists() and intrinsic.cached_model(room.id)
        if args.all or has != want:
            todo.append((room, has or "none"))
    print(f"{len(todo)} of {len(rooms)} rooms to light with {want}")
    if args.dry_run:
        for room, has in todo:
            print(f"  {room.id}  (now: {has})")
        return

    dec = intrinsic.get_decomposer()
    if dec is None:
        raise SystemExit(f"the {want} model could not be loaded (see the log)")
    done = failed = 0
    started = time.perf_counter()
    for i, (room, has) in enumerate(todo, 1):
        try:
            photo = storage.load_image("rooms", room.image)
            intrinsic.save_shading(room.id, dec.shading(photo))
            done += 1
            print(f"[{i}/{len(todo)}] {room.id}  {has} -> {dec.name}")
        except Exception as e:  # one bad photo must not stop the rest
            failed += 1
            print(f"[{i}/{len(todo)}] {room.id}  FAILED: {e}")
    print(f"relit {done} rooms ({failed} failed) in {time.perf_counter() - started:.0f}s")


if __name__ == "__main__":
    main()
