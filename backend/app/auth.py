"""Who is asking, and what they may see.

The people who use the app are the sellers and the admin, each with an account:
there is no visitor's session. A seller has their own catalogue; nobody else sees
it. The admin sees every seller's.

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
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, Response
from sqlmodel import select

from . import storage
from .models import AuthSession, Marble, Room, User, session

# The cookie the signed-in session travels in.
SESSION_COOKIE = "mv_auth"
SESSION_DAYS = 7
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


def create_session(user_id: str, user_agent: str = "") -> str:
    """A new session of this user; returns the token to hand to the client."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    with session() as s:
        s.add(AuthSession(id=storage.new_id(), token_hash=token_hash(token), user_id=user_id,
                           created_at=now, expires_at=now + timedelta(days=SESSION_DAYS),
                           revoked=False, user_agent=user_agent[:200]))
        s.commit()
    return token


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


def current_user(request: Request) -> User | None:
    """The signed-in user (None: nobody is signed in)."""
    sess = find_session(bearer_token(request))
    if sess is None:
        return None
    with session() as s:
        user = s.get(User, sess.user_id)
    if user is None or not user.is_active:
        return None
    return user


def require_user(request: Request) -> User:
    """The signed-in user; 401 when nobody is signed in."""
    user = current_user(request)
    if user is None:
        raise HTTPException(401, "sign in first")
    return user


def require_admin(request: Request) -> User:
    """The signed-in admin; 401 when nobody is signed in, 403 for a seller."""
    user = require_user(request)
    if user.role != "admin":
        raise HTTPException(403, "this is for the admin only")
    return user


def is_admin(user: User | None) -> bool:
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


def clear_session_cookie(response: Response) -> None:
    """Take the signed-in session back."""
    response.delete_cookie(SESSION_COOKIE, path="/")


# ------------------------------------------------------------------ ownership


def can_see_marble(user: User | None, m: Marble) -> bool:
    """Whether the caller may see this product: it is its seller's and the admin's,
    and nobody's who is not signed in."""
    return user is not None and (is_admin(user) or m.owner_id == user.id)


def can_see_room(user: User | None, room: Room) -> bool:
    """Whether the caller may see this room, its scan and what is drawn on it: whoever
    uploaded it, and the admin."""
    return user is not None and (is_admin(user) or room.owner_id == user.id)


def owned_marble(user: User | None, marble_id: str) -> Marble:
    """The product, if the caller may see it. 404 when they may not."""
    with session() as s:
        m = s.get(Marble, marble_id)
    if m is None or not can_see_marble(user, m):
        raise HTTPException(404, "no such product")
    return m
