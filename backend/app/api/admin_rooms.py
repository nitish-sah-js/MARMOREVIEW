"""The admin's rooms: every room, what was fixed in it, and the real-room benchmark.

A room is a customer's photo, so only the admin lists, deletes or freezes one
(`app/benchmark.py` keeps the frozen copies).
"""
from __future__ import annotations

import json
import logging
import shutil

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import func, select

from .. import auth, benchmark, storage
from ..models import Marble, Room, session, TileUse, User
from ..pipeline import scan
from ..services import drawing, geometry_cache, label_check, room_files, room_record, scanning

log = logging.getLogger("marble")
router = APIRouter()


def _benchmark_block(room_id: str) -> dict:
    meta = benchmark.status(room_id)
    return {"in_benchmark": meta is not None, "frozen_at": meta and meta["frozen_at"],
            "hand_surfaces": meta and meta["hand_surfaces"], "rooms": benchmark.count(),
            # fixed again after it was saved: the saved copy is the older correction
            "changed_since": benchmark.changed_since(room_id, meta)}


@router.get("/api/admin/room-sellers")
def room_sellers(admin: User = Depends(auth.require_admin)):
    """Who uploaded rooms, the latest upload first: how many each has, how many of them are
    saved as correct ("This room is correct"), and how many were fixed again since."""
    with session() as s:
        rooms = s.exec(select(Room.id, Room.owner_id, Room.created_at)).all()
        people = {u.id: u for u in s.exec(select(User)).all()}
    out: dict[str, dict] = {}
    for room_id, owner_id, created_at in rooms:
        who = people[owner_id]
        row = out.setdefault(owner_id, {
            "owner_id": owner_id, "seller": who.shop_name or who.display_name or who.email, "email": who.email,
            "rooms": 0, "saved": 0, "changed": 0, "last_at": created_at})
        meta = benchmark.status(room_id)
        changed = benchmark.changed_since(room_id, meta)
        row["rooms"] += 1
        row["saved"] += meta is not None and not changed
        row["changed"] += changed
        row["last_at"] = max(row["last_at"], created_at)
    rows = sorted(out.values(), key=lambda r: r["last_at"], reverse=True)
    return [{**r, "last_at": r["last_at"].isoformat()} for r in rows]


@router.get("/api/admin/rooms")
def admin_rooms(limit: int = 50, offset: int = 0, seller_id: str | None = None,
                admin: User = Depends(auth.require_admin)):
    """Every room (or one seller's: `seller_id`), newest first, a page at a time (`limit`
    rooms from `offset`; `total` says how many there are): whose it is, what was laid on it,
    what was fixed by hand, and whether it is in the benchmark (`held_out`: kept to judge a
    model, never trained on)."""
    limit, offset = max(1, min(limit, 500)), max(0, offset)
    whose = [Room.owner_id == seller_id] if seller_id else []
    with session() as s:
        total = s.exec(select(func.count()).select_from(Room).where(*whose)).one()
        rooms = s.exec(select(Room).where(*whose).order_by(Room.created_at.desc(), Room.id.desc())
                       .offset(offset).limit(limit)).all()
        people = {u.id: (u.shop_name or u.display_name or u.email) for u in s.exec(select(User)).all()}
    tiles = room_record.tiles_of([room.id for room in rooms])
    held_out = benchmark.held_out()
    out = []
    for room in rooms:
        meta = benchmark.status(room.id)
        fixes = storage.root() / "training" / room.id / "fixes"
        out.append({
            "id": room.id, "image_url": storage.url("rooms", room.image), "width": room.width,
            "height": room.height, "created_at": room.created_at.isoformat(),
            "owner_id": room.owner_id, "seller": people.get(room.owner_id, ""),
            "preset": room.preset, "preset_name": room.preset_name,
            "tiles": tiles.get(room.id, []),
            "last_render_url": storage.url("renders", room.last_render) if room.last_render else None,
            **scanning.scan_summary(room.id),
            "fixes": sum(1 for f in fixes.glob("*/meta.json")) if fixes.exists() else 0,
            "in_benchmark": meta is not None,
            "changed_since": benchmark.changed_since(room.id, meta),
            "held_out": room.id in held_out,
        })
    return {"rooms": out, "total": total, "benchmark_rooms": benchmark.count()}


@router.get("/api/admin/rooms/{room_id}/label-check")
def label_check_room(room_id: str, admin: User = Depends(auth.require_admin)):
    """The model check: what the label model called floor, wall and countertop against what
    the scan tiles as each (`services/label_check.py`). 409 without a scan."""
    room = scanning.find_room(room_id)
    room_scan = scanning.ok_scan(room_id)
    photo = storage.load_image("rooms", room.image)
    geo = geometry_cache.room_geometry(room_id)
    _, wall_planes = geometry_cache.wall_frames(room_id, room_scan, geo, photo)
    try:
        return label_check.check(room_scan, photo, drawing.photo_lines(room.image), wall_planes, geo)
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.delete("/api/admin/rooms/{room_id}")
def delete_room(room_id: str, admin: User = Depends(auth.require_admin)):
    """Remove a room and what was made from it: its photo, its depth points, its scan,
    its renders, the selections drawn on it and its fine-tuning log. For the admin only (the rooms
    are customers' photos).

    The benchmark keeps its own frozen copy of a room it holds (`app/benchmark.py`):
    removing the room here does not take it out of the benchmark."""
    room = scanning.find_room(room_id)
    with scan.room_lock(room_id):
        with session() as s:
            row = s.get(Room, room_id)
            if row is not None:
                s.delete(row)
                s.commit()
        room_files.forget(room)  # its copy in the bucket, when there is one
        storage.delete_file("rooms", room.image)
        storage.delete_file("geometry", f"{room_id}.npz")
        for d in (scan._dir(room_id), storage.root() / "training" / room_id,
                  storage.root() / "renders" / room_id):
            shutil.rmtree(d, ignore_errors=True)
        masks = storage.root() / "masks"
        for record in masks.glob("*.json") if masks.is_dir() else []:
            try:
                if json.loads(record.read_text(encoding="utf-8")).get("room_id") != room_id:
                    continue
            except (OSError, ValueError):
                continue
            record.with_suffix(".png").unlink(missing_ok=True)
            record.unlink(missing_ok=True)
    geometry_cache.cached_geometry.cache_clear()
    log.info("room %s deleted by the admin", room_id)
    return {"ok": True, "in_benchmark": benchmark.status(room_id) is not None}


@router.get("/api/admin/benchmark/{room_id}")
def benchmark_status(room_id: str, admin: User = Depends(auth.require_admin)):
    """Whether the room is in the real-room benchmark (`app/benchmark.py`)."""
    scanning.find_room(room_id)
    return _benchmark_block(room_id)


@router.post("/api/admin/benchmark/{room_id}")
def benchmark_add(room_id: str, admin: User = Depends(auth.require_admin)):
    """"This room is correct": freeze the room's surfaces, as they are now, as ground truth
    (again, if it is already in: the newer correction replaces the older)."""
    room = scanning.find_room(room_id)
    geo = storage.path("geometry", f"{room_id}.npz")
    if not geo.exists():
        raise HTTPException(409, "this room has no depth data: it cannot be scanned again")
    with scan.room_lock(room_id):
        room_scan = scan.load_scan(room_id)
        if room_scan is None or room_scan.status != "ok" or not room_scan.surfaces:
            raise HTTPException(409, "this room has no surfaces to save")
        benchmark.freeze(room_id, room_scan, storage.load_image("rooms", room.image), geo,
                         by=admin.id, fingerprint=benchmark.scan_fingerprint(room_id))
    log.info("benchmark: room %s saved by %s", room_id, admin.id)
    return _benchmark_block(room_id)


@router.delete("/api/admin/benchmark/{room_id}")
def benchmark_remove(room_id: str, admin: User = Depends(auth.require_admin)):
    """Take the room out of the benchmark (saved by mistake)."""
    try:
        benchmark.remove(room_id)
    except ValueError:
        raise HTTPException(404, "room not found")
    return _benchmark_block(room_id)


@router.get("/api/admin/tile-use")
def tile_use(limit: int = 100, admin: User = Depends(auth.require_admin)):
    """Which tiles are laid on the most rooms, first: the product, whose it is, on how
    many rooms it was tried and when last."""
    with session() as s:
        rows = s.exec(select(TileUse)).all()
        people = {u.id: (u.shop_name or u.display_name or u.email) for u in s.exec(select(User)).all()}
        owners = {m.id: m.owner_id for m in s.exec(select(Marble)).all()}
    tried: dict[str, dict] = {}
    for u in rows:
        t = tried.setdefault(u.marble_id, {"marble_id": u.marble_id, "name": u.marble_name, "rooms": set(),
                                           "last_at": u.at, "seller": people.get(owners.get(u.marble_id, u.owner_id), "")})
        t["rooms"].add(u.room_id)
        if u.at >= t["last_at"]:
            t["last_at"], t["name"] = u.at, u.marble_name
    out = [{**t, "rooms": len(t["rooms"]), "last_at": t["last_at"].isoformat()} for t in tried.values()]
    out.sort(key=lambda t: (-t["rooms"], t["name"]))
    return out[:max(1, min(limit, 1000))]
