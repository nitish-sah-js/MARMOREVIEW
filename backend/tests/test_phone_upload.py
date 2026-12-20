"""A room photo from the phone to the computer (`services/phone_upload.py`): one code, one
photo, one seller."""
from __future__ import annotations

import cv2
import pytest
from fastapi.testclient import TestClient

from . import synthetic as syn
from .people import admin, anonymous, seller


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """No links from another test, and a clock the test moves."""
    from app.services import phone_upload

    now = [1000.0]
    monkeypatch.setattr(phone_upload, "_now", lambda: now[0])
    phone_upload._links.clear()
    yield now
    phone_upload._links.clear()


@pytest.fixture()
def app(database, monkeypatch):
    from app.main import app

    monkeypatch.delenv("MARBLE_PUBLIC_URL", raising=False)
    return app


@pytest.fixture(scope="module")
def photo() -> bytes:
    return cv2.imencode(".jpg", syn.make_room()[0])[1].tobytes()


def _link(c: TestClient) -> dict:
    r = c.post("/api/phone-upload")
    assert r.status_code == 200, r.text
    return r.json()


def _phone(c: TestClient, what: str, code: str, body: bytes = b""):
    return c.post(f"/api/phone-upload/{what}", content=body, headers={"X-Phone-Code": code})


def _state(c: TestClient, link: dict):
    r = c.get(f"/api/phone-upload/{link['id']}")
    return r.json()["state"] if r.status_code == 200 else r.status_code


def test_a_phone_without_an_account_sends_one_photo_to_the_computer(app, photo):
    pc, phone = seller(app), anonymous(app)
    link = _link(pc)
    assert _state(pc, link) == "waiting"
    assert pc.get(f"/api/phone-upload/{link['id']}/photo").status_code == 404
    assert _phone(phone, "opened", link["code"]).status_code == 200
    assert _state(pc, link) == "opened"
    assert _phone(phone, "photo", link["code"], photo).status_code == 200
    assert _state(pc, link) == "arrived"
    for _ in range(2):  # an answer lost on the way can be asked for again
        got = pc.get(f"/api/phone-upload/{link['id']}/photo")
        assert (got.content, got.headers["content-type"]) == (photo, "image/jpeg")
    # the code is used
    assert _phone(phone, "opened", link["code"]).status_code == 401
    assert _phone(phone, "photo", link["code"], photo).status_code == 401
    # and once the computer has it, nothing is left
    assert pc.delete(f"/api/phone-upload/{link['id']}").status_code == 200
    assert _state(pc, link) == 404


def test_a_link_is_its_sellers_alone(app, photo):
    a, b, adm = seller(app, "a@example.com"), seller(app, "b@example.com"), admin(app)
    link = _link(a)
    assert _phone(anonymous(app), "photo", link["code"], photo).status_code == 200
    for other in (b, adm):
        assert _state(other, link) == 404
        assert other.get(f"/api/phone-upload/{link['id']}/photo").status_code == 404
        other.delete(f"/api/phone-upload/{link['id']}")
    assert _state(a, link) == "arrived"


def test_the_id_is_not_the_code(app, photo):
    link = _link(seller(app))
    for code in ("", "wrong", link["id"]):
        assert _phone(anonymous(app), "opened", code).status_code == 401
        assert _phone(anonymous(app), "photo", code, photo).status_code == 401


def test_a_code_ends_and_scanning_it_gives_it_its_time_once_more(app, clock, photo):
    from app.services.phone_upload import FETCH_S, LIFETIME_S

    pc, phone = seller(app), anonymous(app)
    link = _link(pc)
    clock[0] += LIFETIME_S - 1
    assert _phone(phone, "opened", link["code"]).status_code == 200
    clock[0] += LIFETIME_S - 1
    assert _phone(phone, "opened", link["code"]).status_code == 200  # opened again: no more time
    assert _phone(phone, "photo", link["code"], photo).status_code == 200
    clock[0] += FETCH_S - 1  # a photo that came at the last moment can still be taken
    assert _state(pc, link) == "arrived"
    clock[0] += 2
    assert _state(pc, link) == 404

    old = _link(pc)
    clock[0] += LIFETIME_S
    assert _phone(phone, "photo", old["code"], photo).status_code == 401


def test_what_is_no_photo_is_refused_and_another_can_be_sent(app, monkeypatch, photo):
    from app.services import phone_upload

    pc, phone = seller(app), anonymous(app)
    link = _link(pc)
    assert _phone(phone, "photo", link["code"], b"<html>").status_code == 400
    assert _phone(phone, "photo", link["code"], b"\xff\xd8\xff broken").status_code == 400
    monkeypatch.setattr(phone_upload, "MAX_PHOTO_BYTES", len(photo) - 1)
    assert _phone(phone, "photo", link["code"], photo).status_code == 413
    monkeypatch.setattr(phone_upload, "MAX_PHOTO_BYTES", len(photo))
    assert _phone(phone, "photo", link["code"], photo).status_code == 200


def test_a_seller_keeps_a_few_codes_the_newest(app):
    from app.services.phone_upload import MAX_PER_OWNER

    a, b = seller(app, "a@example.com"), seller(app, "b@example.com")
    others = _link(b)
    links = [_link(a) for _ in range(MAX_PER_OWNER + 1)]
    assert [_state(a, x) for x in links] == [404] + ["waiting"] * MAX_PER_OWNER
    assert _state(b, others) == "waiting"


def test_the_public_address_is_the_one_the_server_was_told(app, monkeypatch):
    pc = seller(app)
    assert _link(pc)["public_url"] is None
    monkeypatch.setenv("MARBLE_PUBLIC_URL", "https://shop.example/")
    assert _link(pc)["public_url"] == "https://shop.example"
    monkeypatch.setenv("MARBLE_PUBLIC_URL", "shop.example")
    assert _link(pc)["public_url"] is None
