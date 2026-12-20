"""The QR on the first screen: a room photo from the phone to the computer
(`services/phone_upload.py`).

Two callers. The computer has its session, and reaches its own links only. The phone has
no account: the code from the QR is all it shows, in a header (an address is written to
the logs), and all it can do with it is send one photo.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from .. import auth, storage
from ..models import User
from ..services import phone_upload

router = APIRouter()

CODE_ENDED = "This code has ended. Scan the QR on your computer again."


def _public_url() -> str | None:
    """`MARBLE_PUBLIC_URL`: the address a phone reaches the app at, for a computer that
    opened it as `localhost`."""
    url = os.environ.get("MARBLE_PUBLIC_URL", "").strip().rstrip("/")
    return url if url.startswith(("http://", "https://")) else None


def _own(link_id: str, user: User) -> phone_upload.Link:
    link = phone_upload.own(link_id, user.id)
    if link is None:
        raise HTTPException(404, "not found")
    return link


def phone_code(request: Request) -> str:
    """The code the phone shows; 401 when it is wrong, used or ended."""
    code = request.headers.get("x-phone-code", "")
    if not phone_upload.usable(code):
        raise HTTPException(401, CODE_ENDED)
    return code


def _media_type(photo: bytes) -> str | None:
    """The photo's type by its first bytes, of the ones every browser opens."""
    if photo.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if photo.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if photo[:4] == b"RIFF" and photo[8:12] == b"WEBP":
        return "image/webp"
    return None


# ------------------------------------------------------------------ the phone


@router.post("/api/phone-upload/opened")
def phone_opened(code: str = Depends(phone_code)):
    """The phone has the page open: the computer says so."""
    if not phone_upload.opened(code):
        raise HTTPException(401, CODE_ENDED)
    return {"ok": True}


@router.post("/api/phone-upload/photo")
async def phone_photo(request: Request, code: str = Depends(phone_code)):
    """The phone's photo, as the request's body (not a form: a form is read whole before
    the code is looked at, whatever its size)."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > phone_upload.MAX_PHOTO_BYTES:
            raise HTTPException(413, "the photo is too large (25 MB at most)")
    photo = bytes(data)
    media_type = _media_type(photo)
    if media_type is None:
        raise HTTPException(400, "not a supported image")
    try:  # a broken photo is said here, where another can be taken
        await run_in_threadpool(storage.decode_image, photo, storage.MAX_ROOM_SIDE)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if not phone_upload.deliver(code, photo, media_type):
        raise HTTPException(401, CODE_ENDED)
    return {"ok": True}


# --------------------------------------------------------------- the computer


@router.post("/api/phone-upload")
def create_link(user: User = Depends(auth.require_user)):
    """A new code for the QR. `public_url` is null unless the server was told it."""
    link = phone_upload.create(user.id)
    return {"id": link.id, "code": link.code, "public_url": _public_url()}


@router.get("/api/phone-upload/{link_id}")
def link_state(link_id: str, user: User = Depends(auth.require_user)):
    """`waiting`, `opened` (the phone has the page) or `arrived`; 404 once it has ended."""
    return {"state": _own(link_id, user).state}


@router.get("/api/phone-upload/{link_id}/photo")
def link_photo(link_id: str, user: User = Depends(auth.require_user)):
    """The photo that arrived. It stays until the computer says it has it (DELETE), so an
    answer lost on the way can be asked for again."""
    link = _own(link_id, user)
    if link.photo is None:
        raise HTTPException(404, "not found")
    return Response(link.photo, media_type=link.media_type)


@router.delete("/api/phone-upload/{link_id}")
def end_link(link_id: str, user: User = Depends(auth.require_user)):
    """The computer has the photo, or left the page: the code and the photo are gone."""
    phone_upload.forget(link_id, user.id)
    return {"ok": True}
