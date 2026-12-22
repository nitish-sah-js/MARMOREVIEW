"""Who is asking, and what they may see.

The people who use the app are the sellers and the admin, each with an account:
there is no visitor's session. A seller has their own catalogue; nobody else sees
it. The admin sees every seller's. The one exception is a `Guest`: the phone that scanned
the QR on a seller's screen, for two hours, to see that seller's tiles in a room. A guest
is refused everywhere (`require_user`) but where a route asks for a `require_caller`.

Three things live here:

- the passwords (PBKDF2, from the standard library - no extra dependency),
- the sessions (an opaque token in an httpOnly cookie; only its hash is kept,
  so a copy of the database gives no usable session),
- the ownership checks (`can_see_marble`, `owned_marble`, `can_see_room`).

The rule the whole app leans on: **an id is never an authorisation.** Every
lookup that takes an id from the client re-checks the owner here, and answers
404 (not 403) when the row is somebody else's, so an id cannot be probed.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, Response
from sqlmodel import select

from . import storage
from .models import AuthSession, Marble, Room, User, session

# The cookie the signed-in session travels in.
SESSION_COOKIE = "mv_auth"
SESSION_DAYS = 7
GUEST_COOKIE = "mv_guest"  # a guest's, apart from the signed-in one: neither ends the other
GUEST_HOURS = 2
MIN_PASSWORD_LEN = 10
MAX_PASSWORD_LEN = 256


# ------------------------------------------------------------------ passwords


def _rounds() -> int:
    """PBKDF2 rounds. Read per call, so a test can lower them."""
    try:
        return max(10_000, int(os.environ.get("MARBLE_PBKDF2_ROUNDS", "600000")))
    except ValueError:
        return 600_000


def hash_password(password: str) -> str:
    """The password, hashed: `pbkdf2_sha256$rounds$salt$hash`."""
    salt = secrets.token_bytes(16)
    rounds = _rounds()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return "pbkdf2_sha256${}${}${}".format(
        rounds, base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_password(password: str, encoded: str) -> bool:
    """Whether the password is the one that was hashed."""
    try:
        algo, rounds, salt_b64, hash_b64 = encoded.split("$")
        if algo != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        rounds = int(rounds)
    except (ValueError, TypeError):
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(digest, expected)


def password_problem(password: str) -> str | None:
    """Why the password is not acceptable (None: it is)."""
    if len(password) < MIN_PASSWORD_LEN:
        return f"the password must be at least {MIN_PASSWORD_LEN} characters"
    if len(password) > MAX_PASSWORD_LEN:
        return f"the password must be at most {MAX_PASSWORD_LEN} characters"
    return None


# ------------------------------------------------------------------ sessions


def token_hash(token: str) -> str:
    """The token's hash - what the database keeps."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_session(user_id: str, user_agent: str, life: timedelta, guest: bool) -> tuple[str, str]:
    """The token of a new session, and the session's id."""
    token, session_id = secrets.token_urlsafe(32), storage.new_id()
    now = datetime.now(timezone.utc)
    with session() as s:
        s.add(AuthSession(id=session_id, token_hash=token_hash(token), user_id=user_id,
                           created_at=now, expires_at=now + life, revoked=False,
                           user_agent=user_agent[:200], guest=guest))
        s.commit()
    return token, session_id


def create_session(user_id: str, user_agent: str = "") -> str:
    """A new session of this user; returns the token to hand to the client."""
    return _new_session(user_id, user_agent, timedelta(days=SESSION_DAYS), guest=False)[0]


def create_guest_session(user_id: str, user_agent: str = "") -> tuple[str, str]:
    """A new visit to this seller's tiles: the token for the phone, and the visit's id."""
    return _new_session(user_id, user_agent, timedelta(hours=GUEST_HOURS), guest=True)


def find_session(token: str) -> AuthSession | None:
    """The session a token stands for (None: none, or it expired or was revoked)."""
    if not token:
        return None
    with session() as s:
        row = s.exec(select(AuthSession).where(AuthSession.token_hash == token_hash(token))).first()
    if row is None or row.revoked:
        return None
    if row.expires_at <= datetime.now(timezone.utc):
        return None
    return row


def revoke_session(token: str) -> None:
    """End one session."""
    if not token:
        return
    with session() as s:
        row = s.exec(select(AuthSession).where(AuthSession.token_hash == token_hash(token))).first()
        if row is not None:
            row.revoked = True
            s.add(row)
            s.commit()


def revoke_user_sessions(user_id: str) -> None:
    """End every session of a user (a password change, a deactivation)."""
    with session() as s:
        for row in s.exec(select(AuthSession).where(AuthSession.user_id == user_id)).all():
            row.revoked = True
            s.add(row)
        s.commit()


# ------------------------------------------------------------------ the caller


def bearer_token(request: Request) -> str:
    """The token the caller sent: the cookie, or an Authorization header."""
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(SESSION_COOKIE, "")


@dataclass(frozen=True)
class Guest:
    """A phone that scanned a seller's QR. `id` is the seller's: the tiles it sees and the
    rooms it makes are theirs. It has the seller's rights over neither the account nor the
    seller's other rooms, and never the admin's, whoever showed the QR."""

    id: str
    visit: str  # the session's id: a guest's rooms are the ones made for it (`Room.guest_id`)
    shop_name: str
    role: str = "guest"


Caller = User | Guest


def _active_user(user_id: str) -> User | None:
    with session() as s:
        user = s.get(User, user_id)
    return user if user is not None and user.is_active else None


def current_user(request: Request) -> User | None:
    """The signed-in user (None: nobody is signed in; a guest is nobody here)."""
    sess = find_session(bearer_token(request))
    return None if sess is None or sess.guest else _active_user(sess.user_id)


def current_guest(request: Request) -> Guest | None:
    """The phone's visit, while it lasts and its seller's account is active."""
    sess = find_session(request.cookies.get(GUEST_COOKIE, ""))
    seller = _active_user(sess.user_id) if sess is not None and sess.guest else None
    return None if seller is None else Guest(seller.id, sess.id, seller.shop_name or seller.display_name)


def current_caller(request: Request) -> Caller | None:
    """The signed-in user, else the guest."""
    return current_user(request) or current_guest(request)


def require_user(request: Request) -> User:
    """The signed-in user; 401 when nobody is signed in, 403 for a guest."""
    user = current_user(request)
    if user is None:
        if current_guest(request) is not None:
            raise HTTPException(403, "this is for the seller only")
        raise HTTPException(401, "sign in first")
    return user


def require_caller(request: Request) -> Caller:
    """The signed-in user or a guest, for the few routes that show tiles in a room."""
    caller = current_caller(request)
    if caller is None:
        raise HTTPException(401, "sign in first")
    return caller


def live_visit(visit: str, user_id: str) -> bool:
    """Whether this is a visit to this seller that still lasts."""
    with session() as s:
        row = s.get(AuthSession, visit)
    return (row is not None and row.guest and not row.revoked and row.user_id == user_id
            and row.expires_at > datetime.now(timezone.utc))


def require_admin(request: Request) -> User:
    """The signed-in admin; 401 when nobody is signed in, 403 for a seller."""
    user = require_user(request)
    if user.role != "admin":
        raise HTTPException(403, "this is for the admin only")
    return user


def is_guest(user: Caller | None) -> bool:
    return isinstance(user, Guest)


def is_admin(user: Caller | None) -> bool:
    return user is not None and user.role == "admin"


def _secure_cookies(request: Request) -> bool:
    """Whether the cookies get the `Secure` flag.

    "auto" (the default) means: only over https. Set MARBLE_SECURE_COOKIES=1 in
    production (behind a TLS-terminating proxy the app itself sees http).
    """
    mode = os.environ.get("MARBLE_SECURE_COOKIES", "auto").strip().lower()
    if mode in ("1", "on", "true", "yes"):
        return True
    if mode in ("0", "off", "false", "no"):
        return False
    return request.url.scheme == "https"


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    """Hand the signed-in session to the browser."""
    response.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
        samesite="lax", secure=_secure_cookies(request), path="/")


def set_guest_cookie(request: Request, response: Response, token: str) -> None:
    """Hand the visit to the phone."""
    response.set_cookie(
        GUEST_COOKIE, token, max_age=GUEST_HOURS * 3600, httponly=True,
        samesite="lax", secure=_secure_cookies(request), path="/")


def clear_session_cookie(response: Response) -> None:
    """Take the signed-in session back, and a visit with it."""
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(GUEST_COOKIE, path="/")


# ------------------------------------------------------------------ ownership


def can_see_marble(user: Caller | None, m: Marble) -> bool:
    """Whether the caller may see this product: it is its seller's (and their guest's) and
    the admin's, and nobody's who is not signed in."""
    return user is not None and (is_admin(user) or m.owner_id == user.id)


def can_see_room(user: Caller | None, room: Room) -> bool:
    """Whether the caller may see this room, its scan and what is drawn on it: whoever
    uploaded it, and the admin. A guest: the rooms of its own visit, no other of the
    seller's (they are other customers' homes)."""
    if isinstance(user, Guest):
        return room.guest_id == user.visit
    return user is not None and (is_admin(user) or room.owner_id == user.id)


def owned_marble(user: Caller | None, marble_id: str) -> Marble:
    """The product, if the caller may see it. 404 when they may not."""
    with session() as s:
        m = s.get(Marble, marble_id)
    if m is None or not can_see_marble(user, m):
        raise HTTPException(404, "no such product")
    return m
