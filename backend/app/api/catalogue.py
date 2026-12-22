"""The product: its fields, its limits, and the endpoints that manage it.

This module owns the catalogues. There is no public catalogue: a product belongs
to the seller (or the admin) who added it, and only its owner and the admin may
see it - the metadata and the photo alike.

Every endpoint here takes an id from the client and re-checks the owner
(`app/auth.py`). An id that is not yours answers 404, not 403, so an id cannot
be probed for existence.
"""
from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import select

from . import tilescan
from .. import auth, seller_training, storage
from ..models import Marble, User, session
from ..pipeline import tilequad
from ..products import (clear_textures, COLOURS, MAX_COLLECTION_CHARS, DEFAULT_EDGE_PROFILE, DEFAULT_OVERHANG_MM, DEFAULT_THICKNESS_MM,
                       EDGE_PROFILES, EdgeProfile, Finish, MIN_SOURCE_PX_PER_MM, OVERHANG_MM,
                       THICKNESS_MM)

log = logging.getLogger("marble.catalogue")

router = APIRouter()


_SURFACES = ("floor", "wall", "countertop")


# ------------------------------------------------------------------ helpers


def _parse_surfaces(raw: str) -> list[str]:
    """Comma list -> deduplicated surfaces in canonical order; 400 if empty or unknown."""
    parts = {p.strip() for p in raw.split(",") if p.strip()}
    if not parts or not parts <= set(_SURFACES):
        raise HTTPException(400, "surfaces must be a non-empty comma list of floor, wall, countertop")
    return [s for s in _SURFACES if s in parts]


def _colour(raw: str | None) -> str:
    """A colour from the list ("" and nothing are no colour); 400 for another."""
    value = (raw or "").strip().lower()
    if value and value not in COLOURS:
        raise HTTPException(400, f"colour must be one of {', '.join(COLOURS)}")
    return value


def _collection(raw: str | None) -> str:
    """The collection's name, trimmed ("" for none); 400 when it is too long."""
    value = " ".join((raw or "").split())
    if len(value) > MAX_COLLECTION_CHARS:
        raise HTTPException(400, f"the collection's name may have at most {MAX_COLLECTION_CHARS} characters")
    return value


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
    from ..pipeline.texture import crop_to_aspect

    cropped = crop_to_aspect(image, width_mm / max(height_mm, 1e-6))
    return float(cropped.shape[1] / max(width_mm, 1e-6))


def _photo(data: bytes, corners: str | None, aspect: float):
    """The uploaded photo as it will be stored: as sent, or, with `corners`, the tile cut
    out of it and straightened to `aspect` (the photo is read larger first, so the tile
    alone still fills the size a whole photo may have)."""
    try:
        if corners is None:
            return storage.decode_image(data, storage.MAX_MARBLE_SIDE)
        quad = tilescan.read_corners(corners)
        return tilequad.rectify(storage.decode_image(data, tilequad.MAX_SCAN_SIDE), quad, aspect,
                                storage.MAX_MARBLE_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e))


def marble_out(m: Marble) -> dict:
    return {
        "surfaces": [s for s in m.surfaces.split(",") if s], "owner_id": m.owner_id,
        "id": m.id, "name": m.name, "width_mm": m.width_mm, "height_mm": m.height_mm,
        "finish": m.finish, "colour": m.colour, "collection": m.collection,
        "image_url": storage.url("marbles", m.image),
        "thickness_mm": m.thickness_mm, "overhang_mm": m.overhang_mm,
        "edge_profile": m.edge_profile, "source_px_per_mm": m.source_px_per_mm,
    }


def _attributes(m: Marble) -> dict:
    """What the seller declared about a product - the corpus's labels."""
    return {"name": m.name, "width_mm": m.width_mm, "height_mm": m.height_mm,
            "finish": m.finish, "colour": m.colour, "collection": m.collection,
            "surfaces": m.surfaces, "thickness_mm": m.thickness_mm,
            "overhang_mm": m.overhang_mm, "edge_profile": m.edge_profile,
            "source_px_per_mm": m.source_px_per_mm}


def _own_marble(user: User, marble_id: str) -> Marble:
    """The product, if the signed-in caller owns it (or is the admin)."""
    return auth.owned_marble(user, marble_id)


# ------------------------------------------------------------------ the products


@router.get("/api/marbles")
def list_marbles(user: auth.Caller = Depends(auth.require_caller)):
    """The caller's own catalogue: the products they may lay in a room."""
    with session() as s:
        rows = s.exec(select(Marble).where(Marble.owner_id == user.id)
                      .order_by(Marble.created_at.desc())).all()
    return [marble_out(m) for m in rows]


@router.post("/api/marbles")
async def create_marble(
    image: UploadFile = File(...),
    name: str = Form(...),
    width_mm: float = Form(..., gt=0, le=5000),
    height_mm: float = Form(..., gt=0, le=5000),
    finish: Finish = Form("polished"),
    colour: str | None = Form(None),
    collection: str | None = Form(None),
    surfaces: str = Form("floor,wall,countertop"),
    thickness_mm: float | None = Form(None),
    overhang_mm: float | None = Form(None),
    edge_profile: str | None = Form(None),
    corners: str | None = Form(None),
    user: User = Depends(auth.require_user),
):
    """Add a product to the caller's own catalogue."""
    surface_list = _parse_surfaces(surfaces)
    colour, collection = _colour(colour), _collection(collection)
    thickness, overhang, profile = _edge_details(thickness_mm, overhang_mm, edge_profile)
    img = _photo(await image.read(), corners, width_mm / height_mm)
    mid = storage.new_id()
    fname = f"{mid}.jpg"
    storage.save_image("marbles", fname, img, quality=95)
    marble = Marble(id=mid, name=name.strip() or "Marble", width_mm=width_mm,
                    height_mm=height_mm, finish=finish, colour=colour, collection=collection, image=fname,
                    surfaces=",".join(surface_list), owner_id=user.id,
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
    seller_training.log_upload(user.id, marble.id, fname, _attributes(marble))
    return marble_out(marble)


@router.get("/api/marbles/{marble_id}")
def get_marble(marble_id: str, user: User = Depends(auth.require_user)):
    """One product, if the caller may see it."""
    return marble_out(_own_marble(user, marble_id))


class MarbleIn(BaseModel):
    """What may be changed about a product."""

    name: str | None = None
    width_mm: float | None = Field(default=None, gt=0, le=5000)
    height_mm: float | None = Field(default=None, gt=0, le=5000)
    finish: Finish | None = None
    colour: str | None = None  # "" takes it off
    collection: str | None = None  # "" takes it off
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
        if body.colour is not None and _colour(body.colour) != m.colour:
            m.colour = _colour(body.colour)
            changed.append("colour")
        if body.collection is not None and _collection(body.collection) != m.collection:
            m.collection = _collection(body.collection)
            changed.append("collection")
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
    clear_textures()
    if changed:
        # the corpus belongs to the product: the labels go to its owner
        seller_training.log_edit(m.owner_id, "product", m.id, changed, _attributes(m))
    return marble_out(m)


@router.post("/api/marbles/{marble_id}/photo")
async def replace_marble_photo(marble_id: str, image: UploadFile = File(...), corners: str | None = Form(None),
                                user: User = Depends(auth.require_user)):
    """A better photo for a product of the caller's own (the old one goes)."""
    m = _own_marble(user, marble_id)
    img = _photo(await image.read(), corners, m.width_mm / m.height_mm)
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
    clear_textures()
    # the corpus belongs to the product: the revisions go to its owner
    seller_training.log_revision(m.owner_id, m.id, fname, _attributes(m))
    return marble_out(m)


@router.delete("/api/marbles/{marble_id}")
def delete_marble(marble_id: str, user: User = Depends(auth.require_user)):
    """Remove a product of the caller's own (the admin may remove any)."""
    m = _own_marble(user, marble_id)
    with session() as s:
        row = s.get(Marble, marble_id)
        s.delete(row)
        s.commit()
    storage.delete_file("marbles", m.image)
    clear_textures()
    return {"ok": True}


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
    counts: dict[str, int] = {}
    for m in products:
        counts[m.owner_id] = counts.get(m.owner_id, 0) + 1
    out = []
    for u in sellers:
        out.append({
            "id": u.id, "email": u.email, "role": u.role, "display_name": u.display_name,
            "shop_name": u.shop_name, "is_active": u.is_active,
            "created_at": u.created_at.isoformat(),
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "products": counts.get(u.id, 0),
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
        item = marble_out(m)
        item["seller"] = names.get(m.owner_id, "")
        out.append(item)
    return out


@router.get("/api/admin/training")
def admin_training(admin: User = Depends(auth.require_admin)):
    """What the training corpus holds: the sellers' uploads, their revisions
    and their edits."""
    return seller_training.summary()
