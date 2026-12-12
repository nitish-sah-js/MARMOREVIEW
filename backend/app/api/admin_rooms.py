"""The admin's rooms: every room, what was fixed in it, and the real-room benchmark.

A room is a customer's photo, so only the admin lists, deletes or freezes one
(`app/benchmark.py` keeps the frozen copies).
"""
from __future__ import annotations

import json
import logging
import shutil
from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import select

from .. import auth, benchmark, storage
from ..models import Room, session, User
from ..pipeline import scan
from ..services import geometry_cache, scanning

log = logging.getLogger("marble")
router = APIRouter()


def _benchmark_block(room_id: str) -> dict:
    meta = benchmark.status(room_id)
    return {"in_benchmark": meta is not None, "frozen_at": meta and meta["frozen_at"],
            "hand_surfaces": meta and meta["hand_surfaces"], "rooms": benchmark.count(),
            # fixed again after it was saved: the saved copy is the older correction
            "changed_since": benchmark.changed_since(room_id, meta)}


@router.get("/api/admin/rooms")
def admin_rooms(limit: int = 200, admin: User = Depends(auth.require_admin)):
    """Every room, newest first: what was fixed by hand, and whether it is in the benchmark,
    so the admin can open the rooms someone corrected and save them as ground truth."""
    limit = max(1, min(limit, 1000))
    with session() as s:
        total = len(s.exec(select(Room.id)).all())
        rooms = s.exec(select(Room).order_by(Room.created_at.desc()).limit(limit)).all()
    out = []
    for room in rooms:
        meta = benchmark.status(room.id)
        fixes = storage.root() / "training" / room.id / "fixes"
        out.append({
            "id": room.id, "image_url": storage.url("rooms", room.image), "width": room.width,
            "height": room.height, "created_at": room.created_at.replace(tzinfo=timezone.utc).isoformat()
            if room.created_at.tzinfo is None else room.created_at.isoformat(),
            **scanning.scan_summary(room.id),
            "fixes": sum(1 for f in fixes.glob("*/meta.json")) if fixes.exists() else 0,
            "in_benchmark": meta is not None,
            "changed_since": benchmark.changed_since(room.id, meta),
        })
    return {"rooms": out, "total": total, "benchmark_rooms": benchmark.count()}


@router.delete("/api/admin/rooms/{room_id}")
def delete_room(room_id: str, admin: User = Depends(auth.require_admin)):
    """Remove a room and what was made from it: its photo, its depth points, its scan,
    the selections drawn on it and its fine-tuning log. For the admin only (the rooms
    are customers' photos).

    The benchmark keeps its own frozen copy of a room it holds (`app/benchmark.py`):
    removing the room here does not take it out of the benchmark. The renders are not
    kept per room and stay until the storage is cleaned."""
    room = scanning.find_room(room_id)
    with scan.room_lock(room_id):
        with session() as s:
            row = s.get(Room, room_id)
            if row is not None:
                s.delete(row)
                s.commit()
        storage.delete_file("rooms", room.image)
        storage.delete_file("geometry", f"{room_id}.npz")
        for d in (scan._dir(room_id), storage.root() / "training" / room_id):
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
