"""A room: its upload, its scan, and the surfaces a customer adds, splits or removes.

The upload runs the models once (`services/scanning.py`); every later request works
on the stored scan, under `scan.room_lock`.
"""
from __future__ import annotations

import logging
import re

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from . import accounts
from .. import auth, schemas, storage, training
from ..models import Room, session, User
from ..pipeline import countertop, coverage, geometry, labels, layout, partition, roomscale, scan, slab_edge
from ..products import PRODUCT_SURFACE
from ..services import cladding, drawing, geometry_cache, presets, room_files, scaling, scanning, selections

log = logging.getLogger("marble")
router = APIRouter()


@router.post("/api/rooms")
async def create_room(image: UploadFile = File(...),
                      exif_head: UploadFile | None = File(None),
                      ticket: str | None = Form(None),
                      visit: str | None = Form(None),
                      user: auth.Caller = Depends(auth.require_caller)):
    """A room photo, its scan and its lighting. The room is the caller's own.

    The scan waits its turn at the GPU (`scanning.scan_upload`). `ticket` is a token
    the browser makes up: while the upload waits, `/api/scan-queue/{ticket}` says how
    many rooms are ahead of it.

    `visit`: the photo came from a phone (`/api/phone-upload`), and that visit gets a copy
    of the scanned room, so it is scanned once.

    `exif_head` is the first 64 KB of the original photo: the browser shrinks
    the photo before uploading it (which drops the EXIF block), and those bytes
    still carry the photo's focal length.
    """
    if ticket is not None and not _TICKET.fullmatch(ticket):
        raise HTTPException(422, "ticket: 8 to 64 letters, digits, - or _")
    accounts.guest_limit(user, "guest-upload", 10)
    data = await image.read()
    try:
        img = storage.decode_image(data, storage.MAX_ROOM_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    h, w = img.shape[:2]
    rid = storage.new_id()
    fname = f"{rid}.jpg"
    storage.save_image("rooms", fname, img, quality=95)
    exif_focal = scanning.exif_focal(data, w, h)
    head_received = False
    if exif_focal is None and exif_head is not None:
        # The EXIF block sits at the start of a JPEG (byte 20 in a normal file),
        # so the head the browser sent still has it.
        head_received = True
        exif_focal = scanning.exif_focal(await exif_head.read(), w, h)
    focal, source = (exif_focal, "exif") if exif_focal else (geometry.default_focal(w, h), "default")
    try:
        geo, room_scan = await run_in_threadpool(scanning.scan_upload, rid, img, exif_focal, ticket or "")
    except HTTPException:  # no worker took it: there is no room, so its photo is nobody's
        storage.delete_file("rooms", fname)
        raise
    if geo is not None and not exif_focal:
        focal, source = geo.focal_px, "moge"
    log.debug("room %s: focal %.0f px (%s), exif %s, moge %s, head %s", rid, focal, source,
              f"{exif_focal:.0f}" if exif_focal else "none",
              f"{geo.focal_px:.0f}" if geo is not None else "none",
              "yes" if head_received else "no")
    room = Room(id=rid, owner_id=user.id, image=fname, width=w, height=h, focal_px=focal, focal_source=source,
                focal_exif_px=exif_focal, exif_head_received=head_received,
                guest_id=user.visit if auth.is_guest(user) else None)
    with session() as s:
        s.add(room)
        s.commit()
        s.refresh(room)  # (read again while the session is open: the answer names it)
    room_files.push_later(rid)  # with a bucket: its copy that outlives this disk
    if visit and not auth.is_guest(user) and auth.live_visit(visit, user.id):
        try:
            await run_in_threadpool(presets.copy_room, room, user.id, guest_id=visit)
        except Exception:  # the seller's own room is there: the phone goes without its copy
            log.exception("room %s: no copy for the phone", rid)
    return scanning.room_block(room, user, room_scan)


# What a browser's ticket looks like.
_TICKET = re.compile(r"[A-Za-z0-9_-]{8,64}")


@router.get("/api/scan-queue/{ticket}")
def queue_place(ticket: str, user: auth.Caller = Depends(auth.require_caller)):
    """How many rooms are ahead of the upload that carries this ticket (0: it is being
    scanned now; null: it is not in the line - not arrived yet, or done)."""
    return {"ahead": scanning.ahead(ticket)}


@router.get("/api/rooms/{room_id}")
def get_room(room_id: str, user: auth.Caller = Depends(auth.require_caller)):
    """A room as the upload returned it, with its current scan (splits and part tiles
    included): the room page reopens a room from its link."""
    return scanning.room_block(scanning.own_room(room_id, user), user)


@router.get("/api/rooms/{room_id}/scan")
def get_scan(room_id: str, user: auth.Caller = Depends(auth.require_caller)):
    scanning.own_room(room_id, user)
    return scan.scan_block(scan.load_scan(room_id))


@router.put("/api/rooms/{room_id}/scan/surfaces/{surface_id}/splits")
def set_splits(room_id: str, surface_id: str, body: schemas.SplitsIn,
               user: auth.Caller = Depends(auth.require_caller)):
    """Split a scanned surface with straight lines into parts and choose each part's tile
    (`pipeline/partition.py`); an empty list of lines removes the split."""
    room = scanning.own_room(room_id, user)
    for x1, y1, x2, y2 in body.lines:
        if not all(np.isfinite([x1, y1, x2, y2])) or np.hypot(x2 - x1, y2 - y1) < partition.MIN_LINE_PX:
            raise HTTPException(400, "a split line needs two different points")
        if not (-room.width <= min(x1, x2) and max(x1, x2) <= 2 * room.width
                and -room.height <= min(y1, y2) and max(y1, y2) <= 2 * room.height):
            raise HTTPException(400, "a split line is outside the photo")
    for key in body.parts:
        if not partition.valid_key(key, len(body.lines)):
            raise HTTPException(400, f"part {key!r} does not match the {len(body.lines)} line(s)")
    with scan.room_lock(room_id):  # load-modify-save
        room_scan = scan.load_scan(room_id)
        surf = next((x for x in room_scan.surfaces if x.id == surface_id), None) if room_scan else None
        if surf is None:
            raise HTTPException(404, f"there is no surface {surface_id}")
        if surf.kind not in scanning.SURFACE_NAMES:
            raise HTTPException(400, f"{surf.label} cannot be split on its own")
        for key, marble_id in body.parts.items():
            if marble_id is None:
                continue
            # a part may only be tiled with a product the caller may see
            m = auth.owned_marble(user, marble_id)
            if PRODUCT_SURFACE[surf.kind] not in set(m.surfaces.split(",")):
                raise HTTPException(400, f"{m.name} is not offered for {surf.label.lower()}")
        surf.splits = [list(map(float, ln)) for ln in body.lines]
        surf.parts = dict(body.parts) if body.lines else {}
        scan.save_scan(room_id, room_scan)
    room_files.push_later(room_id)
    log.info("scan %s: %s split by %d line(s), %d part(s) set", room_id, surface_id, len(body.lines), len(surf.parts))
    return scan.scan_block(room_scan)


@router.post("/api/rooms/{room_id}/scan/surfaces")
def add_scan_surface(room_id: str, body: schemas.ScanSurfaceIn, user: User = Depends(auth.require_user)):
    """Add a hand-selected surface to the room scan, or replace one of the same kind.

    Works without an automatic scan too: the scan then holds just the hand-added surfaces."""
    room = scanning.own_room(room_id, user)
    if body.clad and body.kind != "wall":
        raise HTTPException(400, "only a wall can be saved as an object's faces")
    mask, plane = selections.mask_and_plane(room, body.mask_id, body.quad, body.quad_width_mm, body.quad_height_mm)
    # The surface is stored in the model's mm, and the room's scale says how large that
    # is: a typed width changes the scale (for every surface), not this surface alone.
    width, k = scaling.in_room_scale(room, body.kind, mask, body.quad, body.quad_width_mm, body.width_set)
    plane = roomscale.resized(plane, width)
    rescaled = k != scaling.room_scale(room)
    real = roomscale.scaled_plane(plane, k)  # as the customer sees it: what the log keeps
    edits = selections.edits(room, body.mask_id, mask)
    clad_note = None
    if body.clad:
        geo = geometry_cache.load_geometry(room.id)
        clad = None
        if geo is None:
            clad_note = {"faces": 1, "reason": "no_depth"}
        else:
            clad = cladding.clad_faces(room, storage.load_image("rooms", room.image), mask, geo)
            if clad is None:
                clad_note = {"faces": 1, "reason": "one_plane"}
        if clad is not None:
            with scan.room_lock(room_id):
                room_scan = scan.load_scan(room_id)
                if room_scan is None or room_scan.status != "ok":
                    room_scan = scan.RoomScan("ok", [], room_scan.labels if room_scan else None)
                group, replaced = cladding.save_clad(room_scan, body, clad)
                if rescaled:
                    scaling.set_room_scale(room_id, k, room_scan)
                room_scan.leftovers = []  # the pixels it described are not the scan's any more
                scan.save_scan(room_id, room_scan)
            training.log_fix(room_id, room.image, body.kind, group, replaced, mask, body.quad,
                             real.width_mm, real.height_mm, origin=edits.origin, start=edits.start,
                             loops=edits.loops, added=edits.added, cut=edits.cut, scale=k)
            room_files.push_later(room_id)
            log.info("scan %s: %s clad by hand as %d face(s)", room_id, group, len(clad.faces))
            return {**scan.scan_block(room_scan), "clad": {"group": group, "faces": len(clad.faces)}}

    with scan.room_lock(room_id):  # load-modify-save: concurrent edits must not lose one
        room_scan = scan.load_scan(room_id)
        if room_scan is None or room_scan.status != "ok":
            room_scan = scan.RoomScan("ok", [], room_scan.labels if room_scan else None)
        surfaces = room_scan.surfaces
        prefix, name = scanning.SURFACE_NAMES[body.kind]
        if body.kind == "floor":
            if body.replaces not in (None, "floor"):
                raise HTTPException(400, "a floor can only replace the floor")
            index = next((k for k, s in enumerate(surfaces) if s.id == "floor"), None)
        elif body.replaces is not None:
            index = next((k for k, s in enumerate(surfaces) if s.id == body.replaces and s.kind == body.kind), None)
            if index is None:
                raise HTTPException(400, f"there is no {body.kind} {body.replaces} to replace")
        else:
            index = None

        alpha = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 0.8)
        if room_scan.labels is not None:
            img = storage.load_image("rooms", room.image)
            # Like the scan: walls and floors stay clear of countertops too.
            codes = {labels.OBJECT} if body.kind == "countertop" else {labels.OBJECT, labels.COUNTERTOP}
            cut = coverage.object_alpha(img, room_scan.labels, codes)
            # What the user circled in with "add", or kept from the surface they started
            # from, is theirs, whatever the labels say: the save is what the editor showed.
            cut[edits.kept] = 0.0
            alpha *= 1.0 - cut

        if index is not None:
            old = surfaces[index]
            sid = old.id
            label = old.label
            if old.group:
                # A face of a clad object, saved as a plain surface: the customer says it is
                # not a box. The faces were made together from one selection (the editor
                # started from all of them), so they go together: the object is this one
                # wall now. Keeping the others left them under it, tiled twice.
                surfaces[:] = [x for x in surfaces if x.id == old.id or x.group != old.group]
                index = next(k for k, x in enumerate(surfaces) if x.id == old.id)
                label = scan.plain_label(old)
            # The split lines are photo coordinates: they still cut the corrected surface.
            surfaces[index] = scan.ScanSurface(old.id, old.kind, label, plane, (0.0, 0.0), alpha,
                                               old.splits, old.parts, source="hand")
            if old.kind == "countertop":
                # The scanned front edges were fitted to the old top; they no longer match.
                surfaces[:] = [x for x in surfaces if countertop.top_id_of(x.id) != old.id]
        else:
            if body.kind == "floor":
                sid, label = "floor", "Floor"
            else:
                taken = {s.id for s in surfaces}
                n = 1
                while f"{prefix}-{n}" in taken:
                    n += 1
                sid, label = f"{prefix}-{n}", f"{name} {n}"
            surfaces.append(scan.ScanSurface(sid, body.kind, label, plane, (0.0, 0.0), alpha,
                                             source="hand"))
        if body.kind == "countertop":
            # The slab's faces, fitted to the customer's own outline (the same faces
            # the editor draws), with the geometry the slab is built from: the
            # product's thickness, overhang and profile apply as on a scanned top.
            top_label = next(x.label for x in surfaces if x.id == sid)
            geo = geometry_cache.load_geometry(room.id)
            focal = geo.focal_px if geo is not None else room.focal_px
            img = storage.load_image("rooms", room.image)
            for j, face in enumerate(drawing.hand_faces(room, img, mask, plane, layout.SLAB_BAND_MM, focal)):
                band = slab_edge.band_alpha(np.array(face.edge["top_normal"]), face.edge["top_distance"],
                                            np.array(face.edge["face_normal"]), face.edge["face_distance"],
                                            slab_edge.columns_from_ranges(face.edge["col_ranges"]),
                                            mask.shape, face.edge["focal_px"], mask.shape[1] / 2,
                                            mask.shape[0] / 2, np.array(face.edge["down"]),
                                            layout.SLAB_BAND_MM)
                surfaces.append(scan.ScanSurface(
                    f"{sid}-edge" + ("" if j == 0 else str(j + 1)), "counter_edge", f"{top_label} edge",
                    face.plane, face.offset_mm, band, edge=face.edge, source="hand"))
        surfaces.sort(key=drawing.render_key)  # stable: keeps the scan's order per kind
        if rescaled:
            scaling.set_room_scale(room_id, k, room_scan)
        room_scan.leftovers = []  # the pixels it described are not the scan's any more
        scan.save_scan(room_id, room_scan)
    training.log_fix(room_id, room.image, body.kind, sid, sid if index is not None else None,
                     mask, body.quad, real.width_mm, real.height_mm,
                     origin=edits.origin, start=edits.start, loops=edits.loops, added=edits.added, cut=edits.cut,
                     scale=k)
    room_files.push_later(room_id)
    log.info("scan %s: %s %s by hand", room_id, "replaced" if index is not None else "added", sid)
    block = scan.scan_block(room_scan)
    return {**block, "clad": clad_note} if clad_note else block


@router.delete("/api/rooms/{room_id}/scan/surfaces/{surface_id}")
def remove_scan_surface(room_id: str, surface_id: str, user: User = Depends(auth.require_user)):
    """Take a surface out of the room scan: one the scan should not have found, or two
    walls it found as one (removed, then drawn again one by one with "Add a missing wall").

    What was made together goes together: a clad object's faces, a countertop's front
    faces. The rest of the scan is left as it is."""
    room = scanning.own_room(room_id, user)
    with scan.room_lock(room_id):  # load-modify-save: concurrent edits must not lose one
        room_scan = scan.load_scan(room_id)
        surf = next((s for s in room_scan.surfaces if s.id == surface_id), None) if room_scan else None
        if surf is None:
            raise HTTPException(404, f"there is no surface {surface_id}")
        if surf.kind not in scanning.SURFACE_NAMES:
            raise HTTPException(400, f"{surf.label} cannot be removed on its own")

        def goes(x) -> bool:
            if x.id == surf.id:
                return True
            if surf.group and x.group == surf.group:
                return True
            return surf.kind == "countertop" and countertop.top_id_of(x.id) == surf.id

        removed = [x for x in room_scan.surfaces if goes(x)]
        room_scan.surfaces[:] = [x for x in room_scan.surfaces if not goes(x)]
        room_scan.leftovers = []  # the pixels it described are not the scan's any more
        scan.save_scan(room_id, room_scan)
    training.log_removed(room_id, room.image, surf.kind, removed)
    room_files.push_later(room_id)
    log.info("scan %s: %s removed by hand (%d surface(s))", room_id, surface_id, len(removed))
    return scan.scan_block(room_scan)
