"""The files, and the one place that decides who may have one.

Every file belongs to somebody, and only they and the admin may fetch it: a
product's photo (`marbles`) is its seller's; a room's photo, its scan and what was
drawn on it (`rooms`, `scans`, `renders`) are whoever's uploaded the room. A random
id in the address is not a key. What no page ever asks for (the masks, the depth
points, the training log) is the admin's alone. A route that hands out a file
without this check is a leak.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlmodel import select

from .. import auth, storage
from ..models import Marble, Room, session
from ..services import presets

router = APIRouter()


@router.get("/api/health")
def health():
    return {"ok": True}


# The saved-tile library is gone, and its photos were sellers' own: one still on a
# disk from before is never served.
_GONE = {"tiles"}


def _may_have(user, kind: str, name: str) -> bool:
    """Whether the caller may have this file."""
    with session() as s:
        if kind == "marbles":
            product = s.exec(select(Marble).where(Marble.image == Path(name).name)).first()
            return product is not None and auth.can_see_marble(user, product)
        if kind == "rooms":
            room = s.exec(select(Room).where(Room.image == Path(name).name)).first()
        elif kind in ("scans", "renders"):
            room = s.get(Room, Path(name).parts[0])  # `<room id>/<file>`
        else:
            return auth.is_admin(user)  # nothing a page asks for
    if room is None:  # a file of no room (left from before the rooms had owners)
        return auth.is_admin(user)
    # the photo of a demo room is what the sellers who have it pick it by
    return auth.can_see_room(user, room) or (kind == "rooms" and user is not None and presets.may_use(user, room))


@router.get("/files/{kind}/{name:path}")
def get_file(kind: str, name: str, request: Request):
    """The file, if the caller may have it."""
    root = storage.root().resolve()
    path = (root / kind / name).resolve()
    # 404, not 403: the answer must not confirm that the file is there.
    if (not path.is_relative_to(root) or kind in _GONE
            or not _may_have(auth.current_caller(request), kind, name)):
        raise HTTPException(404, "not found")
    if not path.is_file():
        try:
            path = storage.local(kind, name)  # one the bucket keeps and this disk lost
        except FileNotFoundError:
            raise HTTPException(404, "not found") from None
        if not path.is_file():
            raise HTTPException(404, "not found")
    answer = FileResponse(path, stat_result=path.stat())
    # The browser asks before it uses its own copy (`main._no_cache_on_the_way`): the
    # photo is not sent again when it is still that one.
    tag = answer.headers["etag"]
    if tag in (t.strip().removeprefix("W/") for t in request.headers.get("if-none-match", "").split(",")):
        return Response(status_code=304, headers={"ETag": tag})
    return answer
