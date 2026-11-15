from __future__ import annotations

import base64
import hmac
import io
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field
from sqlmodel import select
from starlette.concurrency import run_in_threadpool

from . import storage, training
from .models import Event, Marble, Room, SavedTile, session
from .pipeline import config, coverage, depth, geometry, intrinsic, labels, lasso, objects, partition, scan, slab_edge, straighten
# (the render module is not imported as `render`: the /api/render endpoint below is named that)
from .pipeline.render import apply_edge_lighting, edge_light_params, edge_lighting, local_scale, render_surface
from .pipeline.segment import get_segmenter
from .pipeline.texture import build_texture

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("marble")

app = FastAPI(title="Marble Visualizer")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

Finish = Literal["polished", "honed", "matte"]
Surface = Literal["floor", "wall", "countertop"]
Layout = Literal["straight", "staggered", "continuous"]
EdgeProfile = Literal["square", "eased"]

# The slab's edge: how thick a slab is, how far it reaches over its base, and how
# its corner is finished. The thickness is what the render draws the front face
# with; the overhang how deep the contact shadow goes.
THICKNESS_MM = (12.0, 100.0)
OVERHANG_MM = (0.0, 40.0)
DEFAULT_THICKNESS_MM = 20.0
DEFAULT_OVERHANG_MM = 20.0
DEFAULT_EDGE_PROFILE = "eased"
# Below this the photo has fewer pixels than millimetres: the tile cannot show
# its pattern, and the shop is told so.
MIN_SOURCE_PX_PER_MM = 1.0


# ------------------------------------------------------------------ marbles

# The shop's catalogue tools (every product incl. customers' uploads, shop uploads,
# deletes) need this key in the X-Shop-Key header; unset = open (development).
if not os.environ.get("MARBLE_SHOP_KEY"):
    log.warning("MARBLE_SHOP_KEY is not set: the shop endpoints are open to everyone")


def _require_shop(key: str | None) -> None:
    expected = os.environ.get("MARBLE_SHOP_KEY")
    if expected and not (key and hmac.compare_digest(key.encode(), expected.encode())):
        raise HTTPException(403, "shop key required")


@app.post("/api/marbles")
async def create_marble(
    image: UploadFile = File(...),
    name: str = Form(...),
    width_mm: float = Form(..., gt=0, le=5000),
    height_mm: float = Form(..., gt=0, le=5000),
    finish: Finish = Form("polished"),
    surfaces: str = Form("floor,wall,countertop"),
    source: str = Form("shop"),
    session_id: str | None = Form(None),
    thickness_mm: float | None = Form(None),
    overhang_mm: float | None = Form(None),
    edge_profile: str | None = Form(None),
    x_shop_key: str | None = Header(None),
):
    surface_list = _parse_surfaces(surfaces)
    if source not in ("shop", "customer"):
        raise HTTPException(400, "source must be 'shop' or 'customer'")
    if source == "shop":
        _require_shop(x_shop_key)
    session_id = (session_id or "").strip() or None
    if source == "customer" and not session_id:
        raise HTTPException(400, "session_id is required for customer uploads")
    thickness, overhang, profile = _edge_details(thickness_mm, overhang_mm, edge_profile)
    try:
        img = storage.decode_image(await image.read(), storage.MAX_MARBLE_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    mid = storage.new_id()
    fname = f"{mid}.jpg"
    storage.save_image("marbles", fname, img, quality=95)
    marble = Marble(id=mid, name=name.strip() or "Marble", width_mm=width_mm,
                    height_mm=height_mm, finish=finish, image=fname,
                    surfaces=",".join(surface_list), source=source,
                    session_id=session_id if source == "customer" else None,
                    thickness_mm=thickness, overhang_mm=overhang, edge_profile=profile,
                    source_px_per_mm=_source_px_per_mm(img, width_mm, height_mm))
    with session() as s:
        s.add(marble)
        s.commit()
        s.refresh(marble)
    if marble.source_px_per_mm is not None and marble.source_px_per_mm < MIN_SOURCE_PX_PER_MM:
        log.info("marble %s: the photo has only %.2f px per mm (%dx%d for %gx%g mm)",
                 marble.id, marble.source_px_per_mm, img.shape[1], img.shape[0],
                 marble.width_mm, marble.height_mm)
    return _marble_out(marble)


@app.get("/api/marbles")
def list_marbles(all: bool = False, session_id: str | None = None, x_shop_key: str | None = Header(None)):
    """Shop products by default; `session_id` adds that session's uploads; `all` is
    everything (shop only)."""
    if all:
        _require_shop(x_shop_key)
    q = select(Marble).order_by(Marble.created_at.desc())
    if not all:
        cond = Marble.source == "shop"
        if session_id:
            cond = cond | ((Marble.source == "customer") & (Marble.session_id == session_id))
        q = q.where(cond)
    with session() as s:
        rows = s.exec(q).all()
    return [_marble_out(m) for m in rows]


@app.get("/api/marbles/{marble_id}")
def get_marble(marble_id: str):
    """One product, by its id (the ids are random: the same way a photo's URL works)."""
    with session() as s:
        m = s.get(Marble, marble_id)
    if not m:
        raise HTTPException(404, "marble not found")
    return _marble_out(m)


class MarbleIn(BaseModel):
    """What may be changed about a product in the catalogue."""

    name: str | None = None
    width_mm: float | None = Field(default=None, gt=0, le=5000)
    height_mm: float | None = Field(default=None, gt=0, le=5000)
    finish: Finish | None = None
    surfaces: str | None = None
    thickness_mm: float | None = None
    overhang_mm: float | None = None
    edge_profile: EdgeProfile | None = None


@app.put("/api/marbles/{marble_id}")
def update_marble(marble_id: str, body: MarbleIn, x_shop_key: str | None = Header(None)):
    """Change a product in the catalogue (the shop's own products only)."""
    _require_shop(x_shop_key)
    with session() as s:
        m = s.get(Marble, marble_id)
        if not m:
            raise HTTPException(404, "marble not found")
        if m.source != "shop":
            raise HTTPException(400, "only the shop's own products can be changed")
        changed = []
        if body.name is not None and body.name.strip() and body.name.strip() != m.name:
            m.name = body.name.strip()
            changed.append("name")
        if body.width_mm is not None and body.width_mm != m.width_mm:
            m.width_mm = body.width_mm
            changed.append("width")
        if body.height_mm is not None and body.height_mm != m.height_mm:
            m.height_mm = body.height_mm
            changed.append("height")
        if body.finish is not None and body.finish != m.finish:
            m.finish = body.finish
            changed.append("finish")
        if body.surfaces is not None:
            surfaces = ",".join(_parse_surfaces(body.surfaces))
            if surfaces != m.surfaces:
                m.surfaces = surfaces
                changed.append("surfaces")
        if body.thickness_mm is not None or body.overhang_mm is not None or body.edge_profile is not None:
            thickness, overhang, profile = _edge_details(
                body.thickness_mm if body.thickness_mm is not None else m.thickness_mm,
                body.overhang_mm if body.overhang_mm is not None else m.overhang_mm,
                body.edge_profile if body.edge_profile is not None else m.edge_profile)
            if thickness != m.thickness_mm:
                m.thickness_mm = thickness
                changed.append("thickness")
            if overhang != m.overhang_mm:
                m.overhang_mm = overhang
                changed.append("overhang")
            if profile != m.edge_profile:
                m.edge_profile = profile
                changed.append("edge")
        s.add(m)
        s.commit()
        s.refresh(m)
    _texture.cache_clear()  # the tile's look changed
    if changed:
        _log_event("product_edited", f'Changed "{m.name}" in the catalog',
                   image_url=storage.url("marbles", m.image), details={"changed": changed})
    return _marble_out(m)


@app.post("/api/marbles/{marble_id}/photo")
async def replace_marble_photo(marble_id: str, image: UploadFile = File(...),
                                x_shop_key: str | None = Header(None)):
    """A better photo for a product in the catalogue (the old one goes)."""
    _require_shop(x_shop_key)
    try:
        img = storage.decode_image(await image.read(), storage.MAX_MARBLE_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    with session() as s:
        m = s.get(Marble, marble_id)
        if not m:
            raise HTTPException(404, "marble not found")
        if m.source != "shop":
            raise HTTPException(400, "only the shop's own products can be changed")
        old = m.image
        fname = f"{storage.new_id()}.jpg"
        storage.save_image("marbles", fname, img, quality=95)
        m.image = fname
        s.add(m)
        s.commit()
        s.refresh(m)
    storage.path("marbles", old).unlink(missing_ok=True)
    _texture.cache_clear()
    _log_event("product_photo", f'New photo for "{m.name}" in the catalog',
               image_url=storage.url("marbles", m.image))
    return _marble_out(m)


@app.delete("/api/marbles/{marble_id}")
def delete_marble(marble_id: str, x_shop_key: str | None = Header(None)):
    _require_shop(x_shop_key)
    with session() as s:
        m = s.get(Marble, marble_id)
        if not m:
            raise HTTPException(404, "marble not found")
        s.delete(m)
        s.commit()
    storage.path("marbles", m.image).unlink(missing_ok=True)
    _texture.cache_clear()
    _log_event("product_deleted", f'Deleted "{m.name}" from the catalog')
    return {"ok": True}


_SURFACES = ("floor", "wall", "countertop")


def _parse_surfaces(raw: str) -> list[str]:
    """Comma list -> deduplicated surfaces in canonical order; 400 if empty or unknown."""
    parts = {p.strip() for p in raw.split(",") if p.strip()}
    if not parts or not parts <= set(_SURFACES):
        raise HTTPException(400, "surfaces must be a non-empty comma list of floor, wall, countertop")
    return [s for s in _SURFACES if s in parts]


def _edge_details(thickness_mm: float | None, overhang_mm: float | None,
                  edge_profile: str | None) -> tuple[float, float, str]:
    """The slab's edge, with the defaults and the limits checked."""
    thickness = DEFAULT_THICKNESS_MM if thickness_mm is None else thickness_mm
    overhang = DEFAULT_OVERHANG_MM if overhang_mm is None else overhang_mm
    profile = DEFAULT_EDGE_PROFILE if edge_profile is None else edge_profile
    if not THICKNESS_MM[0] <= thickness <= THICKNESS_MM[1]:
        raise HTTPException(422, f"thickness_mm must be between {THICKNESS_MM[0]:g} and {THICKNESS_MM[1]:g}")
    if not OVERHANG_MM[0] <= overhang <= OVERHANG_MM[1]:
        raise HTTPException(422, f"overhang_mm must be between {OVERHANG_MM[0]:g} and {OVERHANG_MM[1]:g}")
    if profile not in ("square", "eased"):
        raise HTTPException(422, "edge_profile must be 'square' or 'eased'")
    return thickness, overhang, profile


def _source_px_per_mm(image: np.ndarray, width_mm: float, height_mm: float) -> float:
    """The photo's own resolution in pixels per millimetre.

    The texture is cropped to the slab's proportions first, so this is the
    resolution the renderer really works with.
    """
    from .pipeline.texture import crop_to_aspect

    cropped = crop_to_aspect(image, width_mm / max(height_mm, 1e-6))
    return float(cropped.shape[1] / max(width_mm, 1e-6))


def _marble_out(m: Marble) -> dict:
    return {
        "surfaces": [s for s in m.surfaces.split(",") if s], "source": m.source,
        "id": m.id, "name": m.name, "width_mm": m.width_mm, "height_mm": m.height_mm,
        "finish": m.finish, "image_url": storage.url("marbles", m.image),
        "thickness_mm": m.thickness_mm, "overhang_mm": m.overhang_mm,
        "edge_profile": m.edge_profile, "source_px_per_mm": m.source_px_per_mm,
    }


# ------------------------------------------------------------------ the shop's tile library
#
# The shop keeps its tiles here: the photo and the details, ready to be published
# to the catalogue the customers see (or to be offered in another size). The
# customers never see this list - only the shop does.


@app.get("/api/shop/tiles")
def list_saved_tiles(x_shop_key: str | None = Header(None)):
    """The shop's own tiles (not published to the customers)."""
    _require_shop(x_shop_key)
    with session() as s:
        rows = s.exec(select(SavedTile).order_by(SavedTile.created_at.desc())).all()
    return [_saved_tile_out(t) for t in rows]


@app.post("/api/shop/tiles")
async def create_saved_tile(
    image: UploadFile = File(...),
    name: str = Form(...),
    width_mm: float = Form(..., gt=0, le=5000),
    height_mm: float = Form(..., gt=0, le=5000),
    finish: Finish = Form("polished"),
    surfaces: str = Form("floor,wall,countertop"),
    thickness_mm: float | None = Form(None),
    overhang_mm: float | None = Form(None),
    edge_profile: str | None = Form(None),
    x_shop_key: str | None = Header(None),
):
    """Keep a tile in the shop's library: its photo and its details, to be published later."""
    _require_shop(x_shop_key)
    surface_list = _parse_surfaces(surfaces)
    thickness, overhang, profile = _edge_details(thickness_mm, overhang_mm, edge_profile)
    try:
        img = storage.decode_image(await image.read(), storage.MAX_MARBLE_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    tid = storage.new_id()
    fname = f"{tid}.jpg"
    storage.save_image("tiles", fname, img, quality=95)
    tile = SavedTile(id=tid, name=name.strip() or "Marble", width_mm=width_mm, height_mm=height_mm,
                     finish=finish, image=fname, surfaces=",".join(surface_list),
                     thickness_mm=thickness, overhang_mm=overhang, edge_profile=profile)
    with session() as s:
        s.add(tile)
        s.commit()
        s.refresh(tile)
    _log_event("tile_saved", f'Saved the tile "{tile.name}"', tile_id=tile.id,
               image_url=storage.url("tiles", tile.image))
    return _saved_tile_out(tile)


class SavedTileIn(BaseModel):
    """What may be changed about a saved tile (its photo stays)."""

    name: str | None = None
    width_mm: float | None = Field(default=None, gt=0, le=5000)
    height_mm: float | None = Field(default=None, gt=0, le=5000)
    finish: Finish | None = None
    surfaces: str | None = None
    thickness_mm: float | None = None
    overhang_mm: float | None = None
    edge_profile: EdgeProfile | None = None


@app.put("/api/shop/tiles/{tile_id}")
def update_saved_tile(tile_id: str, body: SavedTileIn, x_shop_key: str | None = Header(None)):
    """Change a saved tile's name, size, finish or surfaces."""
    _require_shop(x_shop_key)
    with session() as s:
        tile = s.get(SavedTile, tile_id)
        if tile is None:
            raise HTTPException(404, "tile not found")
        changed = []
        if body.name is not None and body.name.strip() and body.name.strip() != tile.name:
            tile.name = body.name.strip()
            changed.append("name")
        if body.width_mm is not None and body.width_mm != tile.width_mm:
            tile.width_mm = body.width_mm
            changed.append("width")
        if body.height_mm is not None and body.height_mm != tile.height_mm:
            tile.height_mm = body.height_mm
            changed.append("height")
        if body.finish is not None and body.finish != tile.finish:
            tile.finish = body.finish
            changed.append("finish")
        if body.surfaces is not None:
            surfaces = ",".join(_parse_surfaces(body.surfaces))
            if surfaces != tile.surfaces:
                tile.surfaces = surfaces
                changed.append("surfaces")
        if body.thickness_mm is not None or body.overhang_mm is not None or body.edge_profile is not None:
            thickness, overhang, profile = _edge_details(
                body.thickness_mm if body.thickness_mm is not None else tile.thickness_mm,
                body.overhang_mm if body.overhang_mm is not None else tile.overhang_mm,
                body.edge_profile if body.edge_profile is not None else tile.edge_profile)
            if thickness != tile.thickness_mm:
                tile.thickness_mm = thickness
                changed.append("thickness")
            if overhang != tile.overhang_mm:
                tile.overhang_mm = overhang
                changed.append("overhang")
            if profile != tile.edge_profile:
                tile.edge_profile = profile
                changed.append("edge")
        s.add(tile)
        s.commit()
        s.refresh(tile)
    if changed:
        _log_event("tile_edited", f'Changed the tile "{tile.name}" ({", ".join(changed)})',
                   tile_id=tile.id, image_url=storage.url("tiles", tile.image),
                   details={"changed": changed})
    return _saved_tile_out(tile)


@app.post("/api/shop/tiles/{tile_id}/photo")
async def replace_saved_tile_photo(tile_id: str, image: UploadFile = File(...),
                                   x_shop_key: str | None = Header(None)):
    """A better photo for a saved tile (the old one goes)."""
    _require_shop(x_shop_key)
    try:
        img = storage.decode_image(await image.read(), storage.MAX_MARBLE_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    with session() as s:
        tile = s.get(SavedTile, tile_id)
        if tile is None:
            raise HTTPException(404, "tile not found")
        old = tile.image
        fname = f"{storage.new_id()}.jpg"
        storage.save_image("tiles", fname, img, quality=95)
        tile.image = fname
        s.add(tile)
        s.commit()
        s.refresh(tile)
    storage.path("tiles", old).unlink(missing_ok=True)
    _log_event("tile_photo", f'New photo for the tile "{tile.name}"', tile_id=tile.id,
               image_url=storage.url("tiles", tile.image))
    return _saved_tile_out(tile)


@app.delete("/api/shop/tiles/{tile_id}")
def delete_saved_tile(tile_id: str, x_shop_key: str | None = Header(None)):
    """Forget a saved tile (its photo goes with it)."""
    _require_shop(x_shop_key)
    with session() as s:
        tile = s.get(SavedTile, tile_id)
        if tile is None:
            raise HTTPException(404, "tile not found")
        s.delete(tile)
        s.commit()
    storage.path("tiles", tile.image).unlink(missing_ok=True)
    _log_event("tile_forgotten", f'Forgot the tile "{tile.name}"', tile_id=tile.id)
    return {"ok": True}


@app.post("/api/shop/tiles/{tile_id}/publish")
def publish_saved_tile(tile_id: str, body: SavedTileIn | None = None,
                       x_shop_key: str | None = Header(None)):
    """Put a saved tile into the catalogue the customers see.

    The photo is copied, so the catalogue entry and the saved tile stay apart:
    deleting one keeps the other. What the catalogue entry gets may differ from
    the saved tile (the same slab in another size)."""
    _require_shop(x_shop_key)
    body = body or SavedTileIn()
    with session() as s:
        tile = s.get(SavedTile, tile_id)
        if tile is None:
            raise HTTPException(404, "tile not found")
        src = storage.path("tiles", tile.image)
        if not src.exists():
            raise HTTPException(410, "the tile's photo is gone")
        mid = storage.new_id()
        fname = f"{mid}.jpg"
        storage.path("marbles", fname).write_bytes(src.read_bytes())
        marble = Marble(
            id=mid,
            name=(body.name if body.name is not None else tile.name).strip() or "Marble",
            width_mm=body.width_mm if body.width_mm is not None else tile.width_mm,
            height_mm=body.height_mm if body.height_mm is not None else tile.height_mm,
            finish=body.finish or tile.finish,
            image=fname,
            surfaces=",".join(_parse_surfaces(body.surfaces)) if body.surfaces else tile.surfaces,
            source="shop",
            thickness_mm=body.thickness_mm if body.thickness_mm is not None else tile.thickness_mm,
            overhang_mm=body.overhang_mm if body.overhang_mm is not None else tile.overhang_mm,
            edge_profile=body.edge_profile or tile.edge_profile,
            source_px_per_mm=_source_px_per_mm(
                storage.load_image("tiles", tile.image),
                body.width_mm if body.width_mm is not None else tile.width_mm,
                body.height_mm if body.height_mm is not None else tile.height_mm),
        )
        s.add(marble)
        s.commit()
        s.refresh(marble)
    log.info("shop: saved tile %s published as %s", tile_id, marble.id)
    _log_event("tile_published", f'Published "{marble.name}" to the catalog', tile_id=tile_id,
               image_url=storage.url("marbles", marble.image),
               details={"marble_id": marble.id, "width_mm": marble.width_mm,
                        "height_mm": marble.height_mm})
    return _marble_out(marble)


def _saved_tile_out(t: SavedTile) -> dict:
    return {
        "id": t.id, "name": t.name, "width_mm": t.width_mm, "height_mm": t.height_mm,
        "finish": t.finish, "surfaces": [s for s in t.surfaces.split(",") if s],
        "image_url": storage.url("tiles", t.image),
        "thickness_mm": t.thickness_mm, "overhang_mm": t.overhang_mm,
        "edge_profile": t.edge_profile,
    }


# ------------------------------------------------------------------ the shop's history


def _log_event(kind: str, what: str, *, tile_id: str | None = None,
               image_url: str | None = None, details: dict | None = None) -> None:
    """A line of the shop's history. It never fails the request it belongs to."""
    try:
        with session() as s:
            s.add(Event(id=storage.new_id(), kind=kind, what=what, tile_id=tile_id,
                        image_url=image_url, details=json.dumps(details or {})))
            s.commit()
    except Exception:
        log.exception("could not write the history entry")


@app.get("/api/shop/history")
def shop_history(limit: int = 100, x_shop_key: str | None = Header(None)):
    """What the shop changed: its tiles, newest first (the shop's own history)."""
    _require_shop(x_shop_key)
    with session() as s:
        rows = s.exec(select(Event).order_by(Event.at.desc(), Event.id.desc())
                      .limit(max(1, min(limit, 500)))).all()
    out = []
    for r in rows:
        try:
            details = json.loads(r.details or "{}")
        except ValueError:
            details = {}
        # SQLite keeps no time zone: the times are UTC.
        at = r.at if r.at.tzinfo else r.at.replace(tzinfo=timezone.utc)
        out.append({"id": r.id, "at": at.isoformat(), "kind": r.kind, "what": r.what,
                    "tile_id": r.tile_id, "image_url": r.image_url, "details": details})
    return out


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
        label_map = labeler.label(img)
        log.info("labels %s via %s in %.2fs", room_id, labeler.name, time.perf_counter() - t)
        # MoGe points are only consistent with MoGe's own focal length.
        # SAM embeds this in-memory photo; later clicks on the room (read back from the
        # saved JPEG) reuse that embedding, as clicks always did for their first image.
        result = scan.scan_room(img, label_map, geo, geo.focal_px, objects.get_refiner(room_id))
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
    return _selection_block(mask_id, mask, segmenter, plane, room.focal_px)


def _selection_block(mask_id: str, mask: np.ndarray, segmenter: str, plane: geometry.Plane,
                     focal_px: float) -> dict:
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
    if not mask.any():
        raise HTTPException(422, f"{surf.label} has no visible area")
    mask_id = _save_mask(room_id, mask, {"origin": "scan", "surface_id": surface_id, "surface": surf.kind})
    return _selection_block(mask_id, mask, get_segmenter().name, surf.plane, room.focal_px)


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


@lru_cache(maxsize=16)
def _texture(marble_id: str, layout: str, grout_mm: float, grout_color: str):
    with session() as s:
        m = s.get(Marble, marble_id)
    if not m:
        raise HTTPException(404, "marble not found")
    img = storage.load_image("marbles", m.image)
    rgb = tuple(int(grout_color[i : i + 2], 16) for i in (1, 3, 5))
    return build_texture(img, m.width_mm, m.height_mm, layout, grout_mm, rgb[::-1]), m.finish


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
    added, cut = np.zeros_like(final), np.zeros_like(final)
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
    return _Edits(root.get("origin", "unknown"), start, loops, added & final, cut & ~final)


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


def _corners(room_scan, shape) -> dict[str, list[dict]]:
    """Where two arms of the same worktop meet, per worktop.

    An inside corner (the material wraps around it) gets a dark crease, an
    outside corner a lit one. The two faces' planes and the top's meet in one
    point; the corner is only a corner if it falls on the arms themselves.
    """
    h, w = shape
    cx, cy = w / 2, h / 2
    arms: dict[str, list] = {}
    for s in room_scan.surfaces:
        if s.kind == "counter_edge" and s.edge:
            arms.setdefault(s.id.rsplit("-edge", 1)[0], []).append(s)
    out: dict[str, list[dict]] = {}
    for top_id, group in arms.items():
        top = next((s for s in room_scan.surfaces if s.id == top_id), None)
        top_alpha = top.alpha >= 0.5 if top is not None else None
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                corner = slab_edge.corner_between(
                    (a.edge["face_normal"], a.edge["face_distance"]),
                    (b.edge["face_normal"], b.edge["face_distance"]),
                    a.edge["top_normal"], a.edge["top_distance"],
                    a.edge["focal_px"], cx, cy, top_alpha)
                if corner is None:
                    continue
                x = corner["point"][0]
                # it must fall at the end of both arms, or the faces do not meet
                if not all(_at_the_end(ranges, x) for ranges in
                           (a.edge.get("col_ranges") or [], b.edge.get("col_ranges") or [])):
                    continue
                out.setdefault(top_id, []).append(corner)
    return out


def _at_the_end(ranges, x: float, slack: float = 40.0) -> bool:
    """Whether an image column is at one of the ends of a run of columns.

    Two arms of a worktop meet where one of them ends: the corner is at the end
    of the first arm and at the start (or the end) of the second. The slack
    covers the faces' planes being fitted a few pixels off.
    """
    if not len(ranges):
        return False
    for lo, hi in ranges:
        if min(abs(x - lo), abs(x - hi)) <= slack:
            return True
    return False


def _covered(label_map: np.ndarray | None, shape) -> np.ndarray | None:
    """Pixels the scan calls objects: where a surface still covers them, the user tiled over
    the object ("add"), and its lighting must come from the surface around it."""
    if label_map is None or label_map.shape != tuple(shape):
        return None
    return label_map == labels.OBJECT


def _band_alpha(surf: scan.ScanSurface, thickness_mm: float, photo: np.ndarray,
                label_map: np.ndarray | None) -> np.ndarray | None:
    """A countertop's front face for a slab of this thickness.

    The thickness is the product's, not the room's, so the band is computed when
    the room is composed: the scan keeps the geometry of the seam (the top's
    plane, the face's plane, the gravity and the arm's columns) and the band
    follows from it.

    None for the scans made before the geometry was kept: they keep the band
    they were made with.
    """
    g = surf.edge
    if not g:
        return None
    cols = slab_edge.columns_from_ranges(g.get("col_ranges") or [])
    if not len(cols):
        return None
    h, w = photo.shape[:2]
    band = slab_edge.band_mask(np.array(g["top_normal"], np.float64), g["top_distance"],
                               np.array(g["face_normal"], np.float64), g["face_distance"],
                               cols, (h, w), g["focal_px"], w / 2, h / 2,
                               np.array(g["down"], np.float64), thickness_mm)
    if not band.any():
        return None
    band = band.astype(np.float32)
    if label_map is not None:
        # the objects in front of the worktop keep their own pixels
        band *= 1.0 - coverage.object_alpha(photo, label_map, {labels.OBJECT})
    return band


def _hand_band(room: Room, img: np.ndarray, mask: np.ndarray, top_plane: geometry.Plane,
               thickness_mm: float, f: float) -> list[tuple[np.ndarray, geometry.Plane]]:
    """The slab's face below a countertop the customer drew by hand.

    The selection's front edge (its lowest row per column) is split into
    straight runs - one per arm of an L - and each run gives a vertical face
    plane: the boundary is back-projected onto the top's plane (which is well
    conditioned) and a vertical plane is fitted through it. The depth is no
    help here: a face seen edge-on scatters over centimetres.

    Returns the band's alpha and its plane (for the texture), one per arm.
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
        band = slab_edge.band_mask(top_normal, top_distance, normal, distance, run_cols,
                                   (h, w), f, cx, cy, down, thickness_mm)
        if not band.any():
            continue
        band = band.astype(np.float32)
        # the objects in front of the worktop keep their own pixels
        labels_map = scan.load_labels(room.id)
        if labels_map is not None:
            band *= 1.0 - coverage.object_alpha(img, labels_map, {labels.OBJECT})
        plane = geometry.plane_from_fit(img, band >= 0.5, "wall", f, normal, distance,
                                        down=down, min_edge_px=geometry.MIN_EDGE_QUAD_PX)
        if plane is None:
            continue
        out.append((band, plane))
    return out


@app.post("/api/render")
def render(body: RenderIn):
    room = _get_room(body.room_id)
    img = storage.load_image("rooms", room.image)
    mask, plane = _mask_and_plane(room, body.mask_id, body.quad, body.quad_width_mm, body.quad_height_mm)
    texture, marble_finish = _texture(body.marble_id, body.layout, body.grout_mm, body.grout_color.lower())

    t = time.perf_counter()
    # The selection's edge softened like render_surface does, then its straight runs straightened.
    room_labels = scan.load_labels(body.room_id)
    alpha = straighten.straighten_alpha(cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 0.8), img,
                                        _photo_lines(room.image), _not_this_surface(room_labels, "floor"))
    out = render_surface(img, alpha, plane, texture, body.finish or marble_finish, body.rotation_deg,
                         shading=intrinsic.load_shading(body.room_id), grout_mm=body.grout_mm,
                         shading_key=intrinsic.shading_key(body.room_id),
                         covered=_covered(room_labels, mask.shape))
    # A countertop drawn by hand gets its slab's face too, as the automatic scan
    # gives it: the front edge, the face below it and the light on it.
    if body.surface == "countertop" and config.slab_edge_enabled():
        with session() as s:
            marble = s.get(Marble, body.marble_id)
        thickness = marble.thickness_mm if marble is not None else DEFAULT_THICKNESS_MM
        geo = _load_geometry(room.id)
        focal = geo.focal_px if geo is not None else room.focal_px
        for band, band_plane in _hand_band(room, img, mask, plane, thickness, focal):
            offset = slab_edge.transfer(plane, (0.0, 0.0), band_plane)
            out = render_surface(out, band, band_plane, texture, body.finish or marble_finish,
                                 body.rotation_deg, offset,
                                 shading=intrinsic.load_shading(body.room_id), grout_mm=body.grout_mm,
                                 shading_key=intrinsic.shading_key(body.room_id),
                                 covered=_covered(room_labels, mask.shape),
                                 shading_gain=config.EDGE_BAND_TONE)
            scale = local_scale(band_plane)
            out = edge_lighting(out, band, np.full(band.shape, scale, np.float32),
                                profile=config.EDGE_PROFILE, shadow_allowed=None,
                                overhang_mm=marble.overhang_mm if marble is not None else DEFAULT_OVERHANG_MM)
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


class ComposeIn(BaseModel):
    layers: list[ComposeLayer] = Field(min_length=1, max_length=3)


def _ok_scan(room_id: str) -> scan.RoomScan:
    room_scan = scan.load_scan(room_id)
    if room_scan is None or room_scan.status != "ok":
        raise HTTPException(409, "this room has no automatic scan")
    return room_scan


@app.post("/api/rooms/{room_id}/compose")
def compose(room_id: str, body: ComposeIn):
    """Render several scanned surfaces (each layer: one product and look) into one image."""
    room = _get_room(room_id)
    room_scan = _ok_scan(room_id)
    by_id = {s.id: s for s in room_scan.surfaces}

    jobs = []  # (layer index, surface)
    seen: set[str] = set()
    thickness = {}  # layer index: the slab's thickness in mm
    overhang = {}  # layer index: how far the slab reaches over its base, in mm
    for i, layer in enumerate(body.layers):
        with session() as s:
            m = s.get(Marble, layer.marble_id)
        if not m:
            raise HTTPException(404, "marble not found")
        allowed = set(m.surfaces.split(","))
        thickness[i] = m.thickness_mm
        overhang[i] = m.overhang_mm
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
    jobs.sort(key=lambda job: _RENDER_ORDER[job[1].kind])  # stable: floor, walls, countertops

    out = storage.load_image("rooms", room.image)
    photo = out.copy()
    lines = _photo_lines(room.image)
    shading, shading_key = intrinsic.load_shading(room_id), intrinsic.shading_key(room_id)
    covered = _covered(room_scan.labels, out.shape[:2])
    t0 = time.perf_counter()
    spent = [0.0] * len(body.layers)
    tiled = np.zeros(out.shape[:2], bool)  # where a surface is already laid
    corners = _corners(room_scan, out.shape[:2]) if config.slab_edge_enabled() else {}
    for i, surf in jobs:
        layer = body.layers[i]
        t = time.perf_counter()
        # A slab's front face is the slab's thickness: the band is computed here,
        # for the product in hand (the scan kept the geometry of the seam).
        alpha = surf.alpha
        if surf.kind == "counter_edge":
            band = _band_alpha(surf, thickness.get(i, DEFAULT_THICKNESS_MM), photo, room_scan.labels)
            if band is not None:
                alpha = band
        alpha = straighten.straighten_alpha(alpha, photo, lines,
                                            _not_this_surface(room_scan.labels, surf.kind))
        # A slab's front face is a shade darker than the top it belongs to (otherwise
        # every surface is lit to its own median and the edge does not read).
        top = by_id.get(surf.id.rsplit("-edge", 1)[0]) if surf.kind == "counter_edge" else None
        _, gain = edge_light_params(surf.kind, top.alpha if top is not None else None)
        for marble_id, part in _parts(surf, alpha, layer.marble_id):
            texture, marble_finish = _texture(marble_id, layer.layout, layer.grout_mm, layer.grout_color.lower())
            out = render_surface(out, part, surf.plane, texture, layer.finish or marble_finish,
                                 layer.rotation_deg, surf.offset_mm, shading=shading, grout_mm=layer.grout_mm,
                                 shading_key=shading_key, covered=covered, shading_gain=gain)
        if surf.kind == "counter_edge":
            # the corner's light, the hairline under the slab and the shadow it
            # casts on the base below
            out = apply_edge_lighting(out, surf, alpha, tiled,
                                      corners=corners.get(surf.id.rsplit("-edge", 1)[0]),
                                      overhang_mm=overhang.get(i, DEFAULT_OVERHANG_MM))
        tiled |= alpha >= 0.5
        spent[i] += time.perf_counter() - t
    log.info("compose %s in %.2fs (%s)", room_id, time.perf_counter() - t0,
             ", ".join(f"layer {i + 1}: {s:.2f}s" for i, s in enumerate(spent)))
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
def set_splits(room_id: str, surface_id: str, body: SplitsIn):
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
            with session() as s:
                m = s.get(Marble, marble_id)
            if not m:
                raise HTTPException(404, "marble not found")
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


_SURFACE_NAMES = {"floor": ("floor", "Floor"), "wall": ("wall", "Wall"), "countertop": ("counter", "Countertop")}


@app.post("/api/rooms/{room_id}/scan/surfaces")
def add_scan_surface(room_id: str, body: ScanSurfaceIn):
    """Add a hand-selected surface to the room scan, or replace one of the same kind.

    Works without an automatic scan too: the scan then holds just the hand-added surfaces."""
    room = _get_room(room_id)
    mask, plane = _mask_and_plane(room, body.mask_id, body.quad, body.quad_width_mm, body.quad_height_mm)
    edits = _edits(room, body.mask_id, mask)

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
            # What the user circled back in with "add" is theirs, whatever the labels say.
            cut[edits.added] = 0.0
            alpha *= 1.0 - cut

        if index is not None:
            old = surfaces[index]
            sid = old.id
            # The split lines are photo coordinates: they still cut the corrected surface.
            surfaces[index] = scan.ScanSurface(old.id, old.kind, old.label, plane, (0.0, 0.0), alpha,
                                               old.splits, old.parts)
            if old.kind == "countertop":
                # The scanned front edges were fitted to the old top; they no longer match.
                surfaces[:] = [x for x in surfaces if not x.id.startswith(f"{old.id}-edge")]
        else:
            if body.kind == "floor":
                sid, label = "floor", "Floor"
            else:
                taken = {s.id for s in surfaces}
                n = 1
                while f"{prefix}-{n}" in taken:
                    n += 1
                sid, label = f"{prefix}-{n}", f"{name} {n}"
            surfaces.append(scan.ScanSurface(sid, body.kind, label, plane, (0.0, 0.0), alpha))
            surfaces.sort(key=lambda s: _RENDER_ORDER[s.kind])  # stable: keeps the scan's order per kind
        scan.save_scan(room_id, room_scan)
    training.log_fix(room_id, room.image, body.kind, sid, sid if index is not None else None,
                     mask, body.quad, plane.width_mm, plane.height_mm,
                     origin=edits.origin, start=edits.start, loops=edits.loops, added=edits.added, cut=edits.cut)
    log.info("scan %s: %s %s by hand", room_id, "replaced" if index is not None else "added", sid)
    return scan.scan_block(room_scan)


@app.get("/api/health")
def health():
    return {"ok": True}


app.mount("/files", StaticFiles(directory=storage.root()), name="files")

_frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _frontend.is_dir():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
