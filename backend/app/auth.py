"""Who is asking, and what they may see.

The sellers each have their own catalogue and their own library; nobody else
sees them. The admin sees every seller's, and owns the rows that existed
before the sellers did.

Three things live here:

- the passwords (PBKDF2, from the standard library - no extra dependency),
- the sessions (an opaque token in an httpOnly cookie; only its hash is kept,
  so a copy of the database gives no usable session),
- the ownership checks (`can_see_marble`, `owned_marble`, `owned_tile`).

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
from .models import AuthSession, Marble, SavedTile, User, session

# The cookie the signed-in session travels in.
SESSION_COOKIE = "mv_auth"
# The cookie the anonymous customer's session travels in.
CUSTOMER_COOKIE = "mv_customer"
SESSION_DAYS = 7
CUSTOMER_DAYS = 30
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


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite keeps no time zone: the times are UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def token_hash(token: str) -> str:
    """The token's hash - what the database keeps."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(user_id: str | None, kind: str, user_agent: str = "") -> str:
    """A new session; returns the token to hand to the client."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    days = SESSION_DAYS if kind == "user" else CUSTOMER_DAYS
    with session() as s:
        s.add(AuthSession(id=storage.new_id(), token_hash=token_hash(token), user_id=user_id,
                           kind=kind, created_at=now, expires_at=now + timedelta(days=days),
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
    expires = _aware(row.expires_at)
    if expires is not None and expires <= datetime.now(timezone.utc):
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


def session_id(token: str) -> str | None:
    """The id of the session a token stands for (None: no such session)."""
    sess = find_session(token)
    return sess.id if sess is not None else None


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
    if sess is None or sess.kind != "user" or not sess.user_id:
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


def customer_session(request: Request) -> AuthSession | None:
    """The anonymous customer's session (the cookie's), if there is one."""
    return find_session(request.cookies.get(CUSTOMER_COOKIE, ""))


def customer_session_id(request: Request) -> str | None:
    """The id of the customer's session - what a customer's own tile records."""
    sess = customer_session(request)
    return sess.id if sess is not None else None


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


def set_customer_cookie(request: Request, response: Response, token: str) -> None:
    """Hand the customer's own session to the browser."""
    response.set_cookie(
        CUSTOMER_COOKIE, token, max_age=CUSTOMER_DAYS * 86400, httponly=True,
        samesite="lax", secure=_secure_cookies(request), path="/")


# ------------------------------------------------------------------ ownership


def can_see_marble(user: User | None, m: Marble, customer_sid: str | None) -> bool:
    """Whether the caller may see this product.

    A seller's product is theirs and the admin's; a customer's own upload is
    theirs (by their session); everything else is nobody's.
    """
    if user is not None:
        return is_admin(user) or m.owner_id == user.id
    return (m.source == "customer" and customer_sid is not None
            and m.session_id == customer_sid)


def can_see_tile(user: User | None, t: SavedTile) -> bool:
    """Whether the caller may see this saved tile (the seller's own library)."""
    if user is None:
        return False
    return is_admin(user) or t.owner_id == user.id


def owned_marble(user: User | None, marble_id: str, customer_sid: str | None) -> Marble:
    """The product, if the caller may see it. 404 when they may not."""
    with session() as s:
        m = s.get(Marble, marble_id)
    if m is None or not can_see_marble(user, m, customer_sid):
        raise HTTPException(404, "no such product")
    return m


def owned_tile(user: User | None, tile_id: str) -> SavedTile:
    """The saved tile, if the caller may see it. 404 when they may not."""
    with session() as s:
        t = s.get(SavedTile, tile_id)
    if t is None or not can_see_tile(user, t):
        raise HTTPException(404, "no such tile")
    return t


def owns(user: User | None, owner_id: str | None) -> bool:
    """Whether the caller owns the rows with this owner id."""
    if user is None:
        return False
    return is_admin(user) or (owner_id is not None and owner_id == user.id)
