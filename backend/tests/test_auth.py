"""The accounts: signing up, signing in, and what a session is."""
from __future__ import annotations

import pytest

from .people import PASSWORD


@pytest.fixture()
def client(tmp_path, monkeypatch, database):
    monkeypatch.setenv("MARBLE_PBKDF2_ROUNDS", "10000")
    from app import storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_a_seller_signs_up_and_is_signed_in(client):
    r = client.post("/api/auth/signup",
                    json={"email": "Shop@Example.com", "password": PASSWORD,
                          "display_name": "Ana", "shop_name": "Ana's marble"})
    assert r.status_code == 200, r.text
    user = r.json()
    assert user["email"] == "shop@example.com"  # lowercased
    assert user["role"] == "seller"
    assert user["display_name"] == "Ana"
    assert user["shop_name"] == "Ana's marble"
    # the session travels in an httpOnly cookie
    assert "mv_auth" in client.cookies
    # and the account is there
    assert client.get("/api/auth/me").json()["id"] == user["id"]


def test_the_password_is_hashed_and_never_kept(client):
    from sqlmodel import select

    from app import models

    client.post("/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD})
    with models.session() as s:
        rows = s.exec(select(models.User)).all()
    assert rows and rows[0].password_hash != PASSWORD
    assert rows[0].password_hash.startswith("pbkdf2_sha256$")


def test_the_session_token_is_only_stored_hashed(client):
    """A copy of the database gives no usable session."""
    from sqlmodel import select

    from app import models

    client.post("/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD})
    token = client.cookies.get("mv_auth")
    assert token
    with models.session() as s:
        rows = s.exec(select(models.AuthSession)).all()
    assert rows and rows[0].token_hash != token
    assert token not in " ".join(r.token_hash for r in rows)


def test_the_phone_is_kept_with_its_country_code(client):
    r = client.post("/api/auth/signup",
                    json={"email": "a@example.com", "password": PASSWORD,
                          "phone": "+91 98123-45678", "phone_is_whatsapp": True})
    assert r.status_code == 200, r.text
    assert r.json()["phone"] == "+919812345678"  # spaces and dashes dropped
    assert r.json()["phone_is_whatsapp"] is True
    assert client.get("/api/auth/me").json()["phone"] == "+919812345678"


def test_the_phone_is_optional_and_whatsapp_needs_one(client):
    r = client.post("/api/auth/signup",
                    json={"email": "b@example.com", "password": PASSWORD, "phone_is_whatsapp": True})
    assert r.status_code == 200, r.text
    assert r.json()["phone"] == ""
    assert r.json()["phone_is_whatsapp"] is False  # a flag about no number is nothing


@pytest.mark.parametrize("phone", ["9812345678", "+91", "+0123456789", "+91abc12345", "+" + "1" * 16])
def test_a_phone_without_its_country_code_is_refused(client, phone):
    r = client.post("/api/auth/signup",
                    json={"email": "c@example.com", "password": PASSWORD, "phone": phone})
    assert r.status_code == 422, r.text
    assert "country code" in r.json()["detail"]


def test_a_signup_is_checked(client):
    assert client.post("/api/auth/signup",
                        json={"email": "not an email", "password": PASSWORD}).status_code == 400
    assert client.post("/api/auth/signup",
                        json={"email": "a@example.com", "password": "short"}).status_code == 422
    assert client.post("/api/auth/signup",
                        json={"email": "a@example.com", "password": PASSWORD}).status_code == 200
    # the same email again
    assert client.post("/api/auth/signup",
                        json={"email": "a@example.com", "password": PASSWORD}).status_code == 409


def test_a_wrong_password_and_a_wrong_email_answer_the_same(client):
    """The form must not say whether an email has an account."""
    client.post("/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD})
    wrong_password = client.post("/api/auth/login",
                                  json={"email": "a@example.com", "password": "nope nope nope"})
    wrong_email = client.post("/api/auth/login",
                               json={"email": "b@example.com", "password": PASSWORD})
    assert wrong_password.status_code == wrong_email.status_code == 401
    assert wrong_password.json() == wrong_email.json()


def test_signing_out_ends_the_session_at_once(client):
    client.post("/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD})
    assert client.get("/api/auth/me").status_code == 200
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_the_profile_can_be_changed(client):
    client.post("/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD})
    r = client.patch("/api/auth/me", json={"display_name": "Ana", "shop_name": "Ana's marble"})
    assert r.status_code == 200, r.text
    assert r.json()["display_name"] == "Ana"
    assert r.json()["shop_name"] == "Ana's marble"


def test_changing_the_password_ends_the_other_sessions(client):
    from app.main import app
    from tests.people import anonymous

    client.post("/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD})
    other = anonymous(app)
    other.post("/api/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    assert other.get("/api/auth/me").status_code == 200

    r = client.post("/api/auth/me/password",
                    json={"current_password": "wrong password", "new_password": "a new long password"})
    assert r.status_code == 401
    r = client.post("/api/auth/me/password",
                    json={"current_password": PASSWORD, "new_password": "a new long password"})
    assert r.status_code == 200, r.text
    # the other session is gone; this one still works (it was given a new one)
    assert other.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me").status_code == 200


def test_a_deactivated_account_cannot_sign_in(client):
    from app.main import app
    from tests.people import admin, anonymous

    admin(app, "admin@example.com")
    client.post("/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD})
    client.post("/api/auth/logout")

    admin_client = admin(app, "admin2@example.com")
    sellers = admin_client.get("/api/admin/sellers").json()
    target = next(s for s in sellers if s["email"] == "a@example.com")
    r = admin_client.patch(f"/api/admin/sellers/{target['id']}", json={"is_active": False})
    assert r.status_code == 200, r.text

    other = anonymous(app)
    r = other.post("/api/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    assert r.status_code == 401


def test_a_session_ends_when_its_time_is_up(client):
    """An expired session is no session; one with time left is found."""
    from datetime import datetime, timedelta, timezone

    from sqlmodel import select

    from app import auth, models

    with models.session() as s:
        s.add(models.User(id="someone", email="someone@example.com", password_hash="x"))
        s.commit()
    token = auth.create_session("someone")
    assert auth.find_session(token) is not None

    with models.session() as s:
        row = s.exec(select(models.AuthSession)).one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        s.add(row)
        s.commit()
    assert auth.find_session(token) is None
