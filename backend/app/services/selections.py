"""A selection in the manual editor: its mask, its record, and what the customer did to it.

Every edit stores a mask and a record naming its parent (`save_mask`); the save walks
that chain back (`edits`) to know what was added and what was cut. `selection` and
`selection_block` are the answer the editor gets for a selection.
"""
from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass

import cv2
import numpy as np
from fastapi import HTTPException

from .. import storage
from ..models import Room, session
from ..pipeline import geometry, lasso, roomscale
from . import geometry_cache, scaling

log = logging.getLogger("marble")


def save_mask(room_id: str, mask: np.ndarray, record: dict) -> str:
    """Store a selection mask and its record (`masks/{id}.json`: where it came from;
    loop edits name their `parent`, so a saved surface can tell what the user changed)."""
    mask_id = storage.new_id()
    storage.save_image("masks", f"{mask_id}.png", mask.astype(np.uint8) * 255)
    storage.path("masks", f"{mask_id}.json").write_text(
        json.dumps({**record, "room_id": room_id}), encoding="utf-8")
    return mask_id


def selection(room: Room, img: np.ndarray, mask: np.ndarray, surface: str, segmenter: str,
               record: dict) -> dict:
    """Store the mask and estimate its plane: the selection as the editor gets it."""
    mask_id = save_mask(room.id, mask, record)
    geo = geometry_cache.load_geometry(room.id)
    points = geometry.sample_points(geo.points, geo.valid, geo.stride, mask) if geo else None
    plane = geometry.auto_plane(
        img, mask, surface, room.focal_px,
        focal_known=room.focal_source != "default", points=points,
    )
    if plane.focal_px and room.focal_source == "default" and plane.focal_px != room.focal_px:
        # Vanishing points measured the focal length: keep it for this room's later edits.
        with session() as s:
            r = s.get(Room, room.id)
            r.focal_px, r.focal_source = plane.focal_px, "vanishing"
            s.add(r)
            s.commit()
    log.debug("plane %s via %s (f=%.0f)", room.id, plane.source, plane.focal_px or room.focal_px)
    return selection_block(mask_id, mask, segmenter, plane, room.focal_px, scaling.room_scale(room))


def selection_block(mask_id: str, mask: np.ndarray, segmenter: str, plane: geometry.Plane,
                     focal_px: float, scale: float = 1.0) -> dict:
    """A selection as the editor gets it. `plane` is in the model's mm; the sizes the
    customer reads are in the room's scale (`scale`)."""
    plane = roomscale.scaled_plane(plane, scale)
    source = plane.source if plane.source in ("points", "vanishing", "fallback") else "manual"
    return {
        "mask_id": mask_id,
        "overlay": overlay_png(mask),
        "segmenter": segmenter,
        "quad": plane.quad.round(2).tolist(),
        "quad_width_mm": round(plane.width_mm, 1),
        "quad_height_mm": round(plane.height_mm, 1),
        "geometry_source": source,
        "focal_px": round(plane.focal_px or focal_px, 1),
    }


def overlay_png(mask: np.ndarray) -> str:
    rgba = np.zeros((*mask.shape, 4), np.uint8)
    rgba[mask] = (255, 140, 30, 110)  # BGRA: blue-ish tint
    ok, buf = cv2.imencode(".png", rgba)
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode()


def load_mask(room: Room, mask_id: str) -> np.ndarray:
    """A stored selection mask (bool) of this room; 404 / 400 if unusable."""
    try:
        mask = storage.load_image("masks", f"{mask_id}.png", cv2.IMREAD_GRAYSCALE) > 127
    except FileNotFoundError:
        raise HTTPException(404, "mask not found, select the surface again")
    record = mask_record(mask_id)
    if mask.shape != (room.height, room.width) or record.get("room_id", room.id) != room.id:
        raise HTTPException(400, "mask does not belong to this room")
    return mask


def mask_record(mask_id: str) -> dict:
    """A mask's record (see `save_mask`); {} for masks stored without one."""
    p = storage.path("masks", f"{mask_id}.json")
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}


MAX_EDITS = 200  # a selection's history is read back at most this far


@dataclass
class Edits:
    """What the user did to reach a selection, from its mask records."""
    origin: str  # how the history starts: scan | clicks | loop | unknown
    start: np.ndarray | None  # the scan outline it started from (origin scan)
    loops: list[dict]  # [{mode, polygon}], oldest first
    added: np.ndarray  # pixels add loops put into the selection (and still in it)
    cut: np.ndarray  # pixels cut loops took out (and still out)
    # What the user saw selected and kept, so the save must not cut it by the labels:
    # what add loops put in, what they were drawn over (already selected or not), and
    # the surface's own outline the fix started from (it passed the cut when it was made).
    kept: np.ndarray


def edits(room: Room, mask_id: str, final: np.ndarray) -> Edits:
    chain = []  # (mask_id, record), newest first
    seen = set()
    while mask_id and mask_id not in seen and len(chain) < MAX_EDITS:
        seen.add(mask_id)
        record = mask_record(mask_id)
        if record.get("room_id", room.id) != room.id:
            break
        chain.append((mask_id, record))
        mask_id = record.get("parent") if record.get("origin") == "loop" else None
    chain.reverse()
    added, cut, drawn = np.zeros_like(final), np.zeros_like(final), np.zeros_like(final)
    loops, prev = [], None
    for mid, record in chain:
        try:
            m = storage.load_image("masks", f"{mid}.png", cv2.IMREAD_GRAYSCALE) > 127
        except FileNotFoundError:
            m = None
        if m is not None and m.shape != final.shape:
            m = None
        if record.get("origin") == "loop":
            mode = record.get("mode")
            exact = record.get("snap") is False
            loops.append({"mode": mode, "polygon": record.get("polygon", []), "snap": not exact})
            if m is not None and (prev is not None or (mode == "redraw" and exact)):
                before = prev if prev is not None else np.zeros_like(m)
                if mode == "add" or (mode == "redraw" and exact):  # the user's own outline
                    added |= m & ~before
                    polygon = record.get("polygon") or []
                    if len(polygon) >= 3:  # drawn over pixels already in: they are meant too
                        drawn |= m & lasso.loop_mask(m.shape, lasso.snap_to_border(polygon, m.shape))
                elif mode == "cut":
                    cut |= before & ~m
                elif mode == "edge":  # a drawn straight edge: both what it filled and trimmed
                    added |= m & ~before
                    cut |= before & ~m
        prev = m
    root = chain[0][1] if chain else {}
    start = None
    if root.get("origin") == "scan" and chain:
        try:
            start = storage.load_image("masks", f"{chain[0][0]}.png", cv2.IMREAD_GRAYSCALE) > 127
        except FileNotFoundError:
            start = None
    kept = (added | drawn | (start if start is not None and start.shape == final.shape else False)) & final
    return Edits(root.get("origin", "unknown"), start, loops, added & final, cut & ~final, kept)


def mask_and_plane(room: Room, mask_id: str, quad, width_mm: float,
                    height_mm: float | None) -> tuple[np.ndarray, geometry.Plane]:
    """The stored selection mask (bool) and the plane of a user-edited quad; 404 / 400 if unusable.

    Without `height_mm` the height is derived from the quad's perspective."""
    mask = load_mask(room, mask_id)
    if not geometry.quad_is_valid(quad):
        raise HTTPException(400, "the yellow area is twisted, move its corners so they don't cross")
    if height_mm:
        plane = geometry.Plane(np.array(quad, np.float64), width_mm, height_mm)
    else:
        plane = geometry.plane_from_quad(quad, width_mm, room.focal_px, room.width, room.height)
    return mask, plane
