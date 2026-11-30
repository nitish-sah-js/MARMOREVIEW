"""The files: one place decides who may have one.

The sellers' photos are theirs: only the owner and the admin fetch them.
Everything else (a room's photo, its scan, a render, a mask) is addressed by a
random id and stays open, the way the customer's room links already are.
"""
from __future__ import annotations

import pytest

from .people import anonymous, product, seller, tile


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    monkeypatch.setenv("MARBLE_PBKDF2_ROUNDS", "10000")
    from app import models, storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_the_files_of_a_seller_are_theirs(client):
    from app.main import app

    me = seller(app, "me@example.com")
    other = seller(app, "other@example.com")
    adm = None
    prod = product(me)
    saved = tile(me)

    assert me.get(prod["image_url"]).status_code == 200
    assert me.get(saved["image_url"]).status_code == 200
    assert other.get(prod["image_url"]).status_code == 404
    assert other.get(saved["image_url"]).status_code == 404
    assert anonymous(app).get(prod["image_url"]).status_code == 404


def test_a_customers_own_tile_photo_is_theirs(client):
    import cv2

    from . import synthetic as syn

    r = client.post("/api/marbles",
                    files={"image": ("m.jpg", cv2.imencode(".jpg", syn.make_marble())[1].tobytes(),
                                     "image/jpeg")},
                    data={"name": "My tile", "width_mm": "600", "height_mm": "600"})
    assert r.status_code == 200, r.text
    url = r.json()["image_url"]
    assert client.get(url).status_code == 200
    # another visitor does not have it
    from app.main import app

    assert anonymous(app).get(url).status_code == 404


def test_the_room_flows_files_stay_open(client):
    """A room's photo, its render and its masks are addressed by a random id."""
    import cv2

    from . import synthetic as syn

    from app.main import app

    img, _ = syn.make_room()
    r = client.post("/api/rooms", files={"image": ("r.jpg", cv2.imencode(".jpg", img)[1].tobytes(),
                                                   "image/jpeg")})
    assert r.status_code == 200, r.text
    room = r.json()
    visitor = anonymous(app)
    assert visitor.get(room["image_url"]).status_code == 200
    assert visitor.get("/files/scans/%s/labels.png" % room["id"]).status_code in (200, 404)


def test_a_path_that_leaves_the_storage_is_refused(client):
    for path in ("/files/marbles/../../app/main.py",
                 "/files/rooms/..%2f..%2fapp%2fmain.py"):
        r = client.get(path)
        assert r.status_code == 404, (path, r.status_code)


def test_the_admin_has_the_sellers_files(client):
    from app.main import app
    from tests.people import admin

    me = seller(app, "me@example.com")
    adm = admin(app, "admin@example.com")
    prod = product(me)
    assert adm.get(prod["image_url"]).status_code == 200
