"""The accounts: a seller signs up, signs in, and edits their own profile.

The session is an opaque token in an httpOnly cookie (see `app/auth.py`); the
password is PBKDF2 from the standard library, so nothing new is installed.

A seller is active as soon as they sign up. The signup and the login are rate
limited, because an open signup is also an open door to the training corpus.
"""
from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import select

from .. import auth, storage
from ..models import User, session

router = APIRouter()

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^\+[1-9]\d{6,14}$")  # "+", the country code, the number: 7 to 15 digits

# The rate limit buckets: key -> the times of the tries still in the window.
_buckets: dict[str, list[float]] = {}
_bucket_lock = threading.Lock()


def _limit(name: str, default: int) -> int:
    """A rate limit, read per call so a test (or a busy server) can change it."""
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


def _window(name: str, default: float) -> float:
    try:
        return max(1.0, float(os.environ.get(name, default)))
    except ValueError:
        return default


def rate_limit(key: str, limit: int, window: float) -> bool:
    """Whether the key may try again (False: too many tries in the window)."""
    global _buckets
    now = time.time()
    with _bucket_lock:
        hits = [t for t in _buckets.get(key, []) if now - t < window]
        if len(hits) >= limit:
            _buckets[key] = hits
            return False
        hits.append(now)
        _buckets[key] = hits
        if len(_buckets) > 5000:  # keep the dict from growing without end
            _buckets = {k: v for k, v in _buckets.items() if any(now - t < window for t in v)}
        return True


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


class SignupIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=300)
    display_name: str = Field(default="", max_length=120)
    shop_name: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=30)  # "+" and the digits, country code first
    phone_is_whatsapp: bool = False


class LoginIn(BaseModel):
    email: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=300)


class ProfileIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    shop_name: str | None = Field(default=None, max_length=120)


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=300)
    new_password: str = Field(min_length=1, max_length=300)


def _user_out(u: User) -> dict:
    return {
        "id": u.id, "email": u.email, "role": u.role,
        "display_name": u.display_name, "shop_name": u.shop_name,
        "phone": u.phone, "phone_is_whatsapp": u.phone_is_whatsapp,
        "is_active": u.is_active,
        "created_at": u.created_at.isoformat(),
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
    }


def guest_limit(user: auth.Caller, what: str, most: int) -> None:
    """A guest may do this so many times a visit (429 after); a seller as often as they like."""
    if auth.is_guest(user) and not rate_limit(f"{what}:{user.visit}", most, auth.GUEST_HOURS * 3600):
        raise HTTPException(429, "that is all for this visit: scan the QR on the seller's screen again")


@router.post("/api/auth/signup")
def signup(request: Request, response: Response, body: SignupIn):
    """Create a seller account and sign in.

    The seller is active at once; the admin can deactivate them later. Their
    uploads and their edits go into the training corpus, so the signup is rate
    limited.
    """
    email = body.email.strip().lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(400, "that is not an email address")
    problem = auth.password_problem(body.password)
    if problem:
        raise HTTPException(422, problem)
    phone = re.sub(r"[\s\-().]", "", body.phone)
    if phone and not _PHONE_RE.match(phone):
        raise HTTPException(422, "the phone number needs its country code, like +91 9812345678")
    if not rate_limit(f"signup:{_client(request)}",
                      _limit("MARBLE_SIGNUP_LIMIT", 10),
                      _window("MARBLE_SIGNUP_WINDOW", 3600)):
        raise HTTPException(429, "too many accounts from here; try later")
    with session() as s:
        if s.exec(select(User).where(User.email == email)).first() is not None:
            raise HTTPException(409, "there is already an account with that email")
        user = User(
            id=storage.new_id(), email=email,
            password_hash=auth.hash_password(body.password),
            role="seller", display_name=body.display_name.strip(),
            shop_name=body.shop_name.strip(), phone=phone,
            phone_is_whatsapp=bool(phone) and body.phone_is_whatsapp, is_active=True)
        s.add(user)
        s.commit()
        s.refresh(user)
    token = auth.create_session(user.id, request.headers.get("user-agent", ""))
    auth.set_session_cookie(request, response, token)
    return _user_out(user)


@router.post("/api/auth/login")
def login(request: Request, response: Response, body: LoginIn):
    """Sign in. The answer is the same for a wrong email and a wrong password,
    so the form cannot be used to find out who has an account."""
    email = body.email.strip().lower()
    window = _window("MARBLE_LOGIN_WINDOW", 300)
    # two limits: one on the address (so one account cannot be hammered) and one
    # on the caller (so one caller cannot try a thousand accounts)
    if not rate_limit(f"login:{_client(request)}", _limit("MARBLE_LOGIN_LIMIT", 30), window):
        raise HTTPException(429, "too many attempts; wait a minute")
    if not rate_limit(f"login-account:{email}", _limit("MARBLE_LOGIN_ACCOUNT_LIMIT", 10), window):
        raise HTTPException(429, "too many attempts for this account; wait a minute")
    with session() as s:
        user = s.exec(select(User).where(User.email == email)).first()
    if (user is None or not user.is_active
            or not auth.verify_password(body.password, user.password_hash)):
        raise HTTPException(401, "wrong email or password")
    token = auth.create_session(user.id, request.headers.get("user-agent", ""))
    auth.set_session_cookie(request, response, token)
    with session() as s:
        u = s.get(User, user.id)
        u.last_login_at = datetime.now(timezone.utc)
        s.add(u)
        s.commit()
    return _user_out(user)


@router.post("/api/auth/logout")
def logout(request: Request, response: Response):
    """Sign out: the session ends at once, not when the cookie expires."""
    auth.revoke_session(auth.bearer_token(request))
    auth.revoke_session(request.cookies.get(auth.GUEST_COOKIE, ""))
    auth.clear_session_cookie(response)
    return {"ok": True}


@router.get("/api/auth/me")
def me(user: auth.Caller = Depends(auth.require_caller)):
    """The signed-in account. A guest gets the same shape: whose tiles it sees, and nothing
    else of the seller (no email, no phone number)."""
    if isinstance(user, auth.Guest):
        return {"id": user.visit, "email": "", "role": user.role, "display_name": "",
                "shop_name": user.shop_name, "phone": "", "phone_is_whatsapp": False,
                "is_active": True, "created_at": None, "last_login_at": None}
    return _user_out(user)


@router.patch("/api/auth/me")
def update_me(body: ProfileIn, user: User = Depends(auth.require_user)):
    """Change the profile: the name and the shop's name."""
    with session() as s:
        u = s.get(User, user.id)
        if body.display_name is not None:
            u.display_name = body.display_name.strip()
        if body.shop_name is not None:
            u.shop_name = body.shop_name.strip()
        s.add(u)
        s.commit()
        s.refresh(u)
    return _user_out(u)


@router.post("/api/auth/me/password")
def change_password(request: Request, response: Response, body: PasswordIn,
                    user: User = Depends(auth.require_user)):
    """Change the password. Every other session of the account ends with it."""
    with session() as s:
        u = s.get(User, user.id)
    if not auth.verify_password(body.current_password, u.password_hash):
        raise HTTPException(401, "the current password is wrong")
    problem = auth.password_problem(body.new_password)
    if problem:
        raise HTTPException(422, problem)
    with session() as s:
        u = s.get(User, user.id)
        u.password_hash = auth.hash_password(body.new_password)
        s.add(u)
        s.commit()
    auth.revoke_user_sessions(user.id)
    token = auth.create_session(user.id, request.headers.get("user-agent", ""))
    auth.set_session_cookie(request, response, token)
    return {"ok": True}
