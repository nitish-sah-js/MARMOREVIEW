"""The product: its fields, its limits, and the endpoints that manage it.

This module owns the catalogues. There is no public catalogue any more: a
product belongs to its seller (or to the admin, for the rows that existed
before the sellers did), and only its owner and the admin may see it - the
metadata and the photo alike.

Every endpoint here takes an id from the client and re-checks the owner
(`app/auth.py`). An id that is not yours answers 404, not 403, so an id cannot
be probed for existence.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Literal, get_args

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import select

from . import auth, seller_training, storage
from .models import Event, Marble, SavedTile, User, session
from .pipeline.texture import build_texture

log = logging.getLogger("marble.catalogue")

router = APIRouter()

Finish = Literal["polished", "honed", "matte"]
Surface = Literal["floor", "wall", "countertop"]
EdgeProfile = Literal["square", "eased", "bevel", "half_bullnose", "full_bullnose"]
# (the same profiles as `slab_edge.PROFILES`, which draws them)
EDGE_PROFILES = get_args(EdgeProfile)

# The slab's edge: how thick a slab is, how far it reaches over its base, and
# how its corner is finished. The thickness is what the render draws the front
# face with; the overhang moves the slab's front out beyond the photo's own edge
# (`config.EDGE_REFERENCE_OVERHANG_MM` is the photo's) and deepens the shadow under it.
THICKNESS_MM = (12.0, 100.0)
OVERHANG_MM = (0.0, 40.0)
DEFAULT_THICKNESS_MM = 20.0
DEFAULT_OVERHANG_MM = 20.0
DEFAULT_EDGE_PROFILE = "square"
# Below this the photo has fewer pixels than millimetres: the tile cannot show
# its pattern, and the seller is told so.
MIN_SOURCE_PX_PER_MM = 1.0

_SURFACES = ("floor", "wall", "countertop")


# ------------------------------------------------------------------ helpers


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
    if profile not in EDGE_PROFILES:
        raise HTTPException(422, "edge_profile must be one of " + ", ".join(EDGE_PROFILES))
    return thickness, overhang, profile


def _source_px_per_mm(image, width_mm: float, height_mm: float) -> float:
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
        "owner_id": m.owner_id,
        "id": m.id, "name": m.name, "width_mm": m.width_mm, "height_mm": m.height_mm,
        "finish": m.finish, "image_url": storage.url("marbles", m.image),
        "thickness_mm": m.thickness_mm, "overhang_mm": m.overhang_mm,
        "edge_profile": m.edge_profile, "source_px_per_mm": m.source_px_per_mm,
    }


def _saved_tile_out(t: SavedTile) -> dict:
    return {
        "id": t.id, "owner_id": t.owner_id, "name": t.name, "width_mm": t.width_mm,
        "height_mm": t.height_mm, "finish": t.finish,
        "surfaces": [s for s in t.surfaces.split(",") if s],
        "image_url": storage.url("tiles", t.image),
        "thickness_mm": t.thickness_mm, "overhang_mm": t.overhang_mm,
        "edge_profile": t.edge_profile,
    }


def _attributes(m: Marble) -> dict:
    """What the seller declared about a product - the corpus's labels."""
    return {"name": m.name, "width_mm": m.width_mm, "height_mm": m.height_mm,
            "finish": m.finish, "surfaces": m.surfaces, "thickness_mm": m.thickness_mm,
            "overhang_mm": m.overhang_mm, "edge_profile": m.edge_profile,
            "source_px_per_mm": m.source_px_per_mm}


def _log_event(kind: str, what: str, *, owner_id: str | None = None,
               tile_id: str | None = None, image_url: str | None = None,
               details: dict | None = None) -> None:
    """A line of the history. It never fails the request it belongs to."""
    try:
        with session() as s:
            s.add(Event(id=storage.new_id(), kind=kind, what=what, tile_id=tile_id,
                        image_url=image_url, details=json.dumps(details or {}),
                        owner_id=owner_id))
            s.commit()
    except Exception:
        log.exception("could not write the history entry")


def _customer_session(request: Request, response: Response) -> str:
    """The customer's session id, making one if the customer has none."""
    sess = auth.customer_session(request)
    if sess is not None:
        return sess.id
    token = auth.create_session(None, "customer", request.headers.get("user-agent", ""))
    auth.set_customer_cookie(request, response, token)
    return auth.session_id(token) or ""


def _own_marble(user: User, marble_id: str) -> Marble:
    """The product, if the signed-in caller owns it (or is the admin)."""
    return auth.owned_marble(user, marble_id, None)


def _own_tile(user: User, tile_id: str) -> SavedTile:
    """The saved tile, if the signed-in caller owns it (or is the admin)."""
    return auth.owned_tile(user, tile_id)


@lru_cache(maxsize=16)
def _texture(marble_id: str, layout: str, grout_mm: float, grout_color: str):
    """The product's texture: the photo, tiled at its real size."""
    with session() as s:
        m = s.get(Marble, marble_id)
    if not m:
        raise HTTPException(404, "marble not found")
    img = storage.load_image("marbles", m.image)
    rgb = tuple(int(grout_color[i: i + 2], 16) for i in (1, 3, 5))
    return build_texture(img, m.width_mm, m.height_mm, layout, grout_mm, rgb[::-1]), m.finish


def _texture_cache_clear() -> None:
    """The texture cache is global (it is keyed by the product), so a change
    anywhere clears it."""
    _texture.cache_clear()


# ------------------------------------------------------------------ the products


@router.get("/api/marbles")
def list_marbles(request: Request, user: User | None = Depends(auth.current_user)):
    """The products the caller may use.

    A seller (or the admin) sees their own catalogue; an anonymous customer
    sees the tiles they uploaded themselves. There is no public catalogue.
    """
    if user is not None:
        q = select(Marble).where(Marble.owner_id == user.id).order_by(Marble.created_at.desc())
    else:
        sid = auth.customer_session_id(request)
        if sid is None:
            return []
        q = (select(Marble)
             .where(Marble.source == "customer", Marble.session_id == sid)
             .order_by(Marble.created_at.desc()))
    with session() as s:
        rows = s.exec(q).all()
    return [_marble_out(m) for m in rows]


@router.post("/api/marbles")
async def create_marble(
    request: Request,
    response: Response,
    image: UploadFile = File(...),
    name: str = Form(...),
    width_mm: float = Form(..., gt=0, le=5000),
    height_mm: float = Form(..., gt=0, le=5000),
    finish: Finish = Form("polished"),
    surfaces: str = Form("floor,wall,countertop"),
    thickness_mm: float | None = Form(None),
    overhang_mm: float | None = Form(None),
    edge_profile: str | None = Form(None),
    user: User | None = Depends(auth.current_user),
):
    """Add a product.

    A signed-in seller adds a product to their own catalogue. An anonymous
    customer adds a tile of their own, kept to their own session.
    """
    surface_list = _parse_surfaces(surfaces)
    thickness, overhang, profile = _edge_details(thickness_mm, overhang_mm, edge_profile)
    try:
        img = storage.decode_image(await image.read(), storage.MAX_MARBLE_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    mid = storage.new_id()
    fname = f"{mid}.jpg"
    storage.save_image("marbles", fname, img, quality=95)
    source, owner_id, session_id = "seller", None, None
    if user is not None:
        owner_id = user.id
    else:
        source = "customer"
        session_id = _customer_session(request, response)
    marble = Marble(id=mid, name=name.strip() or "Marble", width_mm=width_mm,
                    height_mm=height_mm, finish=finish, image=fname,
                    surfaces=",".join(surface_list), source=source,
                    session_id=session_id, owner_id=owner_id,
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
    if owner_id:
        seller_training.log_upload(owner_id, marble.id, fname, _attributes(marble))
        _log_event("product_added", f'Added "{marble.name}" to the catalog',
                   owner_id=owner_id, image_url=storage.url("marbles", marble.image))
    return _marble_out(marble)


@router.get("/api/marbles/{marble_id}")
def get_marble(marble_id: str, request: Request,
               user: User | None = Depends(auth.current_user)):
    """One product, if the caller may see it."""
    m = auth.owned_marble(user, marble_id, auth.customer_session_id(request))
    return _marble_out(m)


class MarbleIn(BaseModel):
    """What may be changed about a product."""

    name: str | None = None
    width_mm: float | None = Field(default=None, gt=0, le=5000)
    height_mm: float | None = Field(default=None, gt=0, le=5000)
    finish: Finish | None = None
    surfaces: str | None = None
    thickness_mm: float | None = None
    overhang_mm: float | None = None
    edge_profile: EdgeProfile | None = None


@router.put("/api/marbles/{marble_id}")
def update_marble(marble_id: str, body: MarbleIn,
                  user: User = Depends(auth.require_user)):
    """Change a product of the caller's own (the admin may change any)."""
    m = _own_marble(user, marble_id)
    with session() as s:
        m = s.get(Marble, marble_id)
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
    _texture_cache_clear()
    if changed:
        _log_event("product_edited", f'Changed "{m.name}" in the catalog',
                   owner_id=user.id, image_url=storage.url("marbles", m.image),
                   details={"changed": changed})
        # the corpus belongs to the product: the labels go to its owner
        seller_training.log_edit(m.owner_id or "", "product", m.id, changed, _attributes(m))
    return _marble_out(m)


@router.post("/api/marbles/{marble_id}/photo")
async def replace_marble_photo(marble_id: str, image: UploadFile = File(...),
                                user: User = Depends(auth.require_user)):
    """A better photo for a product of the caller's own (the old one goes)."""
    m = _own_marble(user, marble_id)
    try:
        img = storage.decode_image(await image.read(), storage.MAX_MARBLE_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    old = m.image
    fname = f"{storage.new_id()}.jpg"
    storage.save_image("marbles", fname, img, quality=95)
    with session() as s:
        m = s.get(Marble, marble_id)
        m.image = fname
        s.add(m)
        s.commit()
        s.refresh(m)
    storage.delete_file("marbles", old)
    _texture_cache_clear()
    _log_event("product_photo", f'New photo for "{m.name}" in the catalog',
               owner_id=user.id, image_url=storage.url("marbles", m.image))
    # the corpus belongs to the product: the revisions go to its owner
    seller_training.log_revision(m.owner_id or "", m.id, fname, _attributes(m))
    return _marble_out(m)


@router.delete("/api/marbles/{marble_id}")
def delete_marble(marble_id: str, user: User = Depends(auth.require_user)):
    """Remove a product of the caller's own (the admin may remove any)."""
    m = _own_marble(user, marble_id)
    with session() as s:
        row = s.get(Marble, marble_id)
        s.delete(row)
        s.commit()
    storage.delete_file("marbles", m.image)
    _texture_cache_clear()
    _log_event("product_deleted", f'Deleted "{m.name}" from the catalog', owner_id=user.id)
    return {"ok": True}


# ------------------------------------------------------------------ the seller's own library
#
# The tiles a seller keeps for themselves: the photo and the details, ready to
# be put in their catalogue (in another size, with another edge). Nobody but
# the seller and the admin sees this list.


@router.get("/api/seller/tiles")
def list_saved_tiles(user: User = Depends(auth.require_user)):
    """The caller's own tile library."""
    with session() as s:
        rows = s.exec(select(SavedTile).where(SavedTile.owner_id == user.id)
                       .order_by(SavedTile.created_at.desc())).all()
    return [_saved_tile_out(t) for t in rows]


@router.post("/api/seller/tiles")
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
    user: User = Depends(auth.require_user),
):
    """Keep a tile in the caller's own library: its photo and its details."""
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
                     thickness_mm=thickness, overhang_mm=overhang, edge_profile=profile,
                     owner_id=user.id)
    with session() as s:
        s.add(tile)
        s.commit()
        s.refresh(tile)
    _log_event("tile_saved", f'Saved the tile "{tile.name}"', owner_id=user.id,
               tile_id=tile.id, image_url=storage.url("tiles", tile.image))
    seller_training.log_tile(user.id, tile.id, tile.image,
                             {"name": tile.name, "width_mm": tile.width_mm,
                              "height_mm": tile.height_mm, "finish": tile.finish,
                              "surfaces": tile.surfaces,
                              "source_px_per_mm": _source_px_per_mm(img, tile.width_mm, tile.height_mm)})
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


@router.get("/api/seller/tiles/{tile_id}")
def get_saved_tile(tile_id: str, user: User = Depends(auth.require_user)):
    """One tile of the caller's own library."""
    return _saved_tile_out(_own_tile(user, tile_id))


@router.put("/api/seller/tiles/{tile_id}")
def update_saved_tile(tile_id: str, body: SavedTileIn,
                      user: User = Depends(auth.require_user)):
    """Change a tile of the caller's own library."""
    t = _own_tile(user, tile_id)
    with session() as s:
        t = s.get(SavedTile, tile_id)
        changed = []
        if body.name is not None and body.name.strip() and body.name.strip() != t.name:
            t.name = body.name.strip()
            changed.append("name")
        if body.width_mm is not None and body.width_mm != t.width_mm:
            t.width_mm = body.width_mm
            changed.append("width")
        if body.height_mm is not None and body.height_mm != t.height_mm:
            t.height_mm = body.height_mm
            changed.append("height")
        if body.finish is not None and body.finish != t.finish:
            t.finish = body.finish
            changed.append("finish")
        if body.surfaces is not None:
            surfaces = ",".join(_parse_surfaces(body.surfaces))
            if surfaces != t.surfaces:
                t.surfaces = surfaces
                changed.append("surfaces")
        if body.thickness_mm is not None or body.overhang_mm is not None or body.edge_profile is not None:
            thickness, overhang, profile = _edge_details(
                body.thickness_mm if body.thickness_mm is not None else t.thickness_mm,
                body.overhang_mm if body.overhang_mm is not None else t.overhang_mm,
                body.edge_profile if body.edge_profile is not None else t.edge_profile)
            if thickness != t.thickness_mm:
                t.thickness_mm = thickness
                changed.append("thickness")
            if overhang != t.overhang_mm:
                t.overhang_mm = overhang
                changed.append("overhang")
            if profile != t.edge_profile:
                t.edge_profile = profile
                changed.append("edge")
        s.add(t)
        s.commit()
        s.refresh(t)
    if changed:
        _log_event("tile_edited", f'Changed the tile "{t.name}" ({", ".join(changed)})',
                   owner_id=user.id, tile_id=t.id, image_url=storage.url("tiles", t.image),
                   details={"changed": changed})
    return _saved_tile_out(t)


@router.post("/api/seller/tiles/{tile_id}/photo")
async def replace_saved_tile_photo(tile_id: str, image: UploadFile = File(...),
                                   user: User = Depends(auth.require_user)):
    """A better photo for a tile of the caller's own library (the old one goes)."""
    t = _own_tile(user, tile_id)
    try:
        img = storage.decode_image(await image.read(), storage.MAX_MARBLE_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))
    old = t.image
    fname = f"{storage.new_id()}.jpg"
    storage.save_image("tiles", fname, img, quality=95)
    with session() as s:
        t = s.get(SavedTile, tile_id)
        t.image = fname
        s.add(t)
        s.commit()
        s.refresh(t)
    storage.delete_file("tiles", old)
    _log_event("tile_photo", f'New photo for the tile "{t.name}"', owner_id=user.id,
               tile_id=t.id, image_url=storage.url("tiles", t.image))
    return _saved_tile_out(t)


@router.delete("/api/seller/tiles/{tile_id}")
def delete_saved_tile(tile_id: str, user: User = Depends(auth.require_user)):
    """Forget a tile of the caller's own library (its photo goes with it)."""
    t = _own_tile(user, tile_id)
    with session() as s:
        row = s.get(SavedTile, tile_id)
        s.delete(row)
        s.commit()
    storage.delete_file("tiles", t.image)
    _log_event("tile_forgotten", f'Forgot the tile "{t.name}"', owner_id=user.id, tile_id=t.id)
    return {"ok": True}


@router.post("/api/seller/tiles/{tile_id}/publish")
def publish_saved_tile(tile_id: str, body: SavedTileIn | None = None,
                       user: User = Depends(auth.require_user)):
    """Put a tile of the caller's own library into their catalogue.

    The photo is copied, so the catalogue entry and the saved tile stay apart:
    deleting one keeps the other. What the catalogue entry gets may differ from
    the saved tile (the same slab in another size)."""
    t = _own_tile(user, tile_id)
    body = body or SavedTileIn()
    try:
        photo = storage.get_bytes("tiles", t.image)
    except FileNotFoundError:
        raise HTTPException(410, "the tile's photo is gone")
    mid = storage.new_id()
    fname = f"{mid}.jpg"
    storage.put_bytes("marbles", fname, photo)
    marble = Marble(
        id=mid,
        name=(body.name if body.name is not None else t.name).strip() or "Marble",
        width_mm=body.width_mm if body.width_mm is not None else t.width_mm,
        height_mm=body.height_mm if body.height_mm is not None else t.height_mm,
        finish=body.finish or t.finish,
        image=fname,
        surfaces=",".join(_parse_surfaces(body.surfaces)) if body.surfaces else t.surfaces,
        source="seller",
        owner_id=t.owner_id,
        thickness_mm=body.thickness_mm if body.thickness_mm is not None else t.thickness_mm,
        overhang_mm=body.overhang_mm if body.overhang_mm is not None else t.overhang_mm,
        edge_profile=body.edge_profile or t.edge_profile,
        source_px_per_mm=_source_px_per_mm(
            storage.load_image("tiles", t.image),
            body.width_mm if body.width_mm is not None else t.width_mm,
            body.height_mm if body.height_mm is not None else t.height_mm),
    )
    with session() as s:
        s.add(marble)
        s.commit()
        s.refresh(marble)
    _texture_cache_clear()
    _log_event("tile_published", f'Published "{marble.name}" to the catalog', owner_id=user.id,
               tile_id=tile_id, image_url=storage.url("marbles", marble.image),
               details={"marble_id": marble.id, "width_mm": marble.width_mm,
                        "height_mm": marble.height_mm})
    seller_training.log_upload(marble.owner_id, marble.id, fname, _attributes(marble))
    return _marble_out(marble)


# ------------------------------------------------------------------ the history


@router.get("/api/seller/history")
def seller_history(limit: int = 100, user: User = Depends(auth.require_user)):
    """What the caller changed on their own photos (newest first)."""
    with session() as s:
        rows = s.exec(select(Event).where(Event.owner_id == user.id)
                      .order_by(Event.at.desc(), Event.id.desc())
                      .limit(max(1, min(limit, 500)))).all()
    return [_event_out(r) for r in rows]


@router.delete("/api/seller/history/{event_id}")
def delete_history_entry(event_id: str, user: User = Depends(auth.require_user)):
    """Remove a line of the caller's own history (the admin may remove any). Only the
    line: the photo it was about, and the training corpus, are not touched."""
    with session() as s:
        row = s.get(Event, event_id)
        # 404, not 403: the answer must not confirm that somebody else's line is there
        if row is None or (row.owner_id != user.id and user.role != "admin"):
            raise HTTPException(404, "history entry not found")
        s.delete(row)
        s.commit()
    return {"ok": True}


def _event_out(r: Event) -> dict:
    try:
        details = json.loads(r.details or "{}")
    except ValueError:
        details = {}
    # SQLite keeps no time zone: the times are UTC.
    at = r.at if r.at.tzinfo else r.at.replace(tzinfo=timezone.utc)
    return {"id": r.id, "at": at.isoformat(), "kind": r.kind, "what": r.what,
            "tile_id": r.tile_id, "image_url": r.image_url, "details": details,
            "owner_id": r.owner_id}


# ------------------------------------------------------------------ the admin


def _seller_ids() -> dict[str, str]:
    """The sellers: id -> "name (email)"."""
    with session() as s:
        rows = s.exec(select(User).where(User.role == "seller").order_by(User.created_at)).all()
    return {u.id: (u.shop_name or u.display_name or u.email) for u in rows}


@router.get("/api/admin/sellers")
def admin_sellers(user: User = Depends(auth.require_admin)):
    """Every seller, with what they have uploaded."""
    with session() as s:
        sellers = s.exec(select(User).order_by(User.created_at)).all()
        products = s.exec(select(Marble)).all()
        tiles = s.exec(select(SavedTile)).all()
    counts: dict[str, int] = {}
    tile_counts: dict[str, int] = {}
    for m in products:
        if m.owner_id:
            counts[m.owner_id] = counts.get(m.owner_id, 0) + 1
    for t in tiles:
        if t.owner_id:
            tile_counts[t.owner_id] = tile_counts.get(t.owner_id, 0) + 1
    out = []
    for u in sellers:
        out.append({
            "id": u.id, "email": u.email, "role": u.role, "display_name": u.display_name,
            "shop_name": u.shop_name, "is_active": u.is_active,
            "created_at": u.created_at.isoformat(),
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "products": counts.get(u.id, 0), "tiles": tile_counts.get(u.id, 0),
        })
    return out


class SellerIn(BaseModel):
    """What the admin may change about a seller."""

    role: Literal["admin", "seller"] | None = None
    is_active: bool | None = None
    display_name: str | None = Field(default=None, max_length=120)
    shop_name: str | None = Field(default=None, max_length=120)


@router.patch("/api/admin/sellers/{seller_id}")
def admin_update_seller(seller_id: str, body: SellerIn,
                         admin: User = Depends(auth.require_admin)):
    """Change a seller: their role, whether they are active, their name."""
    with session() as s:
        u = s.get(User, seller_id)
        if u is None:
            raise HTTPException(404, "no such account")
        if body.role is not None:
            u.role = body.role
        if body.is_active is not None:
            u.is_active = body.is_active
        if body.display_name is not None:
            u.display_name = body.display_name.strip()
        if body.shop_name is not None:
            u.shop_name = body.shop_name.strip()
        s.add(u)
        s.commit()
        s.refresh(u)
    if body.is_active is False:
        # a deactivated account keeps its catalogue, but cannot sign in
        auth.revoke_user_sessions(seller_id)
    return {"id": u.id, "email": u.email, "role": u.role, "display_name": u.display_name,
            "shop_name": u.shop_name, "is_active": u.is_active}


class ResetPasswordIn(BaseModel):
    """A new password for a seller (the admin sets it)."""

    password: str = Field(min_length=1, max_length=300)


@router.post("/api/admin/sellers/{seller_id}/reset-password")
def admin_reset_password(seller_id: str, body: ResetPasswordIn,
                         admin: User = Depends(auth.require_admin)):
    """Set a new password for a seller. Every session of that account ends."""
    problem = auth.password_problem(body.password)
    if problem:
        raise HTTPException(422, problem)
    with session() as s:
        u = s.get(User, seller_id)
        if u is None:
            raise HTTPException(404, "no such account")
        u.password_hash = auth.hash_password(body.password)
        s.add(u)
        s.commit()
    auth.revoke_user_sessions(seller_id)
    return {"ok": True}


@router.get("/api/admin/marbles")
def admin_marbles(seller_id: str | None = None, limit: int = 500,
                  admin: User = Depends(auth.require_admin)):
    """Every seller's products (the admin's own view of all the catalogues)."""
    q = select(Marble).order_by(Marble.created_at.desc())
    if seller_id:
        q = q.where(Marble.owner_id == seller_id)
    q = q.limit(max(1, min(limit, 2000)))
    with session() as s:
        rows = s.exec(q).all()
    names = _seller_ids()
    out = []
    for m in rows:
        item = _marble_out(m)
        item["seller"] = names.get(m.owner_id or "", "")
        out.append(item)
    return out


@router.get("/api/admin/tiles")
def admin_tiles(seller_id: str | None = None, limit: int = 500,
                 admin: User = Depends(auth.require_admin)):
    """Every seller's own library - the saved photos, which only the admin sees."""
    q = select(SavedTile).order_by(SavedTile.created_at.desc())
    if seller_id:
        q = q.where(SavedTile.owner_id == seller_id)
    q = q.limit(max(1, min(limit, 2000)))
    with session() as s:
        rows = s.exec(q).all()
    names = _seller_ids()
    out = []
    for t in rows:
        item = _saved_tile_out(t)
        item["seller"] = names.get(t.owner_id or "", "")
        out.append(item)
    return out


@router.get("/api/admin/history")
def admin_history(seller_id: str | None = None, limit: int = 200,
                  admin: User = Depends(auth.require_admin)):
    """Every seller's edits (newest first)."""
    q = select(Event).order_by(Event.at.desc(), Event.id.desc())
    if seller_id:
        q = q.where(Event.owner_id == seller_id)
    q = q.limit(max(1, min(limit, 1000)))
    with session() as s:
        rows = s.exec(q).all()
    names = _seller_ids()
    out = []
    for r in rows:
        item = _event_out(r)
        item["seller"] = names.get(r.owner_id or "", "")
        out.append(item)
    return out


@router.get("/api/admin/training")
def admin_training(admin: User = Depends(auth.require_admin)):
    """What the training corpus holds: the sellers' uploads, their revisions
    and their edits."""
    return seller_training.summary()
