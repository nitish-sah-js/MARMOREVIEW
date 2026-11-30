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
# The product's fields and its limits live with the endpoints that manage them.
from .catalogue import (DEFAULT_EDGE_PROFILE, DEFAULT_OVERHANG_MM, DEFAULT_THICKNESS_MM,
                        EdgeProfile, Finish, MIN_SOURCE_PX_PER_MM, OVERHANG_MM, Surface,
                        THICKNESS_MM, _texture)
from .models import Marble, Room, SavedTile, User, session
from .pipeline import (band, config, countertop, coverage, depth, faces, geometry, intrinsic, labels, lasso,
                       layout, level, objects, partition, roomscale, scan, slab_edge, straighten)
# (the render module is not imported as `render`: the /api/render endpoint below is named that)
from .pipeline.render import SRGB_GAMMA, render_surface
from .pipeline.segment import get_segmenter
from .pipeline.texture import build_texture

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

Layout = Literal["straight", "staggered", "continuous"]


# ------------------------------------------------------------------ rooms


def _exif_focal(data: bytes, width: int, height: int) -> float | None:
    try:
        exif = Image.open(io.BytesIO(data)).getexif().get_ifd(0x8769)
        f35 = exif.get(41989)  # FocalLengthIn35mmFilm
        if f35 and 10 <= float(f35) <= 200:
            return geometry.focal_from_35mm(float(f35), width, height)
    except Exception:
        pass
    return None


@app.post("/api/rooms")
async def create_room(image: UploadFile = File(...),
                      exif_head: UploadFile | None = File(None)):
    """A room photo, its scan and its lighting.

    `exif_head` is the first 64 KB of the original photo: the browser shrinks
    the photo before uploading it (which drops the EXIF block), and those bytes
    still carry the photo's focal length.
    """
    data = await image.read()
    try:
        img = storage.decode_image(data, storage.MAX_ROOM_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    h, w = img.shape[:2]
    rid = storage.new_id()
    fname = f"{rid}.jpg"
    storage.save_image("rooms", fname, img, quality=95)
    exif_focal = _exif_focal(data, w, h)
    head_received = False
    if exif_focal is None and exif_head is not None:
        # The EXIF block sits at the start of a JPEG (byte 20 in a normal file),
        # so the head the browser sent still has it.
        head_received = True
        exif_focal = _exif_focal(await exif_head.read(), w, h)
    focal, source = (exif_focal, "exif") if exif_focal else (geometry.default_focal(w, h), "default")
    geo = await run_in_threadpool(_estimate_geometry, rid, img, exif_focal)
    if geo is not None and not exif_focal:
        focal, source = geo.focal_px, "moge"
    room_scan = await run_in_threadpool(_scan_room, rid, img, geo)
    await run_in_threadpool(_decompose_room, rid, img)
    log.info("room %s: focal %.0f px (%s), exif %s, moge %s, head %s", rid, focal, source,
             f"{exif_focal:.0f}" if exif_focal else "none",
             f"{geo.focal_px:.0f}" if geo is not None else "none",
             "yes" if head_received else "no")
    room = Room(id=rid, image=fname, width=w, height=h, focal_px=focal, focal_source=source,
                focal_exif_px=exif_focal, exif_head_received=head_received)
    with session() as s:
        s.add(room)
        s.commit()
    return {"id": rid, "image_url": storage.url("rooms", fname), "width": w, "height": h,
            "scan": scan.scan_block(room_scan)}


def _estimate_geometry(room_id: str, img: np.ndarray, focal: float | None) -> depth.RoomGeometry | None:
    """Metric 3D points of the room (cached per room), or None without MoGe."""
    est = depth.get_estimator()
    if est is None:
        return None
    t = time.perf_counter()
    try:
        geo = est.estimate(img, focal)
    except Exception:
        log.exception("geometry estimation failed for %s", room_id)
        return None
    geo.save(storage.path("geometry", f"{room_id}.npz"))
    log.info("geometry %s via %s in %.2fs (f=%.0f)", room_id, est.name, time.perf_counter() - t, geo.focal_px)
    return geo


def _scan_room(room_id: str, img: np.ndarray, geo: depth.RoomGeometry | None) -> scan.RoomScan:
    """Label the photo and find its surfaces (cached per room); "unavailable" without
    the label model or MoGe geometry, or if anything fails (the manual tools still work)."""
    if geo is None:
        return scan.RoomScan("unavailable")
    labeler = labels.get_labeler()
    if labeler is None:
        return scan.RoomScan("unavailable")
    t = time.perf_counter()
    try:
        # The model's classes too, when it gives them: they tell a worktop the
        # labeller called "shelf" from a basin's rim at the same height.
        label_full = getattr(labeler, "label_full", None)
        if label_full is not None:
            label_map, hints = label_full(img)
        else:
            label_map, hints = labeler.label(img), None
        log.info("labels %s via %s in %.2fs", room_id, labeler.name, time.perf_counter() - t)
        # MoGe points are only consistent with MoGe's own focal length.
        # SAM embeds this in-memory photo; later clicks on the room (read back from the
        # saved JPEG) reuse that embedding, as clicks always did for their first image.
        result = scan.scan_room(img, label_map, geo, geo.focal_px, objects.get_refiner(room_id),
                                hints=hints)
        scan.save_scan(room_id, result)
        training.save_auto(room_id)
    except Exception:
        log.exception("room scan failed for %s", room_id)
        return scan.RoomScan("unavailable")
    log.info("scan %s in %.2fs (label + planes + alphas + quads)", room_id, time.perf_counter() - t)
    return result


def _decompose_room(room_id: str, img: np.ndarray) -> None:
    """Cache the room's lighting (intrinsic shading) for every later render; without the
    model, or if it fails, renders light the tile from the photo's blurred luminance."""
    dec = intrinsic.get_decomposer()
    if dec is None:
        return
    t = time.perf_counter()
    try:
        intrinsic.save_shading(room_id, dec.shading(img))
    except Exception:
        log.exception("intrinsic decomposition failed for %s", room_id)
        return
    log.info("shading %s via %s in %.2fs", room_id, dec.name, time.perf_counter() - t)


def _load_geometry(room_id: str) -> depth.RoomGeometry | None:
    p = storage.path("geometry", f"{room_id}.npz")
    return depth.RoomGeometry.load(p) if p.exists() else None


@lru_cache(maxsize=4)
def _cached_geometry(room_id: str, mtime_ns: int) -> depth.RoomGeometry | None:
    return _load_geometry(room_id)


def _room_geometry(room_id: str) -> depth.RoomGeometry | None:
    """The room's points for the compose (which objects stand in front of a slab),
    cached while the file is unchanged."""
    p = storage.path("geometry", f"{room_id}.npz")
    try:
        return _cached_geometry(room_id, p.stat().st_mtime_ns)
    except OSError:
        return None


def _room_scale(room: Room) -> float:
    """The room's scale: real mm per mm of the depth model (`pipeline/roomscale.py`)."""
    return float(room.scale or 1.0)


def _measure(room: Room, kind: str, mask: np.ndarray, quad) -> float | None:
    """What the depth model takes a quad's width for on the surface under `mask` (its
    own mm), None when the room cannot measure it (`roomscale.measure`)."""
    geo = _room_geometry(room.id)
    if geo is None:
        return None
    down, floor = _room_down(room.id, geo) if kind in ("wall", "floor") else (None, None)
    return roomscale.measure(kind, mask, quad, geo, down, floor)


def _in_room_scale(room: Room, kind: str, mask: np.ndarray, quad, width_mm: float,
                   width_set: bool) -> tuple[float, float]:
    """A saved selection in the room's one scale: (its width in the model's mm, the
    room's scale after the save).

    The room measures the yellow area itself. A width the customer typed (or measured:
    `width_set`) is then a statement about the whole room - its scale becomes what was
    typed over what the model measured - and a width nobody typed (the field's own
    estimate, rounded to 10 cm) is not used at all. Only where the room cannot measure
    (no depth points, or not one plane under the selection) is the width the surface's
    own, stored so that it is drawn as typed."""
    k = _room_scale(room)
    model = _measure(room, kind, mask, quad)
    if model is None:
        return width_mm / k, k
    if not width_set:
        return model, k
    new = width_mm / model
    if not roomscale.MIN_SCALE <= new <= roomscale.MAX_SCALE:
        raise HTTPException(400, f"{width_mm / 1000:g} m would make the room {new:.2g} times the size the photo "
                                 "shows. Check the number: it is the width of the yellow area, in metres.")
    return model, (k if abs(new / k - 1.0) <= roomscale.SAME else new)


def _set_room_scale(room_id: str, k: float, room_scan: scan.RoomScan) -> None:
    """Make `k` the room's scale (call under the room's lock, before the scan is saved).

    The surfaces made by hand before the room had one scale carry a width of their own
    (a floor drawn with it, a wall never): where the room can measure them, they join
    its scale now - the customer has just said how large the room is."""
    with session() as s:
        r = s.get(Room, room_id)
        r.scale = float(k)
        s.add(r)
        s.commit()
    geo = _room_geometry(room_id)
    if geo is None:
        return
    down, floor = _room_down(room_id, geo)
    for x in room_scan.surfaces:
        if x.source != "hand" or x.group or x.kind not in _SURFACE_NAMES or x.plane.source != "quad":
            continue
        model = roomscale.measure(x.kind, x.alpha >= scan.ALPHA_ON, x.plane.quad, geo, down, floor)
        if model is not None and abs(x.plane.width_mm / model - 1.0) > roomscale.OFF:
            ratio = model / x.plane.width_mm
            x.plane = roomscale.resized(x.plane, model)
            x.offset_mm = (x.offset_mm[0] * ratio, x.offset_mm[1] * ratio)
    log.info("room %s: scale %.3f (the customer's measurement)", room_id, k)


def _get_room(room_id: str) -> Room:
    with session() as s:
        room = s.get(Room, room_id)
    if not room:
        raise HTTPException(404, "room not found")
    return room


@app.get("/api/rooms/{room_id}")
def get_room(room_id: str):
    """A room as the upload returned it, with its current scan (splits and part tiles
    included): the customer page reopens a room from its link."""
    room = _get_room(room_id)
    return {"id": room.id, "image_url": storage.url("rooms", room.image), "width": room.width,
            "height": room.height, "scan": scan.scan_block(scan.load_scan(room_id))}


@app.get("/api/rooms/{room_id}/scan")
def get_scan(room_id: str):
    _get_room(room_id)
    return scan.scan_block(scan.load_scan(room_id))


# ------------------------------------------------------------------ the benchmark (admin)

def _benchmark_block(room_id: str) -> dict:
    meta = benchmark.status(room_id)
    return {"in_benchmark": meta is not None, "frozen_at": meta and meta["frozen_at"],
            "hand_surfaces": meta and meta["hand_surfaces"], "rooms": benchmark.count(),
            # fixed again after it was saved: the saved copy is the older correction
            "changed_since": benchmark.changed_since(room_id, meta)}


def _scan_summary(room_id: str) -> dict:
    """What the room's scan holds, from its scan.json alone (the alphas are not read)."""
    p = scan._dir(room_id) / "scan.json"
    try:
        meta = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"scan_status": "none", "surfaces": 0, "hand_surfaces": 0}
    surfaces = meta.get("surfaces", [])
    return {"scan_status": meta.get("status", "none"), "surfaces": len(surfaces),
            "hand_surfaces": sum(s.get("made_by") == "hand" for s in surfaces)}


@app.get("/api/admin/rooms")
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
            **_scan_summary(room.id),
            "fixes": sum(1 for f in fixes.glob("*/meta.json")) if fixes.exists() else 0,
            "in_benchmark": meta is not None,
            "changed_since": benchmark.changed_since(room.id, meta),
        })
    return {"rooms": out, "total": total, "benchmark_rooms": benchmark.count()}


@app.delete("/api/admin/rooms/{room_id}")
def delete_room(room_id: str, admin: User = Depends(auth.require_admin)):
    """Remove a room and what was made from it: its photo, its depth points, its scan,
    the selections drawn on it and its fine-tuning log. For the admin only (the rooms
    are customers' photos).

    The benchmark keeps its own frozen copy of a room it holds (`app/benchmark.py`):
    removing the room here does not take it out of the benchmark. The renders are not
    kept per room and stay until the storage is cleaned."""
    room = _get_room(room_id)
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
    _cached_geometry.cache_clear()
    log.info("room %s deleted by the admin", room_id)
    return {"ok": True, "in_benchmark": benchmark.status(room_id) is not None}


@app.get("/api/admin/benchmark/{room_id}")
def benchmark_status(room_id: str, admin: User = Depends(auth.require_admin)):
    """Whether the room is in the real-room benchmark (`app/benchmark.py`)."""
    _get_room(room_id)
    return _benchmark_block(room_id)


@app.post("/api/admin/benchmark/{room_id}")
def benchmark_add(room_id: str, admin: User = Depends(auth.require_admin)):
    """"This room is correct": freeze the room's surfaces, as they are now, as ground truth
    (again, if it is already in: the newer correction replaces the older)."""
    room = _get_room(room_id)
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


@app.delete("/api/admin/benchmark/{room_id}")
def benchmark_remove(room_id: str, admin: User = Depends(auth.require_admin)):
    """Take the room out of the benchmark (saved by mistake)."""
    try:
        benchmark.remove(room_id)
    except ValueError:
        raise HTTPException(404, "room not found")
    return _benchmark_block(room_id)


class SegmentIn(BaseModel):
    points: list[tuple[float, float]] = Field(min_length=1, max_length=40)
    labels: list[int] = Field(min_length=1, max_length=40)  # 1 = include, 0 = exclude
    surface: Surface = "floor"


@app.post("/api/rooms/{room_id}/segment")
def segment_room(room_id: str, body: SegmentIn):
    if len(body.points) != len(body.labels):
        raise HTTPException(400, "points and labels must have the same length")
    if 1 not in body.labels:
        raise HTTPException(400, "at least one include point is required")
    room = _get_room(room_id)
    img = storage.load_image("rooms", room.image)
    seg = get_segmenter()
    t = time.perf_counter()
    mask = seg.segment(room_id, img, body.points, body.labels)
    log.info("segment %s via %s in %.2fs", room_id, seg.name, time.perf_counter() - t)
    if not mask.any():
        raise HTTPException(422, "could not find a surface at that point, try another spot")
    return _selection(room, img, mask, body.surface, seg.name,
                      {"origin": "clicks", "surface": body.surface})


def _save_mask(room_id: str, mask: np.ndarray, record: dict) -> str:
    """Store a selection mask and its record (`masks/{id}.json`: where it came from;
    loop edits name their `parent`, so a saved surface can tell what the user changed)."""
    mask_id = storage.new_id()
    storage.save_image("masks", f"{mask_id}.png", mask.astype(np.uint8) * 255)
    storage.path("masks", f"{mask_id}.json").write_text(
        json.dumps({**record, "room_id": room_id}), encoding="utf-8")
    return mask_id


def _selection(room: Room, img: np.ndarray, mask: np.ndarray, surface: str, segmenter: str,
               record: dict) -> dict:
    """Store the mask and estimate its plane: the selection as the editor gets it."""
    mask_id = _save_mask(room.id, mask, record)
    geo = _load_geometry(room.id)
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
    log.info("plane %s via %s (f=%.0f)", room.id, plane.source, plane.focal_px or room.focal_px)
    return _selection_block(mask_id, mask, segmenter, plane, room.focal_px, _room_scale(room))


def _selection_block(mask_id: str, mask: np.ndarray, segmenter: str, plane: geometry.Plane,
                     focal_px: float, scale: float = 1.0) -> dict:
    """A selection as the editor gets it. `plane` is in the model's mm; the sizes the
    customer reads are in the room's scale (`scale`)."""
    plane = roomscale.scaled_plane(plane, scale)
    source = plane.source if plane.source in ("points", "vanishing", "fallback") else "manual"
    return {
        "mask_id": mask_id,
        "overlay": _overlay_png(mask),
        "segmenter": segmenter,
        "quad": plane.quad.round(2).tolist(),
        "quad_width_mm": round(plane.width_mm, 1),
        "quad_height_mm": round(plane.height_mm, 1),
        "geometry_source": source,
        "focal_px": round(plane.focal_px or focal_px, 1),
    }


class LoopIn(BaseModel):
    polygon: list[tuple[float, float]] = Field(min_length=3, max_length=2000)
    mode: Literal["redraw", "add", "cut"]
    # The selection the loop edits (add / cut need one; redraw replaces it).
    base_mask_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{16}$")
    surface: Surface = "floor"
    # False: apply the shape exactly as drawn (manual correction, no model).
    snap: bool = True


@app.post("/api/rooms/{room_id}/segment/loop")
def segment_loop(room_id: str, body: LoopIn):
    """Edit a selection with a rough loop: redraw it, add to it or cut from it; the model
    draws the exact outline inside the loop (pipeline/lasso.py)."""
    room = _get_room(room_id)
    if body.mode != "redraw" and not body.base_mask_id:
        raise HTTPException(400, f"{body.mode} needs the selection to change (base_mask_id)")
    base = _load_mask(room, body.base_mask_id) if body.base_mask_id else None
    img = storage.load_image("rooms", room.image)
    seg = get_segmenter()
    try:
        mask = lasso.apply_loop(img, body.polygon, body.mode, base, scan.load_labels(room_id), seg, room_id,
                                geo=_load_geometry(room_id), snap=body.snap)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not mask.any():
        raise HTTPException(422, "could not find the surface inside the loop" if body.mode == "redraw"
                            else "that would remove the whole selection")
    record = {"origin": "loop", "parent": body.base_mask_id, "mode": body.mode, "surface": body.surface,
              "snap": body.snap, "polygon": [[round(x, 1), round(y, 1)] for x, y in body.polygon]}
    return _selection(room, img, mask, body.surface, seg.name, record)


class EdgeIn(BaseModel):
    line: tuple[float, float, float, float]  # x1, y1, x2, y2 (image px)
    base_mask_id: str = Field(pattern=r"^[0-9a-f]{16}$")  # the selection to straighten
    surface: Surface = "floor"


@app.post("/api/rooms/{room_id}/segment/edge")
def segment_edge(room_id: str, body: EdgeIn):
    """The "Edge" tool: the selection's edge along a drawn straight line made exactly
    straight (trimmed past it, gaps up to it filled; `lasso.apply_edge`). Stored like a
    loop edit (record mode "edge"), so a saved surface keeps what it filled."""
    room = _get_room(room_id)
    base = _load_mask(room, body.base_mask_id)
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
    return _selection(room, storage.load_image("rooms", room.image), mask, body.surface,
                      get_segmenter().name, record)


@app.post("/api/rooms/{room_id}/scan/surfaces/{surface_id}/selection")
def surface_selection(room_id: str, surface_id: str):
    """A scanned surface as an editable selection (its outline as a mask, its own plane),
    the starting point of "Fix a surface"."""
    room = _get_room(room_id)
    room_scan = scan.load_scan(room_id)
    surf = next((s for s in room_scan.surfaces if s.id == surface_id), None) if room_scan else None
    if surf is None:
        raise HTTPException(404, f"there is no surface {surface_id}")
    if surf.kind not in _SURFACE_NAMES:
        raise HTTPException(400, f"{surf.label} cannot be edited on its own")
    mask = surf.alpha >= scan.ALPHA_ON
    if surf.group:  # a face of a clad object: the object is fixed as a whole
        for x in room_scan.surfaces:
            if x.group == surf.group:
                mask |= x.alpha >= scan.ALPHA_ON
    if not mask.any():
        raise HTTPException(422, f"{surf.label} has no visible area")
    mask_id = _save_mask(room_id, mask, {"origin": "scan", "surface_id": surface_id, "surface": surf.kind})
    plane = surf.plane
    if surf.source == "hand" and not surf.group and plane.source == "quad":
        # A surface made by hand: the size the room gives its yellow area is the one it
        # is saved with again (and, for a wall, the one it is drawn with) - not a width
        # of its own from before the room had one scale.
        model = _measure(room, surf.kind, mask, plane.quad)
        if model is not None:
            plane = roomscale.resized(plane, model)
    return _selection_block(mask_id, mask, get_segmenter().name, plane, room.focal_px, _room_scale(room))


def _overlay_png(mask: np.ndarray) -> str:
    rgba = np.zeros((*mask.shape, 4), np.uint8)
    rgba[mask] = (255, 140, 30, 110)  # BGRA: blue-ish tint
    ok, buf = cv2.imencode(".png", rgba)
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode()


# ------------------------------------------------------------------ render


class RenderIn(BaseModel):
    room_id: str
    mask_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    marble_id: str
    quad: list[tuple[float, float]] = Field(min_length=4, max_length=4)
    quad_width_mm: float = Field(gt=10, le=100_000)
    # Omit to derive it from the quad's perspective (needed after the user drags corners).
    quad_height_mm: float | None = Field(default=None, gt=10, le=100_000)
    layout: Layout = "straight"
    grout_mm: float = Field(default=2.0, ge=0, le=20)
    grout_color: str = Field(default="#d8d4cc", pattern=r"^#[0-9a-fA-F]{6}$")
    rotation_deg: float = Field(default=0.0, ge=-180, le=180)
    finish: Finish | None = None  # defaults to the marble's finish
    # the surface that was drawn: a countertop gets its slab's face below the
    # front edge, as the automatic scan gives it
    surface: Surface = "floor"
    # The customer typed or measured the width (see `ScanSurfaceIn.width_set`): the
    # preview is then the room as a save would leave it.
    width_set: bool = False


def _load_mask(room: Room, mask_id: str) -> np.ndarray:
    """A stored selection mask (bool) of this room; 404 / 400 if unusable."""
    try:
        mask = storage.load_image("masks", f"{mask_id}.png", cv2.IMREAD_GRAYSCALE) > 127
    except FileNotFoundError:
        raise HTTPException(404, "mask not found, select the surface again")
    record = _mask_record(mask_id)
    if mask.shape != (room.height, room.width) or record.get("room_id", room.id) != room.id:
        raise HTTPException(400, "mask does not belong to this room")
    return mask


def _mask_record(mask_id: str) -> dict:
    """A mask's record (see `_save_mask`); {} for masks stored without one."""
    p = storage.path("masks", f"{mask_id}.json")
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}


MAX_EDITS = 200  # a selection's history is read back at most this far


@dataclass
class _Edits:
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


def _edits(room: Room, mask_id: str, final: np.ndarray) -> _Edits:
    chain = []  # (mask_id, record), newest first
    seen = set()
    while mask_id and mask_id not in seen and len(chain) < MAX_EDITS:
        seen.add(mask_id)
        record = _mask_record(mask_id)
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
    return _Edits(root.get("origin", "unknown"), start, loops, added & final, cut & ~final, kept)


def _mask_and_plane(room: Room, mask_id: str, quad, width_mm: float,
                    height_mm: float | None) -> tuple[np.ndarray, geometry.Plane]:
    """The stored selection mask (bool) and the plane of a user-edited quad; 404 / 400 if unusable.

    Without `height_mm` the height is derived from the quad's perspective."""
    mask = _load_mask(room, mask_id)
    if not geometry.quad_is_valid(quad):
        raise HTTPException(400, "the yellow area is twisted, move its corners so they don't cross")
    if height_mm:
        plane = geometry.Plane(np.array(quad, np.float64), width_mm, height_mm)
    else:
        plane = geometry.plane_from_quad(quad, width_mm, room.focal_px, room.width, room.height)
    return mask, plane


@lru_cache(maxsize=8)
def _photo_lines(image_name: str) -> np.ndarray:
    """The room photo's straight edges, which surface edges snap to (cached per photo)."""
    return straighten.photo_lines(storage.load_image("rooms", image_name))


def _not_this_surface(label_map: np.ndarray | None, kind: str) -> np.ndarray | None:
    """Pixels a straightened edge without the photo's evidence may not tile more than the
    surface already does: the scan's objects (and countertops, for floors and walls), with
    their safety margin, as the surfaces were cut."""
    if label_map is None:
        return None
    codes = [labels.OBJECT] if kind in ("countertop", "counter_edge") else [labels.OBJECT, labels.COUNTERTOP]
    k = 2 * coverage.SAFETY_PX + 1
    return cv2.dilate(np.isin(label_map, codes).astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool)


def _corners(room_scan, shape, shift_mm: float = 0.0) -> dict[str, list[dict]]:
    """Where two arms of the same worktop meet, per worktop (`countertop.corners_of`)."""
    arms: dict[str, list] = {}
    for s in room_scan.surfaces:
        top_id = countertop.top_id_of(s.id) if s.kind == "counter_edge" else None
        if top_id and countertop.has_geometry(s):
            arms.setdefault(top_id, []).append(s)
    out: dict[str, list[dict]] = {}
    for top_id, group in arms.items():
        top = next((s for s in room_scan.surfaces if s.id == top_id), None)
        found = countertop.corners_of(top.alpha >= 0.5 if top is not None else None, group, shape, shift_mm)
        if found:
            out[top_id] = found
    return out


def _covered(label_map: np.ndarray | None, shape) -> np.ndarray | None:
    """Pixels the scan calls objects: where a surface still covers them, the user tiled over
    the object ("add"), and its lighting must come from the surface around it."""
    if label_map is None or label_map.shape != tuple(shape):
        return None
    return label_map == labels.OBJECT


def _band_alpha(surf: scan.ScanSurface, thickness_mm: float, photo: np.ndarray,
                label_map: np.ndarray | None, geo: depth.RoomGeometry | None = None,
                overhang_mm: float = DEFAULT_OVERHANG_MM,
                profile: str = DEFAULT_EDGE_PROFILE) -> np.ndarray | None:
    """A countertop's front face for a slab of this thickness (`countertop.build_slab`).

    The thickness is the product's, not the room's, so the band is computed when
    the room is composed: the scan keeps the geometry of the seam (the top's
    plane, the face's plane, the gravity and the arm's columns) and the band
    follows from it. With the room's points (`geo`) only what stands in front of
    the face cuts it.

    None for the scans made before the geometry was kept: they keep the band
    they were made with.
    """
    slab = countertop.build_slab(surf, countertop.SlabSpec(thickness_mm, overhang_mm, profile),
                                 photo, geo, label_map)
    return None if slab is None else slab["band"]


@dataclass
class _HandFace:
    """A front face of a countertop drawn by hand: what the slab is built from
    (the same geometry a scanned face keeps), and the plane its texture lies on."""

    id: str
    edge: dict
    plane: geometry.Plane
    offset_mm: tuple[float, float]
    kind: str = "counter_edge"
    alpha: np.ndarray | None = None


def _hand_faces(room: Room, img: np.ndarray, mask: np.ndarray, top_plane: geometry.Plane,
                thickness_mm: float, f: float) -> list[_HandFace]:
    """The slab's faces below a countertop the customer drew by hand.

    The selection's front edge (its lowest row per column) is split into
    straight runs - one per arm of an L - and each run gives a vertical face
    plane: the boundary is back-projected onto the top's plane (which is well
    conditioned) and a vertical plane is fitted through it. The depth is no
    help here: a face seen edge-on scatters over centimetres.

    Each face carries the geometry a scanned face keeps (`ScanSurface.edge`), so
    the slab - its thickness, overhang and profile - is built the same way.
    """
    geo = _load_geometry(room.id)
    if geo is None:
        return []
    pts = geometry.sample_points(geo.points, geo.valid, geo.stride, mask, erode=False)
    if len(pts) < 30:
        return []
    fit = geometry.fit_plane(pts)
    if fit is None:
        return []
    top_normal, top_distance, _ = fit
    down = top_normal  # a worktop's plane is horizontal: its normal is the gravity
    cols, rows = slab_edge.front_boundary(mask)
    if not len(cols):
        return []
    rng = np.random.default_rng(0)
    runs = slab_edge.straight_runs(np.column_stack([cols, rows]).astype(np.float64), rng)
    h, w = img.shape[:2]
    cx, cy = w / 2, h / 2
    out = []
    for run in runs:
        run_cols = np.unique(run[:, 0].astype(int))
        if len(run_cols) < 30:
            continue
        face = slab_edge.face_from_boundary(run[:, 1].astype(np.float64), run_cols.astype(np.float64),
                                            top_normal, top_distance, f, cx, cy, down)
        if face is None:
            continue
        normal, distance = face
        band = slab_edge.band_alpha(top_normal, top_distance, normal, distance, run_cols,
                                    (h, w), f, cx, cy, down, thickness_mm)
        if not band.any():
            continue
        plane = geometry.plane_from_fit(img, band >= 0.5, "wall", f, normal, distance,
                                        down=down, min_edge_px=geometry.MIN_EDGE_QUAD_PX)
        if plane is None:
            continue
        edge = {"top_normal": [float(v) for v in top_normal], "top_distance": float(top_distance),
                "face_normal": [float(v) for v in normal], "face_distance": float(distance),
                "down": [float(v) for v in down], "focal_px": float(f),
                "col_ranges": slab_edge.column_ranges(run_cols)}
        # the face's grid starts on its own seam (the top's grid origin, a corner of
        # its quad, is not on this face: carried over, it landed kilometres away)
        A = np.array([top_normal, normal], np.float64)
        seam_point = np.linalg.lstsq(A, np.array([top_distance, distance]), rcond=None)[0]
        q = np.linalg.inv(plane.homography()) @ (geometry.intrinsics(f, w, h) @ seam_point)
        offset = (float(q[0] / q[2]), float(q[1] / q[2]))
        out.append(_HandFace(f"hand-edge{len(out) + 1}", edge, plane, offset))
    return out


@app.post("/api/render")
def render(body: RenderIn, request: Request,
           user: User | None = Depends(auth.current_user)):
    room = _get_room(body.room_id)
    # the caller may only lay a product they may see: their own, or the admin's
    auth.owned_marble(user, body.marble_id, auth.customer_session_id(request))
    img = storage.load_image("rooms", room.image)
    mask, plane = _mask_and_plane(room, body.mask_id, body.quad, body.quad_width_mm, body.quad_height_mm)
    # The surface as the room would be drawn after a save (`_in_room_scale`): in the
    # scale the typed width gives the room, or - nothing typed - at the room's own
    # size for the yellow area, not the rounded number the field holds.
    k = _room_scale(room)
    model = _measure(room, body.surface, mask, body.quad)
    if model is not None:
        if body.width_set:
            k = body.quad_width_mm / model
        plane = roomscale.resized(plane, model * k)
    texture, marble_finish = _texture(body.marble_id, body.layout, body.grout_mm, body.grout_color.lower())

    t = time.perf_counter()
    # The selection's edge softened like render_surface does, then its straight runs straightened.
    room_labels = scan.load_labels(body.room_id)
    alpha = straighten.straighten_alpha(cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 0.8), img,
                                        _photo_lines(room.image), _not_this_surface(room_labels, "floor"))
    shading, shading_key = intrinsic.load_shading(body.room_id), intrinsic.shading_key(body.room_id)
    covered = _covered(room_labels, mask.shape)
    finish = body.finish or marble_finish

    def draw(img_, surf, alpha_, gain, cov):
        return render_surface(img_, alpha_, surf.plane, texture, finish, body.rotation_deg,
                              surf.offset_mm, shading=shading, grout_mm=body.grout_mm,
                              shading_key=shading_key, covered=cov, shading_gain=gain,
                              object_is_surface=surf.kind != "counter_edge")

    top = _HandFace("hand", {}, plane, (0.0, 0.0), kind="countertop", alpha=alpha)
    # A countertop drawn by hand gets its slab too, as the automatic scan gives it:
    # the front edge, the face below it and the light on it - the same slab model.
    if body.surface == "countertop" and config.slab_edge_enabled():
        with session() as s:
            marble = s.get(Marble, body.marble_id)
        spec = countertop.SlabSpec(marble.thickness_mm if marble is not None else DEFAULT_THICKNESS_MM,
                                   marble.overhang_mm if marble is not None else DEFAULT_OVERHANG_MM,
                                   marble.edge_profile if marble is not None else DEFAULT_EDGE_PROFILE)
        geo = _room_geometry(room.id)
        focal = geo.focal_px if geo is not None else room.focal_px
        # the faces are fitted in the model's mm, the slab is the product's: real mm
        faces = [roomscale.scaled_surface(f, k)
                 for f in _hand_faces(room, img, mask, plane, spec.thickness_mm / k, focal)]
        out = countertop.render_worktop(img, img, top, faces, spec, draw, label_map=room_labels,
                                        geo=roomscale.scaled_geometry(geo, k), covered=covered,
                                        straighten_top=False)
    else:
        out = draw(img, top, alpha, 1.0, covered)
    log.info("render %s in %.2fs", body.room_id, time.perf_counter() - t)
    name = f"{storage.new_id()}.jpg"
    storage.save_image("renders", name, out)
    return {"image_url": storage.url("renders", name), "quad_height_mm": round(plane.height_mm, 1)}


# ------------------------------------------------------------------ compose (room scan)

# Products are offered per surface (Marble.surfaces); a countertop slab also covers its front edge.
_PRODUCT_SURFACE = {"floor": "floor", "wall": "wall", "countertop": "countertop", "counter_edge": "countertop"}
_RENDER_ORDER = {"floor": 0, "wall": 1, "countertop": 2, "counter_edge": 2}


class ComposeLayer(BaseModel):
    surface_ids: list[str] = Field(min_length=1, max_length=20)
    marble_id: str
    layout: Layout = "straight"
    grout_mm: float = Field(default=2.0, ge=0, le=20)
    grout_color: str = Field(default="#d8d4cc", pattern=r"^#[0-9a-fA-F]{6}$")
    rotation_deg: float = Field(default=0.0, ge=-180, le=180)
    finish: Finish | None = None  # defaults to the marble's finish
    # Optional room-preview overrides for a countertop slab. The product's own
    # values remain the default and are used when these are absent.
    thickness_mm: float | None = Field(default=None, ge=12, le=100)
    overhang_mm: float | None = Field(default=None, ge=0, le=40)
    edge_profile: EdgeProfile | None = None


class ComposeIn(BaseModel):
    layers: list[ComposeLayer] = Field(min_length=1, max_length=3)


def _ok_scan(room_id: str) -> scan.RoomScan:
    room_scan = scan.load_scan(room_id)
    if room_scan is None or room_scan.status != "ok":
        raise HTTPException(409, "this room has no automatic scan")
    return room_scan


@app.post("/api/rooms/{room_id}/compose")
def compose(room_id: str, body: ComposeIn, request: Request,
            user: User | None = Depends(auth.current_user)):
    """Render several scanned surfaces (each layer: one product and look) into one image."""
    room = _get_room(room_id)
    # The room is drawn in its one scale (`pipeline/roomscale.py`): from here on every
    # surface's plane, grid origin and seam geometry is in real mm, like the products.
    # This is the only place the scale enters the room view, so no kind of surface
    # can be left out of it.
    k = _room_scale(room)
    model_scan = _ok_scan(room_id)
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
                if _PRODUCT_SURFACE[surf.kind] not in allowed:
                    raise HTTPException(400, f"{m.name} is not offered for {surf.label.lower()}")
                if x in seen:
                    if x == sid:
                        raise HTTPException(400, f"surface {sid} is in more than one layer")
                    continue  # an edge listed both directly and with its top
                seen.add(x)
                jobs.append((i, surf))
    jobs.sort(key=lambda job: _render_key(job[1]))  # stable: floor, walls, clad objects, countertops

    out = storage.load_image("rooms", room.image)
    photo = out.copy()
    lines = _photo_lines(room.image)
    shading, shading_key = intrinsic.load_shading(room_id), intrinsic.shading_key(room_id)
    covered = _covered(room_scan.labels, out.shape[:2])
    geo = _room_geometry(room_id)
    t0 = time.perf_counter()
    spent = [0.0] * len(body.layers)
    tiled = np.zeros(out.shape[:2], bool)  # where a surface is already laid
    # A worktop is drawn with all its front faces, as one slab, with its top's
    # layer (an edge listed on its own follows its top when the top is laid too).
    layer_of = {surf.id: i for i, surf in jobs}
    done: set[str] = set()
    group_light = _group_light(room_scan, covered, shading)
    # One frame for the walls: the room's scale and gravity, and the floor line as the
    # datum, so the joints of two walls run at one height and their tiles are one size.
    frames, wall_planes = _wall_frames(room_id, model_scan, geo, photo)  # fitted in the model's mm
    frames = roomscale.scaled_frames(frames, k)
    geo_real = roomscale.scaled_geometry(geo, k)  # what stands in front of a slab's face, in real mm
    # The plain walls' outlines, straightened, the crack of photo between two neighbours
    # closed (`level.join_walls`) and their seam put on their corner
    # (`level.corner_seams`), before any of them is drawn.
    wall_alpha = {surf.id: straighten.straighten_alpha(surf.alpha, photo, lines,
                                                       _not_this_surface(room_scan.labels, surf.kind))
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
            for marble_id, part in _parts(surf, alpha, layer.marble_id):
                texture, marble_finish = _texture(marble_id, layer.layout, layer.grout_mm,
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
                not_this=lambda kind: _not_this_surface(room_scan.labels, kind))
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
                                                    _not_this_surface(room_scan.labels, surf.kind))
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


def _parts(surf: scan.ScanSurface, alpha: np.ndarray, layer_marble: str) -> list[tuple[str, np.ndarray]]:
    """(marble id, alpha) to render for a surface: the whole surface with the layer's tile,
    or with split lines each part with its own tile (none: left out; not set, or a tile
    since deleted: the layer's)."""
    if not surf.splits:
        return [(layer_marble, alpha)]
    out = []
    for key, part in partition.part_alphas(alpha, surf.splits).items():
        marble_id = surf.parts.get(key, layer_marble)
        if marble_id is None:
            continue  # "no tile": the photo stays
        if marble_id != layer_marble:
            with session() as s:
                if s.get(Marble, marble_id) is None:
                    log.warning("compose: part %s of %s has a deleted tile; using the layer's", key, surf.id)
                    marble_id = layer_marble
        out.append((marble_id, part))
    return out


class SplitsIn(BaseModel):
    lines: list[tuple[float, float, float, float]] = Field(default_factory=list, max_length=partition.MAX_LINES)
    # part key ("+-..", one sign per line) -> marble id, or null for no tile
    parts: dict[str, str | None] = Field(default_factory=dict)


@app.put("/api/rooms/{room_id}/scan/surfaces/{surface_id}/splits")
def set_splits(room_id: str, surface_id: str, body: SplitsIn, request: Request,
               user: User | None = Depends(auth.current_user)):
    """Split a scanned surface with straight lines into parts and choose each part's tile
    (`pipeline/partition.py`); an empty list of lines removes the split."""
    room = _get_room(room_id)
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
        if surf.kind not in _SURFACE_NAMES:
            raise HTTPException(400, f"{surf.label} cannot be split on its own")
        for key, marble_id in body.parts.items():
            if marble_id is None:
                continue
            # a part may only be tiled with a product the caller may see
            m = auth.owned_marble(user, marble_id, auth.customer_session_id(request))
            if _PRODUCT_SURFACE[surf.kind] not in set(m.surfaces.split(",")):
                raise HTTPException(400, f"{m.name} is not offered for {surf.label.lower()}")
        surf.splits = [list(map(float, ln)) for ln in body.lines]
        surf.parts = dict(body.parts) if body.lines else {}
        scan.save_scan(room_id, room_scan)
    log.info("scan %s: %s split by %d line(s), %d part(s) set", room_id, surface_id, len(body.lines), len(surf.parts))
    return scan.scan_block(room_scan)


class ScanSurfaceIn(BaseModel):
    kind: Surface
    mask_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    quad: list[tuple[float, float]] = Field(min_length=4, max_length=4)
    quad_width_mm: float = Field(gt=10, le=100_000)
    quad_height_mm: float | None = Field(default=None, gt=10, le=100_000)
    replaces: str | None = None
    # "This is a box or pillar: tile every side": the selection is an object, saved as
    # one surface per face (`faces.py`), grouped as one "Box N". Walls only.
    clad: bool = False
    # The customer typed or measured `quad_width_mm` ("Width of yellow area"): it sets
    # the scale of the whole room (`_in_room_scale`). False: it is the editor's own
    # estimate sent back, and says nothing.
    width_set: bool = False


_SURFACE_NAMES = {"floor": ("floor", "Floor"), "wall": ("wall", "Wall"), "countertop": ("counter", "Countertop")}


def _group_light(room_scan: scan.RoomScan, covered: np.ndarray | None,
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


_frames_cache: dict[tuple, dict] = {}


def _wall_frames(room_id: str, room_scan: scan.RoomScan, geo: depth.RoomGeometry | None,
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
    down, floor = _room_down(room_id, geo)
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


def _render_key(surf) -> tuple[int, int]:
    """The order surfaces are drawn in: floor, walls, countertops; the faces of a clad
    object after the plain walls (the wall behind the object must not cover it)."""
    return _RENDER_ORDER[surf.kind], 1 if getattr(surf, "group", None) else 0


def _room_down(room_id: str, geo: depth.RoomGeometry) -> tuple[np.ndarray | None, layout.ScanPlane | None]:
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


@dataclass
class _Clad:
    sel: np.ndarray  # the object's alpha, straightened once
    faces: list  # (faces.Face, its quad (geometry.Plane), its grid origin (u, v) mm)


def _face_plane(img: np.ndarray, mask: np.ndarray, normal, distance: float, f: float,
                down: np.ndarray | None, grid_dir: np.ndarray | None) -> geometry.Plane | None:
    """The quad of one face of a clad object, or None if /api/render would not accept it."""
    top = faces.is_level(normal, down)
    if top and grid_dir is None:  # any horizontal direction on the top places a grid
        grid_dir = np.cross(np.asarray(normal, np.float64), [1.0, 0.0, 0.0])
    plane = geometry.plane_from_fit(img, mask, "countertop" if top else "wall", f, np.asarray(normal), distance,
                                    down=None if top else down, grid_dir=grid_dir if top else None,
                                    min_edge_px=geometry.MIN_EDGE_QUAD_PX, plausible=False)
    if plane is None:
        return None
    h, w = mask.shape
    q = plane.quad
    on_screen = (q >= 0).all() and (q[:, 0] <= w).all() and (q[:, 1] <= h).all()
    return plane if on_screen and geometry.quad_is_valid(q, geometry.MIN_EDGE_QUAD_PX) else None


def _plane_point(plane: geometry.Plane, uv: tuple[float, float], normal: np.ndarray, distance: float,
                 K: np.ndarray) -> np.ndarray:
    """The point in space (camera frame, mm) at the plane coordinates `uv` of a face."""
    px = plane.homography() @ np.array([uv[0], uv[1], 1.0])
    ray = np.linalg.inv(K) @ (px / px[2])
    return ray * (distance / float(normal @ ray))


def _clad_faces(room: Room, img: np.ndarray, mask: np.ndarray, geo: depth.RoomGeometry) -> _Clad | None:
    """The faces of the object the customer selected, each with its quad and its grid
    origin; None when the selection is one plane (the caller saves it as one surface).

    The tile grid of a vertical face starts on its corner with another vertical face
    (else its own left edge) and on the floor line (else its seam with the top, else
    its own bottom), so the joints turn the corner and line up with the room's walls;
    a step (parallel to the front, set back) continues the front's grid; a top's starts
    on its corner with the faces below it."""
    f = geo.focal_px
    h, w = mask.shape
    K = geometry.intrinsics(f, w, h)
    sel = straighten.straighten_alpha(cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 0.8), img,
                                      _photo_lines(room.image))
    down, floor = _room_down(room.id, geo)
    lines = _photo_lines(room.image)
    found = faces.split_faces(sel, geo, down,
                              usable=lambda n, d, m: _face_plane(img, m, n, d, f, down, None) is not None,
                              image_bgr=img, lines=lines)
    if not found:
        return None
    sp = [layout.ScanPlane(f"face-{k}", "wall", x.normal, x.distance, x.alpha >= 0.5) for k, x in enumerate(found)]
    front = next((k for k, x in enumerate(found) if x.role == "front"), None)
    planes = []
    for x in found:
        grid_dir = found[front].normal if (x.role == "top" and front is not None) else None
        plane = _face_plane(img, x.alpha >= 0.5, x.normal, x.distance, f, down, grid_dir)
        if plane is None:
            return None  # usable a moment ago: never expected; save one surface instead
        planes.append(plane)
    out = [None] * len(found)
    origin: dict[int, np.ndarray] = {}  # a vertical face's grid origin as a point in space
    # the front first: a step (a face parallel to it, set back) continues its grid
    for k, x in sorted(enumerate(found), key=lambda kx: kx[1].role != "front"):
        plane = planes[k]
        uv = scan._mask_coords(plane, x.alpha >= 0.5)
        if x.role == "step" and front in origin:
            # the front's origin carried straight back (or forward) onto the step's plane:
            # the joints of the two run on, as on one wall
            X = origin[front] + (x.distance - float(x.normal @ origin[front])) * x.normal
            u, v = scan._plane_coords(plane, X, K)
        elif x.role == "top":
            sides = sorted((j for j in x.convex_with if found[j].role != "top"), key=lambda j: j != front)
            if len(sides) >= 2:
                u, v = scan._plane_coords(plane, scan._meet(sp[k], sp[sides[0]], sp[sides[1]]), K)
            elif sides:
                u, v = scan._plane_coords(plane, scan._meet(sp[k], sp[sides[0]]), K)
            else:
                u, v = uv[:, 0].min(), uv[:, 1].min()
        else:
            other = next((j for j in sorted(x.convex_with) if found[j].role != "top"), None)
            u = (scan._plane_coords(plane, scan._meet(sp[k], sp[other]), K)[0] if other is not None
                 else uv[:, 0].min())
            top = next((j for j in sorted(x.convex_with) if found[j].role == "top"), None)
            if floor is not None:
                v = scan._plane_coords(plane, scan._meet(sp[k], floor), K)[1]
            elif top is not None:
                v = scan._plane_coords(plane, scan._meet(sp[k], sp[top]), K)[1]
            else:
                v = uv[:, 1].max()
        if x.role != "top":
            origin[k] = _plane_point(plane, (float(u), float(v)), x.normal, x.distance, K)
        out[k] = (x, plane, (float(u), float(v)))
    return _Clad(sel, out)


GAP_FRAC, MIN_GAP_PX = 0.008, 4  # the gap closed between an object and a wall: this far from each


def _close_gaps(surfaces: list, sel: np.ndarray) -> None:
    """Give the walls and the floor the hairline left between them and a clad object.

    The object's selection and the wall's own outline are drawn separately, and a few
    pixels of the photo stay between them (the object's dark edge): tiled on both
    sides, that strip shows as a dirty line around the object. The wall goes on behind
    the object, so the strip is the wall's - up to `GAP_FRAC` of the photo from each,
    and only where no surface is."""
    h, w = sel.shape
    r = max(MIN_GAP_PX, round(GAP_FRAC * min(h, w)))
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    obj = sel >= 0.5
    near_obj = cv2.dilate(obj.astype(np.uint8), disk).astype(bool)
    claimed = obj.copy()
    for s in surfaces:
        claimed |= s.alpha >= 0.5
    for s in surfaces:
        if s.kind not in ("floor", "wall") or s.group:
            continue
        on = s.alpha >= 0.5
        if not (on & near_obj).any():
            continue
        closed = cv2.morphologyEx((on | obj).astype(np.uint8), cv2.MORPH_CLOSE, disk).astype(bool)
        gap = closed & ~claimed & near_obj & cv2.dilate(on.astype(np.uint8), disk).astype(bool)
        if not gap.any():
            continue
        edge = obj & ~cv2.erode(obj.astype(np.uint8), np.ones((2 * level.UNDERLAP_PX + 1,) * 2, np.uint8)).astype(bool)
        filled = cv2.GaussianBlur((on | gap | (edge & cv2.dilate(gap.astype(np.uint8), np.ones((5, 5), np.uint8))
                                               .astype(bool))).astype(np.float32), (0, 0), 0.8)
        s.alpha = np.where(cv2.dilate(gap.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool),
                           np.maximum(s.alpha, filled), s.alpha).astype(np.float32)
        claimed |= gap


def _save_clad(room_scan: scan.RoomScan, body: ScanSurfaceIn, clad: _Clad) -> tuple[str, str | None]:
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
        groups = {s.group for s in surfaces if s.group}
        n = 1
        while f"box-{n}" in groups:
            n += 1
        group = f"box-{n}"
    box_label = "Box " + group.split("-", 1)[1]
    # The object stands in front of them. They stop a little *under* its edge, not on
    # it: the faces are drawn over them, and where two soft edges only met, a quarter
    # of the photo showed through as a faint line around the object.
    inner = cv2.erode((clad.sel >= 0.5).astype(np.uint8), np.ones((2 * level.UNDERLAP_PX + 1,) * 2, np.uint8))
    behind = 1.0 - cv2.GaussianBlur(inner.astype(np.float32), (0, 0), 0.8)
    for s in surfaces:
        if s.kind in ("floor", "wall"):
            s.alpha = (s.alpha * behind).astype(np.float32)
    _close_gaps(surfaces, clad.sel)
    taken = {s.id for s in surfaces}
    seen: dict[str, int] = {}
    n = 1
    for face, plane, offset in clad.faces:
        while f"wall-{n}" in taken:
            n += 1
        taken.add(f"wall-{n}")
        seen[face.role] = seen.get(face.role, 0) + 1
        label = f"{box_label} {face.role}" + ("" if seen[face.role] == 1 else f" {seen[face.role]}")
        surfaces.append(scan.ScanSurface(f"wall-{n}", "wall", label, plane, offset, face.alpha,
                                         source="hand", group=group))
    surfaces.sort(key=_render_key)  # stable: keeps the scan's order per kind
    return group, replaced


@app.post("/api/rooms/{room_id}/scan/surfaces")
def add_scan_surface(room_id: str, body: ScanSurfaceIn):
    """Add a hand-selected surface to the room scan, or replace one of the same kind.

    Works without an automatic scan too: the scan then holds just the hand-added surfaces."""
    room = _get_room(room_id)
    if body.clad and body.kind != "wall":
        raise HTTPException(400, "only a wall can be saved as an object's faces")
    mask, plane = _mask_and_plane(room, body.mask_id, body.quad, body.quad_width_mm, body.quad_height_mm)
    # The surface is stored in the model's mm, and the room's scale says how large that
    # is: a typed width changes the scale (for every surface), not this surface alone.
    width, k = _in_room_scale(room, body.kind, mask, body.quad, body.quad_width_mm, body.width_set)
    plane = roomscale.resized(plane, width)
    rescaled = k != _room_scale(room)
    real = roomscale.scaled_plane(plane, k)  # as the customer sees it: what the log keeps
    edits = _edits(room, body.mask_id, mask)
    clad_note = None
    if body.clad:
        geo = _load_geometry(room.id)
        clad = None
        if geo is None:
            clad_note = {"faces": 1, "reason": "no_depth"}
        else:
            clad = _clad_faces(room, storage.load_image("rooms", room.image), mask, geo)
            if clad is None:
                clad_note = {"faces": 1, "reason": "one_plane"}
        if clad is not None:
            with scan.room_lock(room_id):
                room_scan = scan.load_scan(room_id)
                if room_scan is None or room_scan.status != "ok":
                    room_scan = scan.RoomScan("ok", [], room_scan.labels if room_scan else None)
                group, replaced = _save_clad(room_scan, body, clad)
                if rescaled:
                    _set_room_scale(room_id, k, room_scan)
                scan.save_scan(room_id, room_scan)
            training.log_fix(room_id, room.image, body.kind, group, replaced, mask, body.quad,
                             real.width_mm, real.height_mm, origin=edits.origin, start=edits.start,
                             loops=edits.loops, added=edits.added, cut=edits.cut, scale=k)
            log.info("scan %s: %s clad by hand as %d face(s)", room_id, group, len(clad.faces))
            return {**scan.scan_block(room_scan), "clad": {"group": group, "faces": len(clad.faces)}}

    with scan.room_lock(room_id):  # load-modify-save: concurrent edits must not lose one
        room_scan = scan.load_scan(room_id)
        if room_scan is None or room_scan.status != "ok":
            room_scan = scan.RoomScan("ok", [], room_scan.labels if room_scan else None)
        surfaces = room_scan.surfaces
        prefix, name = _SURFACE_NAMES[body.kind]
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
            geo = _load_geometry(room.id)
            focal = geo.focal_px if geo is not None else room.focal_px
            img = storage.load_image("rooms", room.image)
            for j, face in enumerate(_hand_faces(room, img, mask, plane, layout.SLAB_BAND_MM, focal)):
                band = slab_edge.band_alpha(np.array(face.edge["top_normal"]), face.edge["top_distance"],
                                            np.array(face.edge["face_normal"]), face.edge["face_distance"],
                                            slab_edge.columns_from_ranges(face.edge["col_ranges"]),
                                            mask.shape, face.edge["focal_px"], mask.shape[1] / 2,
                                            mask.shape[0] / 2, np.array(face.edge["down"]),
                                            layout.SLAB_BAND_MM)
                surfaces.append(scan.ScanSurface(
                    f"{sid}-edge" + ("" if j == 0 else str(j + 1)), "counter_edge", f"{top_label} edge",
                    face.plane, face.offset_mm, band, edge=face.edge, source="hand"))
        surfaces.sort(key=_render_key)  # stable: keeps the scan's order per kind
        if rescaled:
            _set_room_scale(room_id, k, room_scan)
        scan.save_scan(room_id, room_scan)
    training.log_fix(room_id, room.image, body.kind, sid, sid if index is not None else None,
                     mask, body.quad, real.width_mm, real.height_mm,
                     origin=edits.origin, start=edits.start, loops=edits.loops, added=edits.added, cut=edits.cut,
                     scale=k)
    log.info("scan %s: %s %s by hand", room_id, "replaced" if index is not None else "added", sid)
    block = scan.scan_block(room_scan)
    return {**block, "clad": clad_note} if clad_note else block


@app.delete("/api/rooms/{room_id}/scan/surfaces/{surface_id}")
def remove_scan_surface(room_id: str, surface_id: str):
    """Take a surface out of the room scan: one the scan should not have found, or two
    walls it found as one (removed, then drawn again one by one with "Add a missing wall").

    What was made together goes together: a clad object's faces, a countertop's front
    faces. The rest of the scan is left as it is."""
    room = _get_room(room_id)
    with scan.room_lock(room_id):  # load-modify-save: concurrent edits must not lose one
        room_scan = scan.load_scan(room_id)
        surf = next((s for s in room_scan.surfaces if s.id == surface_id), None) if room_scan else None
        if surf is None:
            raise HTTPException(404, f"there is no surface {surface_id}")
        if surf.kind not in _SURFACE_NAMES:
            raise HTTPException(400, f"{surf.label} cannot be removed on its own")

        def goes(x) -> bool:
            if x.id == surf.id:
                return True
            if surf.group and x.group == surf.group:
                return True
            return surf.kind == "countertop" and countertop.top_id_of(x.id) == surf.id

        removed = [x for x in room_scan.surfaces if goes(x)]
        room_scan.surfaces[:] = [x for x in room_scan.surfaces if not goes(x)]
        scan.save_scan(room_id, room_scan)
    training.log_removed(room_id, room.image, surf.kind, removed)
    log.info("scan %s: %s removed by hand (%d surface(s))", room_id, surface_id, len(removed))
    return scan.scan_block(room_scan)


@app.get("/api/health")
def health():
    return {"ok": True}


# ------------------------------------------------------------------ the files
#
# One place decides who may have a file. The sellers' own photos are theirs:
# only the seller and the admin may fetch them. Everything else (a room's
# photo, its scan, a render, a mask) is addressed by a random id and stays
# open, the way the customer's room links already are.


# The kinds whose files belong to a seller, and the model that owns them.
_TENANT_FILES = {"marbles": Marble, "tiles": SavedTile}


@app.get("/files/{kind}/{name:path}")
def get_file(kind: str, name: str, request: Request):
    """The file, if the caller may have it."""
    root = storage.root().resolve()
    path = (root / kind / name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(404, "not found")
    model = _TENANT_FILES.get(kind)
    if model is not None:
        user = auth.current_user(request)
        customer_sid = auth.customer_session_id(request)
        with session() as s:
            row = s.exec(select(model).where(model.image == Path(name).name)).first()
        if row is None:
            raise HTTPException(404, "not found")
        allowed = (auth.can_see_marble(user, row, customer_sid)
                   if model is Marble else auth.can_see_tile(user, row))
        if not allowed:
            # 404, not 403: the answer must not confirm that the file is there.
            raise HTTPException(404, "not found")
    return FileResponse(path)


_frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _frontend.is_dir():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
