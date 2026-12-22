"""The isolation: a seller sees their own catalogue and nobody else's.

Every endpoint that takes an id from the client re-checks the owner, and an id
that is not yours answers 404 (not 403), so an id cannot be probed for
existence. The same goes for the photos: the metadata may be hidden while the
image bytes are still served, so the files are checked too.
"""
from __future__ import annotations

import pytest

from .people import admin, anonymous, product, seller


@pytest.fixture()
def client(tmp_path, monkeypatch, database):
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    monkeypatch.setenv("MARBLE_PBKDF2_ROUNDS", "10000")
    from app import storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture()
def two_sellers(client):
    """Two sellers (the first with a product), the admin and a visitor."""
    from app.main import app

    a = seller(app, "a@example.com")
    b = seller(app, "b@example.com")
    adm = admin(app, "admin@example.com")
    return {
        "a": a,
        "b": b,
        "admin": adm,
        "visitor": anonymous(app),
        "product_a": product(a),
    }


def test_a_seller_does_not_see_another_sellers_catalogue(two_sellers):
    a, b = two_sellers["a"], two_sellers["b"]
    assert [m["id"] for m in b.get("/api/marbles").json()] == []
    assert [m["id"] for m in a.get("/api/marbles").json()] == [two_sellers["product_a"]["id"]]


def test_a_seller_cannot_read_another_sellers_product(two_sellers):
    b = two_sellers["b"]
    pid = two_sellers["product_a"]["id"]
    assert b.get(f"/api/marbles/{pid}").status_code == 404
    assert b.put(f"/api/marbles/{pid}", json={"name": "mine now"}).status_code == 404
    assert b.delete(f"/api/marbles/{pid}").status_code == 404
    assert b.post(f"/api/marbles/{pid}/photo",
                  files={"image": ("m.jpg", b"\xff\xd8\xff\xd9", "image/jpeg")}).status_code == 404


def test_a_seller_cannot_fetch_another_sellers_photos(two_sellers):
    """The bytes, not just the metadata: the photos are the catalogue."""
    b = two_sellers["b"]
    product_url = two_sellers["product_a"]["image_url"]
    assert b.get(product_url).status_code == 404
    # and the owner's own photo comes through
    assert two_sellers["a"].get(product_url).status_code == 200


def test_the_admin_sees_every_sellers_catalogue(two_sellers):
    adm = two_sellers["admin"]
    pid = two_sellers["product_a"]["id"]
    # the admin's own listing holds the admin's own products
    assert adm.get("/api/marbles").json() == []
    assert adm.get(f"/api/marbles/{pid}").status_code == 200
    assert adm.get(two_sellers["product_a"]["image_url"]).status_code == 200
    # and the admin's own views hold everything
    assert pid in {m["id"] for m in adm.get("/api/admin/marbles").json()}
    sellers = adm.get("/api/admin/sellers").json()
    assert {s["email"] for s in sellers} == {"a@example.com", "b@example.com", "admin@example.com"}


def test_the_admin_may_act_on_any_sellers_product(two_sellers):
    """The admin has every option a seller has, on any seller's catalogue."""
    adm = two_sellers["admin"]
    pid = two_sellers["product_a"]["id"]
    r = adm.put(f"/api/marbles/{pid}", json={"name": "renamed by the admin"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "renamed by the admin"
    assert two_sellers["a"].get(f"/api/marbles/{pid}").json()["name"] == "renamed by the admin"


def test_a_visitor_sees_nothing_of_the_sellers(two_sellers):
    visitor = two_sellers["visitor"]
    pid = two_sellers["product_a"]["id"]
    assert visitor.get("/api/marbles").status_code == 401
    assert visitor.get(f"/api/marbles/{pid}").status_code == 401
    assert visitor.get(two_sellers["product_a"]["image_url"]).status_code == 404
    assert visitor.get("/api/admin/marbles").status_code == 401


def test_a_seller_may_not_reach_the_admin_views(two_sellers):
    b = two_sellers["b"]
    assert b.get("/api/admin/marbles").status_code == 403
    assert b.get("/api/admin/sellers").status_code == 403
    assert b.get("/api/admin/training").status_code == 403


def test_an_owner_id_in_the_body_is_ignored(two_sellers):
    """The owner comes from the session, never from the request."""
    import cv2

    from . import synthetic as syn

    a = two_sellers["a"]
    r = a.post("/api/marbles",
               files={"image": ("m.jpg", cv2.imencode(".jpg", syn.make_marble())[1].tobytes(),
                                "image/jpeg")},
               data={"name": "Mine", "width_mm": "600", "height_mm": "600",
                     "owner_id": "somebody-else"})
    assert r.status_code == 200, r.text
    assert r.json()["owner_id"] != "somebody-else"
    # and the product belongs to the seller that made it
    assert r.json()["id"] in {m["id"] for m in a.get("/api/marbles").json()}


def test_a_seller_cannot_lay_another_sellers_product_in_a_room(two_sellers):
    """The room flow may only use a product the caller may see."""
    b = two_sellers["b"]
    pid = two_sellers["product_a"]["id"]
    r = b.post("/api/render", json={"room_id": "nope", "mask_id": "0" * 16,
                                    "marble_id": pid, "quad": [[0, 0], [10, 0], [10, 10], [0, 10]],
                                    "quad_width_mm": 600})
    assert r.status_code == 404


# The way in, and the check that the server is up: all a visitor may ask for.
OPEN_ROUTES = {"/api/auth/signup", "/api/auth/login", "/api/auth/logout", "/api/health"}


def test_every_route_but_the_way_in_needs_a_session(two_sellers):
    """The guard: nobody does anything without an account, so a new endpoint without a
    session check fails this test."""
    from app.main import app

    visitor = two_sellers["visitor"]
    probed = 0
    for path, ops in app.openapi()["paths"].items():
        if path.startswith("/api/") and path not in OPEN_ROUTES:
            # every method of the path: a GET that asks for a session says nothing
            # about the POST or the DELETE beside it
            for method in ops:
                if method == "parameters":
                    continue
                r = visitor.request(method.upper(), path)
                assert r.status_code in (401, 403), (path, method, r.status_code)
                probed += 1
    # not an empty pass: were the prefixes renamed, nothing above would be asked
    # (33 routes when this was written)
    assert probed >= 33, f"only {probed} routes were found"


def _room(client) -> dict:
    """A room the caller uploaded."""
    import cv2

    from . import synthetic as syn

    img, _ = syn.make_room()
    r = client.post("/api/rooms", files={"image": ("r.jpg", cv2.imencode(".jpg", img)[1].tobytes(), "image/jpeg")})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_room_is_its_sellers_and_the_admins(two_sellers):
    """Somebody else's room answers 404 on every route that takes its id, like a room
    that is not there: the id is not a key."""
    a, b, adm = two_sellers["a"], two_sellers["b"], two_sellers["admin"]
    room = _room(a)
    rid = room["id"]
    own = product(b)["id"]  # the other seller's own tile: it is the room that is not theirs
    quad = [[0, 0], [10, 0], [10, 10], [0, 10]]
    asked = [
        ("GET", f"/api/rooms/{rid}", None),
        ("GET", f"/api/rooms/{rid}/scan", None),
        ("GET", f"/api/rooms/{rid}/surface-map", None),
        ("POST", f"/api/rooms/{rid}/compose", {"layers": [{"surface_ids": ["floor"], "marble_id": own}]}),
        ("POST", f"/api/rooms/{rid}/segment", {"points": [[700, 650]], "labels": [1]}),
        ("POST", f"/api/rooms/{rid}/segment/loop", {"polygon": [[0, 0], [50, 0], [50, 50]], "mode": "redraw"}),
        ("POST", f"/api/rooms/{rid}/segment/edge", {"line": [0, 0, 50, 50], "base_mask_id": "0" * 16}),
        ("POST", f"/api/rooms/{rid}/scan/surfaces/floor/selection", None),
        ("POST", f"/api/rooms/{rid}/scan/surfaces",
         {"kind": "floor", "mask_id": "0" * 16, "quad": quad, "quad_width_mm": 600}),
        ("PUT", f"/api/rooms/{rid}/scan/surfaces/floor/splits", {"lines": [], "parts": {}}),
        ("DELETE", f"/api/rooms/{rid}/scan/surfaces/floor", None),
        ("POST", "/api/render", {"room_id": rid, "mask_id": "0" * 16, "marble_id": own, "quad": quad,
                                 "quad_width_mm": 600}),
    ]
    for method, path, body in asked:
        r = b.request(method, path, json=body)
        assert r.status_code == 404, (method, path, r.status_code, r.text[:120])
    # the owner and the admin have it
    assert a.get(f"/api/rooms/{rid}").status_code == 200
    assert adm.get(f"/api/rooms/{rid}").status_code == 200
    # and the photo is the room's
    assert b.get(room["image_url"]).status_code == 404
    assert two_sellers["visitor"].get(room["image_url"]).status_code == 404
    assert a.get(room["image_url"]).status_code == 200
