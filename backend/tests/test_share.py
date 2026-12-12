"""A room shown to a customer: the share link (`app/api/share.py`).

A share grants exactly its room and the products it names: composing that room with
them, splitting its surfaces with them, their photos. Not another room, not another
product, not the seller's catalogue, library or history. A forged token, or none, is
refused exactly as today.
"""
from __future__ import annotations

import pytest

from . import synthetic as syn
from .people import anonymous, admin, product, seller
from .test_api import _layer, _StubEstimator, _StubLabeler

import cv2


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    monkeypatch.setenv("MARBLE_PBKDF2_ROUNDS", "10000")
    from app import models, storage
    from app.pipeline import depth, intrinsic, labels, segment

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    monkeypatch.setattr(segment, "_segmenter", None)
    monkeypatch.setattr(depth, "_estimator", None)
    monkeypatch.setattr(depth, "_failed", False)
    monkeypatch.setattr(labels, "_labeler", None)
    monkeypatch.setattr(labels, "_failed", False)
    monkeypatch.setattr(intrinsic, "_decomposer", None)
    monkeypatch.setattr(intrinsic, "_failed", False)
    from fastapi.testclient import TestClient

    from app.main import app
    from app.products import product_texture

    product_texture.cache_clear()
    return TestClient(app)


def _room(client, monkeypatch) -> dict:
    """A scanned room (a ray-cast scene: a floor and walls)."""
    from app.pipeline import depth, labels

    s = syn.Scene(yaw_deg=30, side_wall_x=-2000.0)
    monkeypatch.setattr(labels, "get_labeler", lambda: _StubLabeler(s.labels))
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator(s.geometry(stride=4)))
    png = cv2.imencode(".png", s.image)[1].tobytes()
    r = client.post("/api/rooms", files={"image": ("r.png", png, "image/png")})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture()
def shop(client, monkeypatch):
    """Seller A with two products (P shared, Q not), seller B with one, two rooms, and
    A's share of room 1 with P."""
    from app.main import app

    a = seller(app, "a@example.com")
    b = seller(app, "b@example.com")
    p = product(a, name="Shared", surfaces="floor,wall")
    q = product(a, name="Private", surfaces="floor,wall")
    pb = product(b, name="B's own", surfaces="floor,wall")
    room1, room2 = _room(client, monkeypatch), _room(client, monkeypatch)
    r = a.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": [p["id"]]})
    assert r.status_code == 200, r.text
    share = r.json()
    assert share["room_id"] == room1["id"] and share["marble_ids"] == [p["id"]]
    assert len(share["token"]) >= 40
    return {"app": app, "a": a, "b": b, "p": p, "q": q, "pb": pb, "room1": room1, "room2": room2,
            "token": share["token"]}


def _compose(c, room, marble_id, **kw):
    return c.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(marble_id, ["floor"], **kw)]})


def _split(c, room, marble_id):
    return c.put(f"/api/rooms/{room['id']}/scan/surfaces/floor/splits",
                 json={"lines": [[100, 50, 120, 400]], "parts": {"+": marble_id, "-": None}})


def _photo(c, product_row):
    return c.get(product_row["image_url"])


def test_a_visitor_with_the_share_sees_the_room_and_its_products(shop):
    p, q, room1 = shop["p"], shop["q"], shop["room1"]
    visitor = anonymous(shop["app"])
    # before the link is opened: nothing, as today
    assert _compose(visitor, room1, p["id"]).status_code == 404
    assert _photo(visitor, p).status_code == 404
    assert visitor.get(f"/api/rooms/{room1['id']}/shared").json() == []

    r = visitor.post("/api/shares/open", json={"token": shop["token"]})
    assert r.status_code == 200, r.text
    opened = r.json()
    assert opened["room_id"] == room1["id"]
    assert [m["id"] for m in opened["products"]] == [p["id"]]
    shown = opened["products"][0]
    assert shown["owner_id"] is None  # not whose it is
    assert {"name", "width_mm", "height_mm", "surfaces", "image_url"} <= set(shown)
    assert [m["id"] for m in visitor.get(f"/api/rooms/{room1['id']}/shared").json()] == [p["id"]]

    # that room, those products: any look, the slab override, a split
    assert _compose(visitor, room1, p["id"]).status_code == 200
    assert _compose(visitor, room1, p["id"], layout="staggered", rotation_deg=45, grout_mm=5,
                    finish="matte").status_code == 200
    assert _split(visitor, room1, p["id"]).status_code == 200
    assert _photo(visitor, p).status_code == 200


def test_a_share_grants_nothing_beyond_its_room_and_products(shop):
    p, q, room1, room2 = shop["p"], shop["q"], shop["room1"], shop["room2"]
    visitor = anonymous(shop["app"])
    assert visitor.post("/api/shares/open", json={"token": shop["token"]}).status_code == 200

    # another product of the same seller: not on this room, not its photo
    assert _compose(visitor, room1, q["id"]).status_code == 404
    assert _split(visitor, room1, q["id"]).status_code == 404
    assert _photo(visitor, q).status_code == 404
    assert _photo(visitor, shop["pb"]).status_code == 404
    # the shared product on another room
    assert _compose(visitor, room2, p["id"]).status_code == 404
    assert _split(visitor, room2, p["id"]).status_code == 404
    assert visitor.get(f"/api/rooms/{room2['id']}/shared").json() == []
    # the catalogue, the product by its id, the library, the history, the account
    assert visitor.get("/api/marbles").json() == []
    assert visitor.get(f"/api/marbles/{p['id']}").status_code == 404
    assert visitor.put(f"/api/marbles/{p['id']}", json={"name": "mine"}).status_code == 401
    assert visitor.get("/api/seller/tiles").status_code == 401
    assert visitor.get("/api/seller/history").status_code == 401
    assert visitor.get("/api/auth/me").status_code == 401


def test_a_forged_token_is_no_token(shop):
    p, room1 = shop["p"], shop["room1"]
    for forged in ("x" * 43, shop["token"][:-1] + ("A" if shop["token"][-1] != "A" else "B"), "short", "a.b"):
        visitor = anonymous(shop["app"])
        r = visitor.post("/api/shares/open", json={"token": forged})
        assert r.status_code == 404, forged
        assert "mv_share" not in r.cookies
        assert _compose(visitor, room1, p["id"]).status_code == 404
        assert _photo(visitor, p).status_code == 404
    # a cookie made up by hand, with or without a real token's neighbour
    visitor = anonymous(shop["app"])
    visitor.cookies.set("mv_share", "x" * 43 + "." + "y" * 43)
    assert _compose(visitor, room1, p["id"]).status_code == 404
    assert _photo(visitor, p).status_code == 404
    assert visitor.get(f"/api/rooms/{room1['id']}/shared").json() == []


def test_only_a_signed_in_seller_shares_and_only_their_own_products(shop):
    a, b, p, pb, room1 = shop["a"], shop["b"], shop["p"], shop["pb"], shop["room1"]
    visitor = anonymous(shop["app"])
    assert visitor.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": [p["id"]]}).status_code == 401
    # another seller's product: 404, as any product that is not theirs
    assert b.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": [p["id"]]}).status_code == 404
    assert b.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": [pb["id"], p["id"]]}).status_code == 404
    assert a.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": ["0123456789abcdef"]}).status_code == 404
    assert a.post("/api/rooms/0123456789abcdef/shares", json={"marble_ids": [p["id"]]}).status_code == 404
    assert a.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": []}).status_code == 422
    # a customer's own upload is not the seller's to hand out, not even the admin's
    adm = admin(shop["app"], "admin@example.com")
    own = visitor.post("/api/marbles", files={"image": ("m.jpg", cv2.imencode(".jpg", syn.make_marble())[1].tobytes(),
                                                        "image/jpeg")},
                       data={"name": "Mine", "width_mm": "600", "height_mm": "600"}).json()
    assert adm.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": [own["id"]]}).status_code == 404
    # the admin may share any seller's product
    assert adm.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": [pb["id"]]}).status_code == 200


def test_a_signed_in_seller_who_opens_the_link_sees_it_too(shop):
    b, p, room1 = shop["b"], shop["p"], shop["room1"]
    assert _compose(b, room1, p["id"]).status_code == 404
    assert b.post("/api/shares/open", json={"token": shop["token"]}).status_code == 200
    assert _compose(b, room1, p["id"]).status_code == 200
    # it is not in their catalogue, and they cannot change it
    assert p["id"] not in [m["id"] for m in b.get("/api/marbles").json()]
    assert b.put(f"/api/marbles/{p['id']}", json={"name": "mine"}).status_code == 404
    assert b.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": [p["id"]]}).status_code == 404


def test_the_split_tiles_already_on_the_room_join_the_share(shop):
    a, p, q, room1 = shop["a"], shop["p"], shop["q"], shop["room1"]
    assert _split(a, room1, q["id"]).status_code == 200  # the seller split the floor with Q
    r = a.post(f"/api/rooms/{room1['id']}/shares", json={"marble_ids": [p["id"]]})
    assert r.json()["marble_ids"] == [p["id"], q["id"]]
    visitor = anonymous(shop["app"])
    assert visitor.post("/api/shares/open", json={"token": r.json()["token"]}).status_code == 200
    assert _split(visitor, room1, q["id"]).status_code == 200  # the customer may save the split again


def test_a_browser_holds_several_shares(shop):
    a, p, q, room1, room2 = shop["a"], shop["p"], shop["q"], shop["room1"], shop["room2"]
    second = a.post(f"/api/rooms/{room2['id']}/shares", json={"marble_ids": [q["id"]]}).json()["token"]
    visitor = anonymous(shop["app"])
    assert visitor.post("/api/shares/open", json={"token": shop["token"]}).status_code == 200
    assert visitor.post("/api/shares/open", json={"token": second}).status_code == 200
    assert _compose(visitor, room1, p["id"]).status_code == 200
    assert _compose(visitor, room2, q["id"]).status_code == 200
    # still each on its own room
    assert _compose(visitor, room1, q["id"]).status_code == 404
    assert _compose(visitor, room2, p["id"]).status_code == 404


def test_a_deactivated_sellers_links_stop_working(shop):
    from app import models
    from app.models import User
    from sqlmodel import select

    visitor = anonymous(shop["app"])
    assert visitor.post("/api/shares/open", json={"token": shop["token"]}).status_code == 200
    with models.session() as s:
        user = s.exec(select(User).where(User.email == "a@example.com")).one()
        user.is_active = False
        s.add(user)
        s.commit()
    assert _compose(visitor, shop["room1"], shop["p"]["id"]).status_code == 404
    assert _photo(visitor, shop["p"]).status_code == 404
    assert anonymous(shop["app"]).post("/api/shares/open", json={"token": shop["token"]}).status_code == 404


def test_only_the_tokens_hash_is_stored(shop):
    from app import models
    from app.models import RoomShare
    from sqlmodel import select

    with models.session() as s:
        rows = s.exec(select(RoomShare)).all()
    assert rows and all(shop["token"] not in (r.token_hash, r.marble_ids, r.room_id) for r in rows)
