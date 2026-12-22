"""An object the customer clads: a box or a pillar tiled on every side.

The faces of the object, their quads and their grids are the pipeline's (`pipeline/clad.py`,
`pipeline/faces.py`): this module is what needs a room. `clad_faces` reads the room's
gravity and the photo's lines and asks the pipeline, `save_clad` saves the faces into the
scan as one group (replacing a box when asked), and `group_light` lights the group as
one object against the wall it stands on.
"""
from __future__ import annotations

import cv2
import numpy as np
from fastapi import HTTPException

from .. import schemas
from ..models import Room
from ..pipeline import clad, depth, scan
from ..pipeline.render import SRGB_GAMMA
from . import drawing, geometry_cache


def group_light(room_scan: scan.RoomScan, covered: np.ndarray | None,
                 shading: np.ndarray | None) -> dict[str, tuple[np.ndarray, float]]:
    """Per clad object, how its faces are lit: (the pixels their light is measured
    against, a gain on it).

    The reference is the object's largest face (drawn at its own middle brightness,
    like any wall), so the other faces keep their light relative to it (a side in shade
    stays darker than the front; measured against all the faces together, a front
    between a dark side and a bright top was drawn 1.4 x too bright). The gain sets the object
    against the wall it stands on (the plain wall most of its outline borders): as much
    brighter or darker than that wall as the room's light makes it - but by
    `GROUP_GAIN` at most, because every wall is drawn at its own middle brightness, and
    an object in the window's light before a wall in the shade (2.5 x its light, seen
    on a real room) would be bleached. Without the room's light map, or a wall beside
    it: no gain."""
    union: dict[str, np.ndarray] = {}
    largest: dict[str, np.ndarray] = {}
    for x in room_scan.surfaces:
        if x.group:
            on = x.alpha >= 0.5
            union[x.group] = union[x.group] | on if x.group in union else on
            if x.group not in largest or on.sum() > largest[x.group].sum():
                largest[x.group] = on
    walls = [(x, x.alpha >= 0.5) for x in room_scan.surfaces if x.kind == "wall" and not x.group]
    out = {}
    k = np.ones((2 * GROUP_WALL_PX + 1,) * 2, np.uint8)
    for group, on in union.items():
        ref = largest[group] if largest[group].any() else on
        out[group] = (ref, 1.0)
        if shading is None or shading.shape != on.shape:
            continue
        rim = cv2.dilate(on.astype(np.uint8), k).astype(bool) & ~on
        best, best_n = None, 0
        for _, wall_on in walls:
            n = int((rim & wall_on).sum())
            if n > best_n:
                best, best_n = wall_on, n
        if best is None or best_n < GROUP_WALL_MIN_PX:
            continue
        wall = best & ~covered if covered is not None and (best & ~covered).any() else best  # as the wall's own light is read
        ratio = float(np.median(shading[ref])) / max(float(np.median(shading[wall])), 1e-4)
        lo, hi = GROUP_GAIN
        out[group] = (ref, float(np.clip(ratio, lo, hi) ** (1.0 / SRGB_GAMMA)))
    return out


GROUP_WALL_PX = 12  # how far around a clad object the wall behind it is looked for
GROUP_WALL_MIN_PX = 200  # ... and how much of that wall must be there
GROUP_GAIN = (0.7, 1.3)  # how much darker / brighter (linear light) than that wall an object is drawn


def clad_faces(room: Room, img: np.ndarray, mask: np.ndarray, geo: depth.RoomGeometry) -> clad.Clad | None:
    """The faces of the object the customer selected, each with its quad and its grid
    origin; None when the selection is one plane (the caller saves it as one surface)."""
    down, floor = geometry_cache.room_down(room.id, geo)
    return clad.clad_faces(img, mask, geo, down, floor, drawing.photo_lines(room.image))


def save_clad(room_scan: scan.RoomScan, body: schemas.ScanSurfaceIn, c: clad.Clad) -> tuple[str, str | None]:
    """Put a clad object's faces into the scan (under its lock): (group id, the replaced
    surface's id or None). Replacing a face of a box replaces the whole box."""
    surfaces = room_scan.surfaces
    group, replaced = None, None
    if body.replaces is not None:
        old = next((s for s in surfaces if s.id == body.replaces and s.kind == "wall"), None)
        if old is None:
            raise HTTPException(400, f"there is no wall {body.replaces} to replace")
        replaced = old.id
        group = old.group
        gone = {s.id for s in surfaces if s.id == old.id or (old.group and s.group == old.group)}
        surfaces[:] = [s for s in surfaces if s.id not in gone]
    if group is None:
        group = clad.next_group(surfaces)
    clad.add_clad(surfaces, c, group, source="hand")
    surfaces.sort(key=drawing.render_key)  # stable: keeps the scan's order per kind
    return group, replaced
