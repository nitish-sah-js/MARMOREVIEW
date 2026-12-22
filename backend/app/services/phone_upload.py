"""A room photo from the phone to the computer: the codes behind the QR on the first screen.

The seller's computer asks for a code and shows it as a QR; the phone that scans it may
send one photo to that computer with it. (What the phone may look at is not the code's to
say: opening the page starts a visit, `auth.Guest`, whose id the link keeps.) The computer asks whether the photo is there, takes it and uploads it as a room itself.

A code is a long random secret, works once and ends by itself. Codes and photos are kept
in this process's memory (one server process, like the line for the GPU): a restart
forgets them, and the seller scans again.
"""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass

LIFETIME_S = 600.0  # a code nobody scanned; scanning it gives it this long once more
FETCH_S = 120.0  # at least this long for the computer to take a photo that arrived
MAX_PHOTO_BYTES = 25 * 1024 * 1024
MAX_PER_OWNER = 5  # a seller's live codes (a few open tabs); the oldest goes first


@dataclass
class Link:
    id: str  # what the computer asks by (with its session)
    code: str  # what the phone shows
    owner_id: str
    expires: float
    opened: bool = False
    visit: str = ""  # the phone's visit (a session's id, not its token)
    photo: bytes | None = None
    media_type: str = ""

    @property
    def state(self) -> str:
        if self.photo is not None:
            return "arrived"
        return "opened" if self.opened else "waiting"


_lock = threading.Lock()
_links: dict[str, Link] = {}  # by id, oldest first


def _now() -> float:
    return time.monotonic()


def _drop_expired() -> None:
    now = _now()
    for link in [x for x in _links.values() if x.expires <= now]:
        del _links[link.id]


def _by_code(code: str) -> Link | None:
    """The live link a phone may still send to (a used code is no code)."""
    _drop_expired()
    return next((x for x in _links.values() if x.photo is None and secrets.compare_digest(
        x.code.encode(), code.encode())), None)


def create(owner_id: str) -> Link:
    """A new code of this seller."""
    with _lock:
        _drop_expired()
        mine = [x.id for x in _links.values() if x.owner_id == owner_id]
        for old in mine[:max(0, len(mine) - MAX_PER_OWNER + 1)]:
            del _links[old]
        link = Link(secrets.token_hex(8), secrets.token_urlsafe(32), owner_id, _now() + LIFETIME_S)
        _links[link.id] = link
        return link


def own(link_id: str, owner_id: str) -> Link | None:
    """The seller's own link (None: ended, or somebody else's)."""
    with _lock:
        _drop_expired()
        link = _links.get(link_id)
        return link if link is not None and link.owner_id == owner_id else None


def forget(link_id: str, owner_id: str) -> None:
    """End the seller's own link, and its photo with it."""
    with _lock:
        link = _links.get(link_id)
        if link is not None and link.owner_id == owner_id:
            del _links[link_id]


def usable(code: str) -> bool:
    """Whether a phone may send a photo with this code."""
    with _lock:
        return _by_code(code) is not None


def visit_of(code: str) -> tuple[str, str] | None:
    """Whose QR this code is, and the visit it started ("": none yet). None: it ended."""
    with _lock:
        link = _by_code(code)
        return None if link is None else (link.owner_id, link.visit)


def opened(code: str, visit: str = "") -> bool:
    """The phone is on the page, on this visit: the first time, the code gets its whole
    time again."""
    with _lock:
        link = _by_code(code)
        if link is None:
            return False
        if not link.opened:
            link.opened = True
            link.expires = _now() + LIFETIME_S
        link.visit = visit or link.visit
        return True


def deliver(code: str, photo: bytes, media_type: str) -> bool:
    """The phone's photo (False: the code ended, or was used, while it was on its way)."""
    with _lock:
        link = _by_code(code)
        if link is None:
            return False
        link.photo, link.media_type = photo, media_type
        link.expires = max(link.expires, _now() + FETCH_S)
        return True
