from __future__ import annotations

import base64
import io
import json
import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field
from sqlmodel import select
from starlette.concurrency import run_in_threadpool

from . import accounts, auth, benchmark, catalogue, errors, storage, training
from .models import Marble, Room, SavedTile, User, session
from .products import (DEFAULT_EDGE_PROFILE, DEFAULT_OVERHANG_MM, DEFAULT_THICKNESS_MM, PRODUCT_SURFACE,
                       product_texture)
from .pipeline import (band, config, countertop, coverage, depth, faces, geometry, intrinsic, labels, lasso,
                       layout, level, objects, partition, roomscale, scan, slab_edge, straighten)
# (the editor.render module is not imported as `editor.render`: the /api/editor.render endpoint below is named that)
from .pipeline.render import SRGB_GAMMA, render_surface
from .pipeline.segment import get_segmenter
from .pipeline.texture import build_texture
from .services import cladding
from .services import drawing
from .services import selections
from .services import scaling
from .services import geometry_cache
from .services import scanning
from . import schemas
from .api import rooms
from .api import editor
from .api import editor
from .api import admin_rooms
from .api import files

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("marble")


def _allowed_origins() -> list[str]:
    """The origins the API answers to.

    The app and its API are one origin, so no CORS is needed at all; a frontend
    served from somewhere else lists its origin in MARBLE_ALLOWED_ORIGINS. A
    wildcard is not possible: the browser refuses credentials with one, and the
    session travels in a cookie.
    """
    raw = os.environ.get("MARBLE_ALLOWED_ORIGINS", "")
    return [o.strip() for o in raw.split(",") if o.strip()]


app = FastAPI(title="Marble Visualizer")
# An error nobody planned for is logged and answered in the API's own shape.
errors.install(app)

# The models an upload uses, in the order it uses them (so the GPU fills the same way).
_MODELS = (("geometry", depth.get_estimator), ("labels", labels.get_labeler),
           ("segmenter", get_segmenter), ("lighting", intrinsic.get_decomposer))


def _load_models() -> None:
    t = time.perf_counter()
    for name, get in _MODELS:
        try:
            get()  # each getter loads once, under its own lock, and keeps the model
        except Exception:
            log.exception("preloading the %s model failed", name)
    log.info("models preloaded in %.1fs", time.perf_counter() - t)


@app.on_event("startup")
def _preload_models() -> threading.Thread | None:
    """Load the models when the server starts, in the background: the first upload
    then does not wait 1-2 minutes for them (an upload during the warm-up waits for
    the same model, behind its getter's lock). `MARBLE_PRELOAD=off` turns it off."""
    if not config.preload_enabled():
        return None
    thread = threading.Thread(target=_load_models, name="preload-models", daemon=True)
    thread.start()
    return thread
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

# The accounts (signup, login, the profile) and the catalogues (the sellers'
# products, their libraries, the admin's views).
app.include_router(accounts.router)
app.include_router(catalogue.router)
app.include_router(rooms.router)
app.include_router(editor.router)
app.include_router(admin_rooms.router)
app.include_router(files.router)


# ------------------------------------------------------------------ rooms


# ------------------------------------------------------------------ the benchmark (admin)


# ------------------------------------------------------------------ editor.render


# ------------------------------------------------------------------ compose (room scan)

# Products are offered per surface (Marble.surfaces); a countertop slab also covers its front edge.


@app.post("/api/rooms/{room_id}/compose")
def compose(room_id: str, body: schemas.ComposeIn, request: Request,
            user: User | None = Depends(auth.current_user)):
    """Render several scanned surfaces (each layer: one product and look) into one image."""
    room = scanning.find_room(room_id)
    # The room is drawn in its one scale (`pipeline/roomscale.py`): from here on every
    # surface's plane, grid origin and seam geometry is in real mm, like the products.
    # This is the only place the scale enters the room view, so no kind of surface
    # can be left out of it.
    k = scaling.room_scale(room)
    model_scan = scanning.ok_scan(room_id)
    room_scan = roomscale.scaled_scan(model_scan, k)
    by_id = {s.id: s for s in room_scan.surfaces}
    customer_sid = auth.customer_session_id(request)

    jobs = []  # (layer index, surface)
    seen: set[str] = set()
    thickness = {}  # layer index: the slab's thickness in mm
    overhang = {}  # layer index: how far the slab reaches over its base, in mm
    profiles = {}  # layer index: the product's square/eased edge profile
    for i, layer in enumerate(body.layers):
        # the caller may only lay a product they may see: their own, or the admin's
        m = auth.owned_marble(user, layer.marble_id, customer_sid)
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
    jobs.sort(key=lambda job: drawing.render_key(job[1]))  # stable: floor, walls, clad objects, countertops

    out = storage.load_image("rooms", room.image)
    photo = out.copy()
    lines = drawing.photo_lines(room.image)
    shading, shading_key = intrinsic.load_shading(room_id), intrinsic.shading_key(room_id)
    covered = drawing.covered(room_scan.labels, out.shape[:2])
    geo = geometry_cache.room_geometry(room_id)
    t0 = time.perf_counter()
    spent = [0.0] * len(body.layers)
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
    # The plain walls' outlines, straightened, the crack of photo between two neighbours
    # closed (`level.join_walls`) and their seam put on their corner
    # (`level.corner_seams`), before any of them is drawn.
    wall_alpha = {surf.id: straighten.straighten_alpha(surf.alpha, photo, lines,
                                                       drawing.not_this_surface(room_scan.labels, surf.kind))
                  for _, surf in jobs if surf.kind == "wall" and not surf.group}
    hand_walls = {x.id for x in room_scan.surfaces if x.id in wall_alpha and x.source == "hand"}
    if len(wall_alpha) > 1 and hand_walls:
        # not an object's (with the margin the scan keeps around it), nor another surface's
        blocked = (coverage.object_alpha(photo, room_scan.labels, {labels.OBJECT, labels.COUNTERTOP}) > 0
                   if room_scan.labels is not None else np.zeros(out.shape[:2], bool))
        for x in room_scan.surfaces:
            if x.id not in wall_alpha:
                blocked |= x.alpha >= 0.5
        wall_alpha = level.join_walls(wall_alpha, hand_walls, blocked)
    if len(wall_alpha) > 1 and wall_planes:
        # ... and the seam of two walls that form a corner drawn on the corner of their
        # planes: only there do their joints coincide
        wall_alpha = level.corner_seams(wall_alpha, wall_planes, geo, out.shape[:2])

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
        t = time.perf_counter()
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
            alpha = wall_alpha.get(surf.id)
            if alpha is None:  # the floor
                alpha = straighten.straighten_alpha(surf.alpha, photo, lines,
                                                    drawing.not_this_surface(room_scan.labels, surf.kind))
            out = draw_with(i)(out, surf, alpha, 1.0, covered)
            tiled |= alpha >= 0.5
            done.add(surf.id)
        spent[i] += time.perf_counter() - t
    log.info("compose %s in %.2fs (%s)", room_id, time.perf_counter() - t0,
             ", ".join(f"layer {i + 1}: {s:.2f}s" for i, s in enumerate(spent)))
    if config.band_enabled():
        codes = {band.KIND_CODE[surf.kind] for _, surf in jobs if surf.kind in band.KIND_CODE and not surf.group}
        out = band.retone(out, photo, room_scan.labels, tiled, codes)
    name = f"{storage.new_id()}.jpg"
    storage.save_image("renders", name, out)
    return {"image_url": storage.url("renders", name)}


# ------------------------------------------------------------------ the files
#
# One place decides who may have a file. The sellers' own photos are theirs:
# only the seller and the admin may fetch them. Everything else (a room's
# photo, its scan, a editor.render, a mask) is addressed by a random id and stays
# open, the way the customer's room links already are.


_frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _frontend.is_dir():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
