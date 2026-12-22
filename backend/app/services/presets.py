"""Preset rooms: a room kept to start from again.

A seller keeps their own (`Room.preset` "seller"). The admin makes the demo rooms: scanned
and corrected once, and either every seller's ("shared") or the sellers' they were given to
("given", `PresetGrant`). Picking a preset never opens the preset itself: it makes a copy
(`copy_room`), so what one person does to it is not there for the next.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from sqlmodel import delete, or_, select

from . import room_files
from .. import auth, storage
from ..models import PresetGrant, Room, session
from ..pipeline import scan

DEMO = ("shared", "given")  # the presets that are the admin's demo rooms


def _given_to(user_id: str):
    return select(PresetGrant.room_id).where(PresetGrant.user_id == user_id)


def usable_by(user: auth.Caller) -> list[Room]:
    """The rooms the caller may start from: their own presets, then the demo rooms they
    have. A guest is shown the demo rooms only: a seller's own presets are customers' homes."""
    theirs = or_(Room.preset == "shared", (Room.preset == "given") & Room.id.in_(_given_to(user.id)))
    if not auth.is_guest(user):
        theirs = or_(theirs, (Room.preset != "none") & (Room.owner_id == user.id))
    with session() as s:
        rows = s.exec(select(Room).where(theirs).order_by(Room.created_at.desc())).all()
    return sorted(rows, key=lambda r: r.preset in DEMO)


def may_use(user: auth.Caller, room: Room) -> bool:
    """Whether the caller may start from this room: it is a preset, and it is every
    seller's, given to them, their own, or they are the admin."""
    if room.preset == "none":
        return False
    if room.preset == "shared" or (not auth.is_guest(user) and auth.can_see_room(user, room)):
        return True
    with session() as s:
        return room.preset == "given" and s.get(PresetGrant, (room.id, user.id)) is not None


def sellers_of(room_ids: list[str]) -> dict[str, list[str]]:
    """Who each of these demo rooms was given to: room id -> the sellers' ids."""
    out: dict[str, list[str]] = {room_id: [] for room_id in room_ids}
    with session() as s:
        for grant in s.exec(select(PresetGrant).where(PresetGrant.room_id.in_(room_ids))).all():
            out[grant.room_id].append(grant.user_id)
    return out


def give(user_id: str, room_ids: set[str]) -> None:
    """These demo rooms, and no others, are the seller's from now on."""
    with session() as s:
        s.exec(delete(PresetGrant).where(PresetGrant.user_id == user_id))
        s.add_all(PresetGrant(room_id=room_id, user_id=user_id) for room_id in sorted(room_ids))
        s.commit()


def _without_tiles(room_id: str) -> None:
    """A split's lines stay, the tiles chosen for its parts go: they are products of
    whoever made the room."""
    with scan.room_lock(room_id):
        room_scan = scan.load_scan(room_id)
        if room_scan is not None and any(surf.parts for surf in room_scan.surfaces):
            for surf in room_scan.surfaces:
                surf.parts = {}
            scan.save_scan(room_id, room_scan)


def copy_room(source: Room, owner_id: str, preset: str = "none", name: str = "",
              guest_id: str | None = None) -> Room:
    """A room of `owner_id`'s own made from `source`: its photo, its scan with the
    lighting map, its depth points and the models' own first scan (so a fix of the copy
    is still a fix of that scan). No model runs. With `preset`, the copy is one; with
    `guest_id`, it is that phone visit's."""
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
                preset=preset, preset_name=name, copied_from=source.id, guest_id=guest_id)
    if owner_id != source.owner_id:
        _without_tiles(new_id)
    with session() as s:
        s.add(room)
        s.commit()
        s.refresh(room)
    room_files.push_later(new_id)
    return room
