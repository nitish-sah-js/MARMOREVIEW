"""Preset rooms: a seller's own, and the ones the admin shares with every seller.

A preset is a room (`Room.preset`). Saving one marks the caller's own room; picking
one (`/open`) makes a copy of the caller's own, so a preset stays as it was made. The
admin makes a shared preset from any room, as a copy too: the room it came from stays
its seller's.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import or_, select

from .. import auth, schemas, storage
from ..models import Room, User, session
from ..services import presets, scanning

router = APIRouter()


def _preset_out(room: Room) -> dict:
    return {"id": room.id, "name": room.preset_name, "shared": room.preset == "shared",
            "image_url": storage.url("rooms", room.image), "width": room.width, "height": room.height}


def _name(body: schemas.PresetIn) -> str:
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "a preset needs a name")
    return name


def _own(room_id: str, user: User) -> Room:
    """The room, if it is the caller's own. The admin's reach over every room does not
    count here: a seller's presets are the seller's to make and to take away."""
    room = scanning.find_room(room_id)
    if room.owner_id != user.id:
        raise HTTPException(404, "room not found")
    return room


@router.get("/api/presets")
def list_presets(user: User = Depends(auth.require_user)):
    """The rooms the caller may start from: their own presets, then the shared ones."""
    with session() as s:
        rows = s.exec(select(Room).where(Room.preset != "none")
                      .where(or_(Room.owner_id == user.id, Room.preset == "shared"))
                      .order_by(Room.preset, Room.created_at.desc())).all()
    return [_preset_out(r) for r in rows]


@router.post("/api/rooms/{room_id}/preset")
def save_preset(room_id: str, body: schemas.PresetIn, user: User = Depends(auth.require_user)):
    """Keep the caller's own room as a preset under this name (again: rename it)."""
    name = _name(body)
    _own(room_id, user)
    with session() as s:
        room = s.get(Room, room_id)
        room.preset = "shared" if room.preset == "shared" else "seller"
        room.preset_name = name
        s.add(room)
        s.commit()
        s.refresh(room)
    return _preset_out(room)


@router.delete("/api/rooms/{room_id}/preset")
def remove_preset(room_id: str, user: User = Depends(auth.require_user)):
    """Take the caller's own room off the presets. The room itself stays."""
    _own(room_id, user)
    with session() as s:
        room = s.get(Room, room_id)
        room.preset, room.preset_name = "none", ""
        s.add(room)
        s.commit()
    return {"ok": True}


@router.post("/api/presets/{room_id}/open")
def open_preset(room_id: str, user: User = Depends(auth.require_user)):
    """Start from a preset: a room of the caller's own, copied from it, as an upload
    answers (no scan runs: the preset's is copied)."""
    source = scanning.find_room(room_id)
    if not presets.may_use(user, source):
        raise HTTPException(404, "no such preset")
    return scanning.room_block(presets.copy_room(source, user.id), user)


@router.post("/api/admin/rooms/{room_id}/preset")
def share_preset(room_id: str, body: schemas.PresetIn, admin: User = Depends(auth.require_admin)):
    """Make a preset every seller has, from any room: a copy of the admin's own."""
    name = _name(body)
    return _preset_out(presets.copy_room(scanning.find_room(room_id), admin.id, preset="shared", name=name))
