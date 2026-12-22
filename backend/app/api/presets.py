"""Preset rooms: a seller's own, and the admin's demo rooms.

A preset is a room (`Room.preset`). Saving one marks the caller's own room; picking
one (`/open`) makes a copy of the caller's own, so a preset stays as it was made, and no
model runs. The admin uploads and corrects a demo room like any other room, names it
(`PUT /api/admin/demo-rooms/{id}`) and says which seller has which; or makes one from any
room, as a copy: the room it came from stays its seller's.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import select

from . import accounts
from .. import auth, schemas, storage
from ..models import Room, User, session
from ..services import presets, room_files, scanning

router = APIRouter()


def _preset_out(room: Room) -> dict:
    return {"id": room.id, "name": room.preset_name, "category": room.category,
            "shared": room.preset in presets.DEMO,  # one of the admin's, not the caller's own
            "image_url": storage.url("rooms", room.image), "width": room.width, "height": room.height}


def _demo_out(room: Room, sellers: list[str]) -> dict:
    return {**_preset_out(room), "everyone": room.preset == "shared", "sellers": sellers,
            **scanning.scan_summary(room.id)}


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
def list_presets(user: auth.Caller = Depends(auth.require_caller)):
    """The rooms the caller may start from: their own presets, then the demo rooms."""
    return [_preset_out(r) for r in presets.usable_by(user)]


@router.post("/api/rooms/{room_id}/preset")
def save_preset(room_id: str, body: schemas.PresetIn, user: User = Depends(auth.require_user)):
    """Keep the caller's own room as a preset under this name (again: rename it)."""
    name = _name(body)
    _own(room_id, user)
    with session() as s:
        room = s.get(Room, room_id)
        room.preset = room.preset if room.preset in presets.DEMO else "seller"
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
        room.preset, room.preset_name, room.category = "none", "", ""
        s.add(room)
        s.commit()
    return {"ok": True}


@router.post("/api/presets/{room_id}/open")
def open_preset(room_id: str, user: auth.Caller = Depends(auth.require_caller)):
    """Start from a preset: a room of the caller's own, copied from it, as an upload
    answers (no scan runs: the preset's is copied)."""
    source = scanning.find_room(room_id)
    if not presets.may_use(user, source):
        raise HTTPException(404, "no such preset")
    accounts.guest_limit(user, "guest-preset", 40)
    copy = presets.copy_room(source, user.id, guest_id=user.visit if auth.is_guest(user) else None)
    return scanning.room_block(copy, user)


# ------------------------------------------------------------------ the admin's demo rooms


@router.get("/api/admin/demo-rooms")
def demo_rooms(admin: User = Depends(auth.require_admin)):
    """Every demo room, newest first: what the scan found, and which sellers have it."""
    with session() as s:
        rooms = s.exec(select(Room).where(Room.preset.in_(presets.DEMO)).order_by(Room.created_at.desc())).all()
    sellers = presets.sellers_of([r.id for r in rooms])
    return [_demo_out(r, sellers[r.id]) for r in rooms]


@router.put("/api/admin/demo-rooms/{room_id}")
def save_demo_room(room_id: str, body: schemas.DemoRoomIn, admin: User = Depends(auth.require_admin)):
    """Make a room of the admin's own a demo room, or change one: its name, its kind of
    room, and whether every seller has it. Taking it back: `DELETE /api/rooms/{id}/preset`."""
    name = _name(body)
    _own(room_id, admin)
    with session() as s:
        room = s.get(Room, room_id)
        room.preset = "shared" if body.everyone else "given"
        room.preset_name, room.category = name, body.category.strip()
        s.add(room)
        s.commit()
        s.refresh(room)
    room_files.push_later(room_id)  # a preset's files are all kept (`room_files._files`)
    return _demo_out(room, presets.sellers_of([room_id])[room_id])


@router.put("/api/admin/sellers/{seller_id}/demo-rooms")
def give_demo_rooms(seller_id: str, body: schemas.DemoRoomsOfIn, admin: User = Depends(auth.require_admin)):
    """The demo rooms this seller has: exactly these (and the ones every seller has)."""
    wanted = set(body.room_ids)
    with session() as s:
        if s.get(User, seller_id) is None:
            raise HTTPException(404, "no such account")
        known = s.exec(select(Room.id).where(Room.id.in_(wanted), Room.preset.in_(presets.DEMO))).all()
    if set(known) != wanted:
        raise HTTPException(404, "no such demo room")
    presets.give(seller_id, wanted)
    return {"room_ids": sorted(wanted)}


@router.post("/api/admin/rooms/{room_id}/preset")
def share_preset(room_id: str, body: schemas.PresetIn, admin: User = Depends(auth.require_admin)):
    """Make a preset every seller has, from any room: a copy of the admin's own."""
    name = _name(body)
    return _preset_out(presets.copy_room(scanning.find_room(room_id), admin.id, preset="shared", name=name))
