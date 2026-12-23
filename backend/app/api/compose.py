"""The room view: every chosen surface of a room drawn with its tile, as one image.

The one place a room is put together: the room's scale (`pipeline/roomscale.py`), the
walls' one frame, each surface's parts, the clad objects' light, and the band last.
"""
from __future__ import annotations

import logging

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Response

from .. import auth, logs, schemas, storage
from ..pipeline import band, config, countertop, intrinsic, roomscale, skirting
from ..pipeline.render import render_surface
from ..products import (DEFAULT_EDGE_PROFILE, DEFAULT_OVERHANG_MM, DEFAULT_THICKNESS_MM, PRODUCT_SURFACE,
                        product_texture)
from ..services import cladding, drawing, geometry_cache, room_record, scaling, scanning

log = logging.getLogger("marble")
router = APIRouter()


@router.post("/api/rooms/{room_id}/compose")
def compose(room_id: str, body: schemas.ComposeIn, user: auth.Caller = Depends(auth.require_caller)):
    """Render several scanned surfaces (each layer: one product and look) into one image.
    It is the room's finished picture from now on, and the tiles on it are on record."""
    steps = logs.Steps()
    out, mode, laid = draw(room_id, body, user, steps)
    name = f"{room_id}/{storage.new_id()}.jpg"  # in the room's own folder: the file is the room's owner's
    storage.save_image("renders", name, out)
    steps.done("save")
    log.info("image %s: %dx%d drawn in %s", room_id[:4], out.shape[1], out.shape[0], steps, extra=logs.GOOD)
    room_record.laid(room_id, user.id, laid)
    room_record.finished(room_id, name)
    return {"image_url": storage.url("renders", name), "skirting": mode}


@router.get("/api/rooms/{room_id}/surface-map")
def surface_map(room_id: str, user: auth.Caller = Depends(auth.require_caller)) -> Response:
    """Which surface of the room is seen where, as the room view draws it with every surface
    laid: a grey PNG (`drawing.surface_map`: the value is the surface's place in the scan's
    list + 1, times `drawing.MAP_STEP`). The browser lights up the surface under the mouse
    with it."""
    room = scanning.own_room(room_id, user)
    room_scan = scanning.ok_scan(room_id)
    photo = storage.load_image("rooms", room.image)
    geo = geometry_cache.room_geometry(room_id)
    _, wall_planes = geometry_cache.wall_frames(room_id, room_scan, geo, photo)
    seen = drawing.surface_map(room_scan, photo, drawing.photo_lines(room.image), wall_planes, geo)
    return Response(cv2.imencode(".png", seen)[1].tobytes(), media_type="image/png")


# What a kind of surface is called in the log's times.
_STEP = {"floor": "floor", "wall": "walls", "countertop": "countertops", "counter_edge": "countertops"}


def draw(room_id: str, body: schemas.ComposeIn, user: auth.Caller,
         steps: logs.Steps | None = None) -> tuple[np.ndarray, str, dict[tuple[str, str], str]]:
    """The room with its layers drawn: the image, what the skirting did (`on` / `off` /
    `none`) and the tiles laid, as (surface, product id) -> product name. Nothing is
    written: the scripts that only look call this. `steps` is told how long each part took."""
    steps = steps or logs.Steps()
    room = scanning.own_room(room_id, user)
    # The room is drawn in its one scale (`pipeline/roomscale.py`): from here on every
    # surface's plane, grid origin and seam geometry is in real mm, like the products.
    # This is the only place the scale enters the room view, so no kind of surface
    # can be left out of it.
    k = scaling.room_scale(room)
    model_scan = scanning.ok_scan(room_id)
    room_scan = roomscale.scaled_scan(model_scan, k)
    by_id = {s.id: s for s in room_scan.surfaces}

    jobs = []  # (layer index, surface)
    laid: dict[tuple[str, str], str] = {}
    seen: set[str] = set()
    thickness = {}  # layer index: the slab's thickness in mm
    overhang = {}  # layer index: how far the slab reaches over its base, in mm
    profiles = {}  # layer index: the product's square/eased edge profile
    for i, layer in enumerate(body.layers):
        # the caller may only lay a product they may see: their own (the admin: any)
        m = auth.owned_marble(user, layer.marble_id)
        allowed = set(m.surfaces.split(","))
        thickness[i] = layer.thickness_mm if layer.thickness_mm is not None else m.thickness_mm
        overhang[i] = layer.overhang_mm if layer.overhang_mm is not None else m.overhang_mm
        profiles[i] = layer.edge_profile if layer.edge_profile is not None else m.edge_profile
        for sid in layer.surface_ids:
            if sid not in by_id:
                raise HTTPException(400, f"unknown surface {sid}")
            ids = [sid]
            if by_id[sid].kind == "countertop":
                # a worktop can have more than one front face (an L-shaped one)
                ids += [i for i in by_id if i.startswith(f"{sid}-edge")]
            for x in ids:
                surf = by_id[x]
                if PRODUCT_SURFACE[surf.kind] not in allowed:
                    raise HTTPException(400, f"{m.name} is not offered for {surf.label.lower()}")
                if x in seen:
                    if x == sid:
                        raise HTTPException(400, f"surface {sid} is in more than one layer")
                    continue  # an edge listed both directly and with its top
                seen.add(x)
                jobs.append((i, surf))
                laid[(PRODUCT_SURFACE[surf.kind], m.id)] = m.name
    jobs.sort(key=lambda job: drawing.render_key(job[1]))  # stable: floor, walls, clad objects, countertops

    out = storage.load_image("rooms", room.image)
    photo = out.copy()
    lines = drawing.photo_lines(room.image)
    shading, shading_key = intrinsic.load_shading(room_id), intrinsic.shading_key(room_id)
    covered = drawing.covered(room_scan.labels, out.shape[:2])
    geo = geometry_cache.room_geometry(room_id)
    steps.done("load")
    tiled = np.zeros(out.shape[:2], bool)  # where a surface is already laid
    # A worktop is drawn with all its front faces, as one slab, with its top's
    # layer (an edge listed on its own follows its top when the top is laid too).
    layer_of = {surf.id: i for i, surf in jobs}
    done: set[str] = set()
    group_light = cladding.group_light(room_scan, covered, shading)
    # One frame for the walls: the room's scale and gravity, and the floor line as the
    # datum, so the joints of two walls run at one height and their tiles are one size.
    frames, wall_planes = geometry_cache.wall_frames(room_id, model_scan, geo, photo)  # fitted in the model's mm
    frames = roomscale.scaled_frames(frames, k)
    geo_real = roomscale.scaled_geometry(geo, k)  # what stands in front of a slab's face, in real mm
    # The plain walls' and the floor's outlines as they are drawn: straightened, the crack
    # of photo between two walls closed and their seam put on their corner, before any of
    # them is drawn (`drawing.drawn_outlines`, which the benchmark scores too).
    # The skirting (`pipeline/skirting.py`) only under its switch, and only where the room has
    # walls in its frame: else the room view is today's, whatever the request says.
    mode = ("on" if body.skirting else "off") if config.skirting_enabled() and frames else None
    floor_plane = geometry_cache.room_down(room_id, geo)[1] if mode and geo is not None else None
    drawn = drawing.drawn_room(room_scan, [surf for _, surf in jobs], photo, lines, wall_planes, geo, mode,
                               frames=frames, floor=floor_plane)
    outlines = drawn.outlines
    steps.done("outlines")
    floor_layer = next((i for i, surf in jobs if surf.kind == "floor"), None)
    bands = dict(drawn.bands) if floor_layer is not None else {}  # the bands not drawn yet
    befores = {}  # wall id: the image before that wall was drawn, while its band waits

    def draw_band(img, sid, b, cover=None, before=None):
        """The skirting: a wall's band of the floor layer's tile, laid straight on the wall's
        frame from its corner and 100 mm above its floor line (its top a joint), lit by the wall
        it stands on (read from the photo, not from the tile drawn there) without a mirror
        image, covering `cover` of each pixel (its alpha when not given); in the wall's band
        zone over `before` (the image before its wall was drawn). Its pixels count as tiled for
        what is drawn after it."""
        nonlocal tiled
        layer = body.layers[floor_layer]
        texture, marble_finish = product_texture(layer.marble_id, "straight", layer.grout_mm,
                                                 layer.grout_color.lower())
        ys, xs = np.nonzero(b > 0)
        if not len(ys):
            return img
        plane, origin = frames[sid]
        lit = render_surface(photo, b, plane, texture, layer.finish or marble_finish, 0.0,
                             (origin[0], origin[1] - skirting.HEIGHT_MM), shading=shading,
                             grout_mm=layer.grout_mm, shading_key=shading_key, covered=covered,
                             light_ref=drawn.feet[sid] >= 0.5, reflect=False)
        tiled |= b >= 0.5
        y, x = slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1)
        a = np.clip(b[y, x], 0.0, 1.0)[..., None]
        if before is None:
            base = img[y, x]
        else:  # in the zone, where the band covers, the wall gives none of the pixel
            base = np.where((drawn.zones[sid][y, x] & (cover[y, x] > 0))[..., None], before[y, x], img[y, x])
        # laid over what is drawn: the render was on the photo, so the photo's share is taken out
        tile = lit[y, x].astype(np.float32) - photo[y, x].astype(np.float32) * (1.0 - a)  # the tile, times a
        if cover is None:
            part = tile + base.astype(np.float32) * (1.0 - a)
        else:  # the tile at `cover` (at most twice `a`: `skirting.over_wall`)
            c = np.clip(cover[y, x], 0.0, 1.0)[..., None]
            part = tile * np.where(a > 1e-4, c / np.maximum(a, 1e-4), 0.0) + base.astype(np.float32) * (1.0 - c)
        out = img.copy()
        out[y, x] = np.clip(np.rint(part), 0, 255).astype(np.uint8)
        return out

    def draw_bands(img):
        """The bands not drawn with their wall (the walls not laid), after every plain wall."""
        for sid, b in bands.items():
            img = draw_band(img, sid, b)
        return img

    def draw_with(i: int):
        layer = body.layers[i]

        def draw(img, surf, alpha, gain, cov):
            light = group_light.get(getattr(surf, "group", None), (None, 1.0))
            plane, origin = frames.get(surf.id, (surf.plane, surf.offset_mm))
            for marble_id, part in drawing.parts(surf, alpha, layer.marble_id):
                texture, marble_finish = product_texture(marble_id, layer.layout, layer.grout_mm,
                                                  layer.grout_color.lower())
                img = render_surface(img, part, plane, texture, layer.finish or marble_finish,
                                     layer.rotation_deg, origin, shading=shading,
                                     grout_mm=layer.grout_mm, shading_key=shading_key, covered=cov,
                                     shading_gain=gain * light[1], object_is_surface=surf.kind != "counter_edge",
                                     light_ref=light[0], reflect=light[0] is None)
            return img
        return draw

    for i, surf in jobs:
        if surf.id in done:
            continue
        if bands and (surf.group or surf.kind in ("countertop", "counter_edge")):
            out, bands = draw_bands(out), {}  # after every plain wall, before a clad object or a worktop
            steps.done("skirting")
        if surf.kind in ("countertop", "counter_edge"):
            top_id = surf.id if surf.kind == "countertop" else countertop.top_id_of(surf.id)
            top = by_id.get(top_id) if top_id else None
            render_top = top is not None and top.id in layer_of
            faces = [s for s in room_scan.surfaces if s.kind == "counter_edge"
                     and countertop.top_id_of(s.id) == top_id and s.id in layer_of]
            i = layer_of[top.id] if render_top else i
            spec = countertop.SlabSpec(thickness.get(i, DEFAULT_THICKNESS_MM),
                                       overhang.get(i, DEFAULT_OVERHANG_MM),
                                       profiles.get(i, DEFAULT_EDGE_PROFILE))
            out = countertop.render_worktop(
                out, photo, top, faces, spec, draw_with(i), render_top=render_top,
                label_map=room_scan.labels, geo=geo_real, lines=lines, tiled=tiled, covered=covered,
                not_this=lambda kind: drawing.not_this_surface(room_scan.labels, kind))
            done.update(s.id for s in faces)
            if render_top:
                done.add(top.id)
        elif surf.group:  # a face of a clad object: stored straightened; the object is the surface
            out = draw_with(i)(out, surf, surf.alpha, 1.0, None)
            tiled |= surf.alpha >= 0.5
            done.add(surf.id)
        else:
            alpha = outlines[surf.id]
            if surf.id in bands and surf.id in drawn.zones:
                befores[surf.id] = out
            out = draw_with(i)(out, surf, alpha, 1.0, covered)
            # the wall's band right after it, then the bands of earlier walls it was laid over
            # where the depth says they are theirs (`drawing.Drawn.after`)
            for sid in sorted((x for x in befores if drawn.after.get(x, x) == surf.id), key=lambda x: x != surf.id):
                out = draw_band(out, sid, bands.pop(sid), drawn.covers[sid], befores.pop(sid))
            tiled |= alpha >= 0.5
            done.add(surf.id)
        steps.done("boxes" if surf.group else _STEP.get(surf.kind, surf.kind))
    if bands:
        out, bands = draw_bands(out), {}
        steps.done("skirting")
    if config.band_enabled():
        codes = {band.KIND_CODE[surf.kind] for _, surf in jobs if surf.kind in band.KIND_CODE and not surf.group}
        out = band.retone(out, photo, room_scan.labels, tiled, codes)
        steps.done("rim")
    return out, mode or "none", laid
