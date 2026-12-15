"""Preset rooms: a room kept to start from again.

A seller keeps their own (`Room.preset` "seller"); the admin makes the ones every
seller has ("shared"). Picking a preset never opens the preset itself: it makes a copy
(`copy_room`), so what one person does to it is not there for the next.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from . import room_files
from .. import storage
from ..models import Room, User, session
from ..pipeline import scan


def may_use(user: User, room: Room) -> bool:
    """Whether the caller may start from this room: it is a preset, and it is shared,
    their own, or they are the admin."""
    return room.preset != "none" and (room.preset == "shared" or room.owner_id == user.id or user.role == "admin")


def copy_room(source: Room, owner_id: str, preset: str = "none", name: str = "") -> Room:
    """A room of `owner_id`'s own made from `source`: its photo, its scan with the
    lighting map, its depth points and the models' own first scan (so a fix of the copy
    is still a fix of that scan). No model runs. With `preset`, the copy is one."""
    new_id = storage.new_id()
    image = f"{new_id}{Path(source.image).suffix}"
    root = storage.root()
    with scan.room_lock(source.id):  # the source is not half written while it is copied
        shutil.copyfile(storage.path("rooms", source.image), storage.path("rooms", image))
        geometry = storage.path("geometry", f"{source.id}.npz")
        if geometry.exists():
            shutil.copyfile(geometry, storage.path("geometry", f"{new_id}.npz"))
        for kind, part in (("scans", ""), ("training", "auto")):
            folder = root / kind / source.id / part
            if folder.is_dir():
                shutil.copytree(folder, root / kind / new_id / part, ignore=shutil.ignore_patterns("*.tmp"))
    room = Room(id=new_id, owner_id=owner_id, image=image, width=source.width, height=source.height,
                focal_px=source.focal_px, focal_source=source.focal_source, focal_exif_px=source.focal_exif_px,
                exif_head_received=source.exif_head_received, scale=source.scale,
                preset=preset, preset_name=name, copied_from=source.id)
    with session() as s:
        s.add(room)
        s.commit()
        s.refresh(room)
    room_files.push_later(new_id)
    return room
