"""Give the old rooms' large files back to the disk.

    cd backend
    .venv/Scripts/python scripts/slim_rooms.py --days 30          (says what it would do)
    .venv/Scripts/python scripts/slim_rooms.py --days 30 --run

A room's depth points and lighting map are megabytes each, and a thousand rooms a day
fill a disk with them. For every room older than `--days` this removes those two files
and every render but the room's last finished picture. What is a room's own stays: its
photo, its scan, its fine-tuning log. The two files are made again from the photo when
somebody opens the room (`scanning.remake`). A preset is never touched.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from sqlmodel import select  # noqa: E402

from app import models, storage  # noqa: E402
from app.services import room_files  # noqa: E402


def _would_free(room: models.Room) -> int:
    """The bytes a room's large files take now."""
    root = storage.root()
    files = [root / "geometry" / f"{room.id}.npz"] + [root / "scans" / room.id / n for n in room_files.REMADE]
    last = (root / "renders" / room.last_render) if room.last_render else None
    files += [p for p in (root / "renders" / room.id).glob("*") if p != last]
    return sum(p.stat().st_size for p in files if p.is_file())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--days", type=int, default=30, help="rooms older than this many days (default 30)")
    ap.add_argument("--run", action="store_true", help="remove the files (without it: only say what would go)")
    args = ap.parse_args(argv)

    before = datetime.now(timezone.utc) - timedelta(days=max(0, args.days))
    with models.session() as s:
        rooms = s.exec(select(models.Room).where(models.Room.created_at < before, models.Room.files == "full",
                                                 models.Room.preset == "none")
                       .order_by(models.Room.created_at)).all()
    total = 0
    for room in rooms:
        freed = room_files.slim(room) if args.run else _would_free(room)
        total += freed
        print(f"{room.id}  {room.created_at:%Y-%m-%d}  {freed / 1e6:.1f} MB" + ("" if args.run else "  (would go)"))
    print(f"{len(rooms)} room(s) older than {args.days} day(s): {total / 1e6:.1f} MB "
          + ("freed." if args.run else "would be freed: run it again with --run."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
