"""A room shown to a customer: the seller's share link.

A seller (or the admin) looking at a room with their own tiles laid on it makes a
share of it (`POST /api/rooms/{id}/shares`): a random token, of which only the hash is
stored, naming the room and the products laid on it. The link is the room link with
`share=<token>` in it. Whoever opens it (`POST /api/shares/open`) keeps the token in a
cookie of its own (`auth.SHARE_COOKIE`; an <img> of the tray sends no header, but it
sends the cookie), and from then on may compose that room with those products, split
its surfaces with them and fetch their photos.

Nothing else: not the seller's other products, not those products on another room,
not the library, the history or the account. The check is the one every product goes
through (`auth.can_see_marble`); a share only widens what "may see" means, room by room.
A token nobody issued is exactly no token: 404, nothing set.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlmodel import select

from .catalogue import marble_out
from .. import auth, schemas
from ..models import Marble, User, session
from ..pipeline import scan
from ..services import scanning

router = APIRouter()


def _shared_out(m: Marble) -> dict:
    """A product as a share shows it: what the room view needs, not whose it is."""
    return {**marble_out(m), "owner_id": None}


def _products(ids: list[str] | frozenset[str]) -> list[dict]:
    """These products as a share shows them (the ones still there), in the order named."""
    if not ids:
        return []
    with session() as s:
        rows = {m.id: m for m in s.exec(select(Marble).where(Marble.id.in_(list(ids)))).all()}
    return [_shared_out(rows[mid]) for mid in ids if mid in rows]


@router.post("/api/rooms/{room_id}/shares")
def create_share(room_id: str, body: schemas.ShareIn, user: User = Depends(auth.require_user)):
    """Share this room with the products laid on it.

    Every product named must be one the caller may see (else 404, like any product that
    is not theirs), and a seller's: a customer's own upload is not the seller's to hand
    out. The tiles the room's split parts already carry are laid on it too, so the ones
    the caller may see join the share (the customer could not save a split otherwise).
    """
    scanning.find_room(room_id)
    ids = list(dict.fromkeys(body.marble_ids))
    for mid in ids:
        if auth.owned_marble(user, mid, None).source == "customer":
            raise HTTPException(404, "no such product")
    room_scan = scan.load_scan(room_id)
    for surf in room_scan.surfaces if room_scan is not None else []:
        for mid in (surf.parts or {}).values():
            if mid and mid not in ids:
                with session() as s:
                    m = s.get(Marble, mid)
                if m is not None and m.source != "customer" and auth.can_see_marble(user, m, None):
                    ids.append(mid)
    token = auth.create_share(room_id, ids, user.id)
    return {"token": token, "room_id": room_id, "marble_ids": ids}


@router.post("/api/shares/open")
def open_share(body: schemas.OpenShareIn, request: Request, response: Response):
    """Open a share link: keep its token in this browser and answer with its room and
    products. A token nobody issued answers 404 and keeps nothing."""
    share = auth.find_share(body.token)
    if share is None:
        raise HTTPException(404, "no such share")
    auth.hold_share(request, response, body.token)
    return {"room_id": share.room_id, "products": _products(share.marble_ids.split(","))}


@router.get("/api/rooms/{room_id}/shared")
def shared_products(room_id: str, request: Request):
    """The products the shares this browser holds show on this room ([]: none). A reload
    of the room asks this: the link in the address bar may no longer carry the token."""
    scanning.find_room(room_id)
    return _products(sorted(auth.shared_marbles(request, room_id)))
