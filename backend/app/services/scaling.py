"""The room's one scale, as the endpoints use it.

A width the customer typed or measured is a statement about the whole room
(`pipeline/roomscale.py`): `in_room_scale` turns it into the room's scale,
`set_room_scale` stores it and brings the surfaces saved before it into line.
"""
from __future__ import annotations

import logging

import numpy as np
from fastapi import HTTPException

from ..models import Room, session
from ..pipeline import roomscale, scan
from . import geometry_cache, scanning

log = logging.getLogger("marble")


def room_scale(room: Room) -> float:
    """The room's scale: real mm per mm of the depth model (`pipeline/roomscale.py`)."""
    return float(room.scale or 1.0)


def measure(room: Room, kind: str, mask: np.ndarray, quad) -> float | None:
    """What the depth model takes a quad's width for on the surface under `mask` (its
    own mm), None when the room cannot measure it (`roomscale.measure`)."""
    geo = geometry_cache.room_geometry(room.id)
    if geo is None:
        return None
    down, floor = geometry_cache.room_down(room.id, geo) if kind in ("wall", "floor") else (None, None)
    return roomscale.measure(kind, mask, quad, geo, down, floor)


def in_room_scale(room: Room, kind: str, mask: np.ndarray, quad, width_mm: float,
                   width_set: bool) -> tuple[float, float]:
    """A saved selection in the room's one scale: (its width in the model's mm, the
    room's scale after the save).

    The room measures the yellow area itself. A width the customer typed (or measured:
    `width_set`) is then a statement about the whole room - its scale becomes what was
    typed over what the model measured - and a width nobody typed (the field's own
    estimate, rounded to 10 cm) is not used at all. Only where the room cannot measure
    (no depth points, or not one plane under the selection) is the width the surface's
    own, stored so that it is drawn as typed."""
    k = room_scale(room)
    model = measure(room, kind, mask, quad)
    if model is None:
        return width_mm / k, k
    if not width_set:
        return model, k
    new = width_mm / model
    if not roomscale.MIN_SCALE <= new <= roomscale.MAX_SCALE:
        raise HTTPException(400, f"{width_mm / 1000:g} m would make the room {new:.2g} times the size the photo "
                                 "shows. Check the number: it is the width of the yellow area, in metres.")
    return model, (k if abs(new / k - 1.0) <= roomscale.SAME else new)


def set_room_scale(room_id: str, k: float, room_scan: scan.RoomScan) -> None:
    """Make `k` the room's scale (call under the room's lock, before the scan is saved).

    The surfaces made by hand before the room had one scale carry a width of their own
    (a floor drawn with it, a wall never): where the room can measure them, they join
    its scale now - the customer has just said how large the room is."""
    with session() as s:
        r = s.get(Room, room_id)
        r.scale = float(k)
        s.add(r)
        s.commit()
    geo = geometry_cache.room_geometry(room_id)
    if geo is None:
        return
    down, floor = geometry_cache.room_down(room_id, geo)
    for x in room_scan.surfaces:
        if x.source != "hand" or x.group or x.kind not in scanning.SURFACE_NAMES or x.plane.source != "quad":
            continue
        model = roomscale.measure(x.kind, x.alpha >= scan.ALPHA_ON, x.plane.quad, geo, down, floor)
        if model is not None and abs(x.plane.width_mm / model - 1.0) > roomscale.OFF:
            ratio = model / x.plane.width_mm
            x.plane = roomscale.resized(x.plane, model)
            x.offset_mm = (x.offset_mm[0] * ratio, x.offset_mm[1] * ratio)
    log.info("room %s: scale %.3f (the customer's measurement)", room_id, k)
