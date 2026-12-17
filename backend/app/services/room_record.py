"""What is kept of a room for the admin: the tiles laid on it, and its last finished
picture.

A seller has no list of the rooms they showed; the admin has (`api/admin_rooms.py`).
Keeping the record never fails the request it belongs to: a problem is logged.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from . import room_files
from .. import storage
from ..models import Room, TileUse, session

log = logging.getLogger("marble.room_record")

# A picture the browser was just given is not pulled away under it: the pictures
# before the last one go once they are this many seconds old.
GRACE_S = 120.0


def laid(room_id: str, user_id: str, tiles: dict[tuple[str, str], str]) -> None:
    """These tiles were laid on the room, by this user: (surface, product id) -> the
    product's name. A tile already on record for that surface of the room is not
    written again (a change of its joints or its direction is the same tile)."""
    try:
        with session() as s:
            for (surface, marble_id), name in tiles.items():
                s.exec(insert(TileUse).values(
                    id=storage.new_id(), room_id=room_id, owner_id=user_id, marble_id=marble_id,
                    marble_name=name, surface=surface, at=datetime.now(timezone.utc),
                ).on_conflict_do_nothing(index_elements=["room_id", "surface", "marble_id"]))
            s.commit()
    except Exception:
        log.exception("room %s: the tiles laid could not be recorded", room_id)


def finished(room_id: str, name: str) -> None:
    """`name` (under storage/renders) is the room's finished picture from now on. The
    room's earlier pictures, and the editor's previews, go once they are `GRACE_S` old."""
    try:
        with session() as s:
            room = s.get(Room, room_id)
            if room is None:
                return
            room.last_render = name
            s.add(room)
            s.commit()
        now = time.time()
        for p in (storage.root() / "renders" / room_id).glob("*"):
            if p.name != Path(name).name and now - p.stat().st_mtime >= GRACE_S:
                p.unlink(missing_ok=True)
        room_files.push_later(room_id)
    except Exception:
        log.exception("room %s: its finished picture could not be recorded", room_id)


def tiles_of(room_ids: list[str]) -> dict[str, list[dict]]:
    """The tiles laid on each of these rooms, oldest first: room id -> [{surface, name}]."""
    from sqlmodel import select

    out: dict[str, list[dict]] = {}
    if not room_ids:
        return out
    with session() as s:
        rows = s.exec(select(TileUse).where(TileUse.room_id.in_(room_ids)).order_by(TileUse.at, TileUse.id)).all()
    for u in rows:
        out.setdefault(u.room_id, []).append({"surface": u.surface, "name": u.marble_name})
    return out
