"""A room's depth points and what is fitted to them, kept between requests.

The points are read from `storage/geometry` once per file version (`room_geometry`);
the floor's plane and gravity (`room_down`) and the walls' one frame (`wall_frames`)
are fitted from them when the room is drawn, and cached by what they were fitted from.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from .. import storage
from ..pipeline import depth, labels, layout, level, scan


def load_geometry(room_id: str) -> depth.RoomGeometry | None:
    p = storage.path("geometry", f"{room_id}.npz")
    return depth.RoomGeometry.load(p) if p.exists() else None


@lru_cache(maxsize=4)
def cached_geometry(room_id: str, mtime_ns: int) -> depth.RoomGeometry | None:
    return load_geometry(room_id)


def room_geometry(room_id: str) -> depth.RoomGeometry | None:
    """The room's points for the compose (which objects stand in front of a slab),
    cached while the file is unchanged."""
    p = storage.path("geometry", f"{room_id}.npz")
    try:
        return cached_geometry(room_id, p.stat().st_mtime_ns)
    except OSError:
        return None


_frames_cache: dict[tuple, dict] = {}


def wall_frames(room_id: str, room_scan: scan.RoomScan, geo: depth.RoomGeometry | None,
                 photo: np.ndarray) -> tuple[dict, dict]:
    """The room's plain walls in the room's one frame: ({wall id: (plane, grid origin)},
    {wall id: its plane in space}) (`level.wall_frames`, `level.wall_planes`), kept while
    the room's scan and points are unchanged. Empty without the room's points or its
    floor: the walls are then drawn as saved."""
    if geo is None or not any(s.kind == "wall" and not s.group for s in room_scan.surfaces):
        return {}, {}
    try:
        key = (room_id, (scan._dir(room_id) / "scan.json").stat().st_mtime_ns,
               storage.path("geometry", f"{room_id}.npz").stat().st_mtime_ns)
    except OSError:
        key = None
    if key is not None and key in _frames_cache:
        return _frames_cache[key]
    down, floor = room_down(room_id, geo)
    if floor is None:
        out = ({}, {})
    else:
        fits = level.wall_planes(room_scan.surfaces, geo, down)
        out = (level.wall_frames(room_scan.surfaces, geo, floor, photo, fits), fits)
    if key is not None:
        if len(_frames_cache) >= 16:
            _frames_cache.clear()
        _frames_cache[key] = out
    return out


def room_down(room_id: str, geo: depth.RoomGeometry) -> tuple[np.ndarray | None, layout.ScanPlane | None]:
    """Gravity (camera frame) and the floor's plane, refitted from the scan's floor labels
    and the room's points; (None, None) without labels or without a floor."""
    lbl = scan.load_labels(room_id)
    if lbl is None:
        return None, None
    pts = layout._class_points(lbl, labels.FLOOR, geo)
    fit = layout._fit_floor(pts, np.random.default_rng(0)) if len(pts) >= layout.MIN_POINTS else None
    if fit is None:
        return None, None
    return fit.normal, layout.ScanPlane("floor", "floor", fit.normal, fit.distance, lbl == labels.FLOOR)
