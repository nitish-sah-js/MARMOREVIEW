"""The phone's visit (`auth.Guest`): scanning the QR shows a seller's tiles in a room, for
two hours, and opens nothing else of the account."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import cv2
import pytest

from . import synthetic as syn
from .people import PASSWORD, admin, anonymous, product, seller
from .test_api import _layer, _scene_room, client  # noqa: F401
from .test_phone_upload import _link, _phone, _state, clock  # noqa: F401  (clock: no links from another test)


@pytest.fixture()
def shop(client):  # noqa: F811
    """A seller with a tile, and the phone that scanned their QR."""
    from app.main import app

    phone = anonymous(app)
    link = _link(client)
    assert _phone(phone, "opened", link["code"]).json() == {"ok": True, "visit": True}
    return {"app": app, "pc": client, "phone": phone, "link": link, "tile": product(client)}


def _jpg() -> bytes:
    return cv2.imencode(".jpg", syn.make_room()[0])[1].tobytes()


def _upload(c, **data):
    return c.post("/api/rooms", files={"image": ("r.jpg", _jpg(), "image/jpeg")}, data=data)


def test_the_phone_lays_the_sellers_tiles_in_a_room_of_its_own(shop, monkeypatch):
    phone, tile = shop["phone"], shop["tile"]
    assert [m["id"] for m in phone.get("/api/marbles").json()] == [tile["id"]]
    assert phone.get(tile["image_url"]).status_code == 200
    _, room = _scene_room(phone, monkeypatch)
    assert room["mine"] is False  # nothing to keep as a preset
    r = phone.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(tile["id"], ["floor"])]})
    assert r.status_code == 200, r.text
    assert phone.get(r.json()["image_url"]).status_code == 200
    assert phone.get(f"/files/scans/{room['id']}/floor.png").status_code == 200
    r = phone.put(f"/api/rooms/{room['id']}/scan/surfaces/wall-1/splits",
                  json={"lines": [[100, 0, 100, 400]], "parts": {"+": tile["id"]}})
    assert r.status_code == 200, r.text
    # the room is the seller's too
    assert shop["pc"].get(f"/api/rooms/{room['id']}").status_code == 200


def test_the_account_says_whose_tiles_and_nothing_else(shop):
    me = shop["phone"].get("/api/auth/me").json()
    seller_me = shop["pc"].get("/api/auth/me").json()
    assert (me["role"], me["email"], me["phone"]) == ("guest", "", "")
    assert me["shop_name"] == seller_me["shop_name"] or me["shop_name"] == seller_me["display_name"]
    assert set(me) == set(seller_me) and seller_me["id"] not in me.values()


# What a guest may ask for; every other route that needs a session refuses it.
GUESTS = {
    "GET /api/auth/me", "GET /api/marbles", "POST /api/rooms", "GET /api/scan-queue/{ticket}",
    "GET /api/rooms/{room_id}", "GET /api/rooms/{room_id}/scan",
    "PUT /api/rooms/{room_id}/scan/surfaces/{surface_id}/splits", "POST /api/rooms/{room_id}/compose",
    "GET /api/rooms/{room_id}/surface-map", "GET /api/presets", "POST /api/presets/{room_id}/open",
    "GET /api/guest/room",
}
ASKS_FOR_NO_SESSION = {"/api/auth/signup", "/api/auth/login", "/api/auth/logout", "/api/health"}


def test_a_guest_is_refused_everywhere_else(shop):
    """A new route is closed to a guest until it is named here."""
    refused = 0
    for path, ops in shop["app"].openapi()["paths"].items():
        if not path.startswith("/api/") or path in ASKS_FOR_NO_SESSION:
            continue
        for method in ops:
            if method == "parameters":
                continue
            status = shop["phone"].request(method.upper(), path).status_code
            if f"{method.upper()} {path}" in GUESTS:
                assert status not in (401, 403), (method, path, status)
            else:
                assert status in (401, 403), (method, path, status)
                refused += 1
    assert refused >= 30


def test_a_guest_sees_no_other_room_and_no_other_tile(shop, monkeypatch):
    app, pc, phone = shop["app"], shop["pc"], shop["phone"]
    _, theirs = _scene_room(pc, monkeypatch)  # another customer's home
    pc.post(f"/api/rooms/{theirs['id']}/preset", json={"name": "Kitchen"})
    next_phone, link = anonymous(app), _link(pc)
    _phone(next_phone, "opened", link["code"])
    mine = _upload(phone).json()
    others_tile = product(seller(app, "b@example.com"))

    for who, room in ((phone, theirs), (next_phone, theirs), (next_phone, mine)):
        assert who.get(f"/api/rooms/{room['id']}").status_code == 404
        assert who.get(room["image_url"]).status_code == 404
        assert who.post(f"/api/rooms/{room['id']}/compose", json={"layers": []}).status_code in (404, 422)
    assert phone.get("/api/presets").json() == []
    assert phone.post(f"/api/presets/{theirs['id']}/open").status_code == 404
    assert phone.get(others_tile["image_url"]).status_code == 404


def test_the_admins_qr_does_not_make_an_admin(shop, monkeypatch):
    adm, phone = admin(shop["app"]), anonymous(shop["app"])
    _phone(phone, "opened", _link(adm)["code"])
    assert phone.get("/api/admin/sellers").status_code == 403
    assert phone.get("/api/marbles").json() == []
    assert phone.get(shop["tile"]["image_url"]).status_code == 404
    _, room = _scene_room(shop["pc"], monkeypatch)
    assert phone.get(f"/api/rooms/{room['id']}").status_code == 404


def test_a_guests_token_is_not_the_sellers(shop):
    token = shop["phone"].cookies["mv_guest"]
    thief = anonymous(shop["app"])
    assert thief.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    thief.cookies.set("mv_auth", token)
    assert thief.get("/api/auth/me").status_code == 401
    # nor the other way round
    other = anonymous(shop["app"])
    other.cookies.set("mv_guest", shop["pc"].cookies["mv_auth"])
    assert other.get("/api/auth/me").status_code == 401


def test_the_visit_ends(shop):
    from sqlmodel import select

    from app import models

    phone = shop["phone"]
    with models.session() as s:
        row = s.exec(select(models.AuthSession).where(models.AuthSession.guest)).one()
        left = row.expires_at - datetime.now(timezone.utc)
        assert timedelta(hours=1, minutes=59) < left <= timedelta(hours=2)
    # the seller changes the password: every session goes, the visits too
    r = shop["pc"].post("/api/auth/me/password",
                        json={"current_password": PASSWORD, "new_password": "another long password"})
    assert r.status_code == 200, r.text
    assert phone.get("/api/marbles").status_code == 401


def test_a_deactivated_sellers_visits_end(shop):
    adm = admin(shop["app"])
    seller_id = shop["pc"].get("/api/auth/me").json()["id"]
    adm.patch(f"/api/admin/sellers/{seller_id}", json={"is_active": False})
    assert shop["phone"].get("/api/marbles").status_code == 401


def test_signing_out_ends_the_visit(shop):
    token = shop["phone"].cookies["mv_guest"]
    assert shop["phone"].post("/api/auth/logout").status_code == 200
    again = anonymous(shop["app"])
    again.cookies.set("mv_guest", token)
    assert again.get("/api/auth/me").status_code == 401


def test_the_page_loaded_again_is_the_same_visit(shop):
    before = shop["phone"].get("/api/auth/me").json()["id"]
    _phone(shop["phone"], "opened", shop["link"]["code"])
    assert shop["phone"].get("/api/auth/me").json()["id"] == before


def test_a_phone_where_somebody_else_is_signed_in_stays_theirs(shop):
    other = seller(shop["app"], "b@example.com")
    assert _phone(other, "opened", _link(shop["pc"])["code"]).json() == {"ok": True, "visit": False}
    assert other.get("/api/marbles").json() == [] and "mv_guest" not in other.cookies


def test_the_photo_sent_to_the_computer_is_scanned_once_for_both(shop):
    pc, phone, link = shop["pc"], shop["phone"], shop["link"]
    assert phone.get("/api/guest/room").json() == {"room": None}
    assert _phone(phone, "photo", link["code"], _jpg()).status_code == 200
    assert _state(pc, link) == "arrived"
    visit = pc.get(f"/api/phone-upload/{link['id']}").json()["visit"]
    room = _upload(pc, visit=visit).json()

    theirs = phone.get("/api/guest/room").json()["room"]
    assert theirs["id"] != room["id"] and theirs["width"] == room["width"]
    assert phone.get(theirs["image_url"]).status_code == 200
    assert phone.get(f"/api/rooms/{room['id']}").status_code == 404  # the computer's stays the computer's


def test_a_demo_room_tried_since_does_not_hide_the_photo_sent(shop, monkeypatch):
    """The way back to the phone's own photo: what `/api/guest/room` is for."""
    phone, boss = shop["phone"], admin(shop["app"])
    _, demo = _scene_room(boss, monkeypatch)
    r = boss.put(f"/api/admin/demo-rooms/{demo['id']}", json={"name": "Kitchen", "category": "Kitchen", "everyone": True})
    assert r.status_code == 200, r.text
    assert phone.post(f"/api/presets/{demo['id']}/open").status_code == 200
    assert phone.get("/api/guest/room").json() == {"room": None}  # a demo room is no photo of theirs
    visit = phone.get("/api/auth/me").json()["id"]
    assert _upload(shop["pc"], visit=visit).status_code == 200
    photo = phone.get("/api/guest/room").json()["room"]["id"]
    assert phone.post(f"/api/presets/{demo['id']}/open").json()["id"] != photo
    assert phone.get("/api/guest/room").json()["room"]["id"] == photo


def test_a_visit_named_by_somebody_else_gets_nothing(shop):
    visit = shop["phone"].get("/api/auth/me").json()["id"]
    assert _upload(seller(shop["app"], "b@example.com"), visit=visit).status_code == 200
    assert _upload(shop["pc"], visit="not a visit").status_code == 200
    assert shop["phone"].get("/api/guest/room").json() == {"room": None}


def test_a_visit_has_so_many_uploads(shop, monkeypatch):
    from app.api import accounts

    monkeypatch.setattr(accounts, "_buckets", {})
    codes = [_upload(shop["phone"]).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]
    assert _upload(shop["pc"]).status_code == 200  # the seller has no such limit
