"""The files, and the one place that decides who may have one.

The sellers' own photos (`marbles`, `tiles`) are theirs: only the seller and the admin
may fetch them, and whoever holds a room share that names the product (the tray's
thumbnail of a shared room: an <img> sends no header, the share's cookie it does send).
Everything else (a room's photo, its scan, a render, a mask) is
addressed by a random id and stays open, the way the customer's room links already
are. A route that hands out a seller's photo without this check is a leak.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from sqlmodel import select

from .. import auth, storage
from ..models import Marble, SavedTile, session

router = APIRouter()


@router.get("/api/health")
def health():
    return {"ok": True}


# The kinds whose files belong to a seller, and the model that owns them.
_TENANT_FILES = {"marbles": Marble, "tiles": SavedTile}


@router.get("/files/{kind}/{name:path}")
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
        allowed = (auth.can_see_marble(user, row, customer_sid, auth.shared_marbles(request, None))
                   if model is Marble else auth.can_see_tile(user, row))
        if not allowed:
            # 404, not 403: the answer must not confirm that the file is there.
            raise HTTPException(404, "not found")
    return FileResponse(path)
