"""The manual editor: a selection by clicks, loops or a straight edge, and its preview.

`POST /api/render` draws one selection with one tile, with the same helpers the room
view uses (`services/drawing.py`). The endpoint is named `render`, so the render
*module* is never imported under that name here: its functions are.
"""
from __future__ import annotations

import logging
import time

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException

from .. import auth, schemas, storage
from ..models import Marble, session, User
from ..pipeline import config, countertop, intrinsic, lasso, roomscale, scan, straighten
from ..pipeline.render import render_surface
from ..pipeline.segment import get_segmenter
from ..products import DEFAULT_EDGE_PROFILE, DEFAULT_OVERHANG_MM, DEFAULT_THICKNESS_MM, product_texture
from ..services import drawing, geometry_cache, scaling, scanning, selections

log = logging.getLogger("marble")
router = APIRouter()


@router.post("/api/rooms/{room_id}/segment")
def segment_room(room_id: str, body: schemas.SegmentIn, user: User = Depends(auth.require_user)):
    if len(body.points) != len(body.labels):
        raise HTTPException(400, "points and labels must have the same length")
    if 1 not in body.labels:
        raise HTTPException(400, "at least one include point is required")
    room = scanning.own_room(room_id, user)
    img = storage.load_image("rooms", room.image)
    seg = get_segmenter()
    t = time.perf_counter()
    mask = seg.segment(room_id, img, body.points, body.labels)
    log.info("segment %s via %s in %.2fs", room_id, seg.name, time.perf_counter() - t)
    if not mask.any():
        raise HTTPException(422, "could not find a surface at that point, try another spot")
    return selections.selection(room, img, mask, body.surface, seg.name,
                      {"origin": "clicks", "surface": body.surface})


@router.post("/api/rooms/{room_id}/segment/loop")
def segment_loop(room_id: str, body: schemas.LoopIn, user: User = Depends(auth.require_user)):
    """Edit a selection with a rough loop: redraw it, add to it or cut from it; the model
    draws the exact outline inside the loop (pipeline/lasso.py)."""
    room = scanning.own_room(room_id, user)
    if body.mode != "redraw" and not body.base_mask_id:
        raise HTTPException(400, f"{body.mode} needs the selection to change (base_mask_id)")
    base = selections.load_mask(room, body.base_mask_id) if body.base_mask_id else None
    img = storage.load_image("rooms", room.image)
    seg = get_segmenter()
    try:
        mask = lasso.apply_loop(img, body.polygon, body.mode, base, scan.load_labels(room_id), seg, room_id,
                                geo=geometry_cache.load_geometry(room_id), snap=body.snap)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not mask.any():
        raise HTTPException(422, "could not find the surface inside the loop" if body.mode == "redraw"
                            else "that would remove the whole selection")
    record = {"origin": "loop", "parent": body.base_mask_id, "mode": body.mode, "surface": body.surface,
              "snap": body.snap, "polygon": [[round(x, 1), round(y, 1)] for x, y in body.polygon]}
    return selections.selection(room, img, mask, body.surface, seg.name, record)


@router.post("/api/rooms/{room_id}/segment/edge")
def segment_edge(room_id: str, body: schemas.EdgeIn, user: User = Depends(auth.require_user)):
    """The "Edge" tool: the selection's edge along a drawn straight line made exactly
    straight (trimmed past it, gaps up to it filled; `lasso.apply_edge`). Stored like a
    loop edit (record mode "edge"), so a saved surface keeps what it filled."""
    room = scanning.own_room(room_id, user)
    base = selections.load_mask(room, body.base_mask_id)
    try:
        mask = lasso.apply_edge(base, body.line)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not mask.any():
        raise HTTPException(422, "that would remove the whole selection")
    if (mask == base).all():
        raise HTTPException(422, "the edge is already straight there, or too far from the line: "
                                 "draw the line right along the edge of the tiled area")
    x1, y1, x2, y2 = body.line
    record = {"origin": "loop", "parent": body.base_mask_id, "mode": "edge", "surface": body.surface,
              "snap": False, "polygon": [[round(x1, 1), round(y1, 1)], [round(x2, 1), round(y2, 1)]]}
    # The segmenter's name as for any selection (the editor shows it; the edge used no model).
    return selections.selection(room, storage.load_image("rooms", room.image), mask, body.surface,
                      get_segmenter().name, record)


@router.post("/api/rooms/{room_id}/scan/surfaces/{surface_id}/selection")
def surface_selection(room_id: str, surface_id: str, user: User = Depends(auth.require_user)):
    """A scanned surface as an editable selection (its outline as a mask, its own plane),
    the starting point of "Fix a surface"."""
    room = scanning.own_room(room_id, user)
    room_scan = scan.load_scan(room_id)
    surf = next((s for s in room_scan.surfaces if s.id == surface_id), None) if room_scan else None
    if surf is None:
        raise HTTPException(404, f"there is no surface {surface_id}")
    if surf.kind not in scanning.SURFACE_NAMES:
        raise HTTPException(400, f"{surf.label} cannot be edited on its own")
    mask = surf.alpha >= scan.ALPHA_ON
    if surf.group:  # a face of a clad object: the object is fixed as a whole
        for x in room_scan.surfaces:
            if x.group == surf.group:
                mask |= x.alpha >= scan.ALPHA_ON
    if not mask.any():
        raise HTTPException(422, f"{surf.label} has no visible area")
    mask_id = selections.save_mask(room_id, mask, {"origin": "scan", "surface_id": surface_id, "surface": surf.kind})
    plane = surf.plane
    if surf.source == "hand" and not surf.group and plane.source == "quad":
        # A surface made by hand: the size the room gives its yellow area is the one it
        # is saved with again (and, for a wall, the one it is drawn with) - not a width
        # of its own from before the room had one scale.
        model = scaling.measure(room, surf.kind, mask, plane.quad)
        if model is not None:
            plane = roomscale.resized(plane, model)
    return selections.selection_block(mask_id, mask, get_segmenter().name, plane, room.focal_px, scaling.room_scale(room))


@router.post("/api/render")
def render(body: schemas.RenderIn, user: User = Depends(auth.require_user)):
    room = scanning.own_room(body.room_id, user)
    # the caller may only lay a product they may see: their own (the admin: any)
    auth.owned_marble(user, body.marble_id)
    img = storage.load_image("rooms", room.image)
    mask, plane = selections.mask_and_plane(room, body.mask_id, body.quad, body.quad_width_mm, body.quad_height_mm)
    # The surface as the room would be drawn after a save (`scaling.in_room_scale`): in the
    # scale the typed width gives the room, or - nothing typed - at the room's own
    # size for the yellow area, not the rounded number the field holds.
    k = scaling.room_scale(room)
    model = scaling.measure(room, body.surface, mask, body.quad)
    if model is not None:
        if body.width_set:
            k = body.quad_width_mm / model
        plane = roomscale.resized(plane, model * k)
    texture, marble_finish = product_texture(body.marble_id, body.layout, body.grout_mm, body.grout_color.lower())

    t = time.perf_counter()
    # The selection's edge softened like render_surface does, then its straight runs straightened.
    room_labels = scan.load_labels(body.room_id)
    alpha = straighten.straighten_alpha(cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 0.8), img,
                                        drawing.photo_lines(room.image), drawing.not_this_surface(room_labels, "floor"))
    shading, shading_key = intrinsic.load_shading(body.room_id), intrinsic.shading_key(body.room_id)
    covered = drawing.covered(room_labels, mask.shape)
    finish = body.finish or marble_finish

    def draw(img_, surf, alpha_, gain, cov):
        return render_surface(img_, alpha_, surf.plane, texture, finish, body.rotation_deg,
                              surf.offset_mm, shading=shading, grout_mm=body.grout_mm,
                              shading_key=shading_key, covered=cov, shading_gain=gain,
                              object_is_surface=surf.kind != "counter_edge")

    top = drawing.HandFace("hand", {}, plane, (0.0, 0.0), kind="countertop", alpha=alpha)
    # A countertop drawn by hand gets its slab too, as the automatic scan gives it:
    # the front edge, the face below it and the light on it - the same slab model.
    if body.surface == "countertop" and config.slab_edge_enabled():
        with session() as s:
            marble = s.get(Marble, body.marble_id)
        spec = countertop.SlabSpec(marble.thickness_mm if marble is not None else DEFAULT_THICKNESS_MM,
                                   marble.overhang_mm if marble is not None else DEFAULT_OVERHANG_MM,
                                   marble.edge_profile if marble is not None else DEFAULT_EDGE_PROFILE)
        geo = geometry_cache.room_geometry(room.id)
        focal = geo.focal_px if geo is not None else room.focal_px
        # the faces are fitted in the model's mm, the slab is the product's: real mm
        faces = [roomscale.scaled_surface(f, k)
                 for f in drawing.hand_faces(room, img, mask, plane, spec.thickness_mm / k, focal)]
        out = countertop.render_worktop(img, img, top, faces, spec, draw, label_map=room_labels,
                                        geo=roomscale.scaled_geometry(geo, k), covered=covered,
                                        straighten_top=False)
    else:
        out = draw(img, top, alpha, 1.0, covered)
    log.info("render %s in %.2fs", body.room_id, time.perf_counter() - t)
    name = f"{room.id}/{storage.new_id()}.jpg"  # in the room's own folder: the file is the room's owner's
    storage.save_image("renders", name, out)
    return {"image_url": storage.url("renders", name), "quad_height_mm": round(plane.height_mm, 1)}
