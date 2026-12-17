"""The files: one place decides who may have one.

The sellers' photos are theirs: only the owner and the admin fetch them.
Everything else (a room's photo, its scan, a render, a mask) is addressed by a
random id and stays open, the way the customer's room links already are.
"""
from __future__ import annotations

import pytest

from .people import anonymous, product, seller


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


def test_the_files_of_a_seller_are_theirs(client):
    from app.main import app

    me = seller(app, "me@example.com")
    other = seller(app, "other@example.com")
    prod = product(me)

    assert me.get(prod["image_url"]).status_code == 200
    assert other.get(prod["image_url"]).status_code == 404
    assert anonymous(app).get(prod["image_url"]).status_code == 404


def test_a_saved_tiles_photo_left_on_the_disk_is_served_to_nobody(client):
    """The saved-tile library is gone, and its photos were sellers' own: a file of it
    that a disk still holds must not come out as one of the open kinds."""
    from app import storage
    from app.main import app
    from tests.people import admin

    storage.put_bytes("tiles", "0123456789abcdef.jpg", b"\xff\xd8 a seller's photo \xff\xd9")
    for someone in (anonymous(app), seller(app, "me@example.com"), admin(app, "admin@example.com")):
        assert someone.get("/files/tiles/0123456789abcdef.jpg").status_code == 404


def test_a_rooms_files_are_its_owners(client):
    """A room's photo, its scan and what was drawn on it go to the seller who uploaded
    it and to the admin: the random id in the address is not a key."""
    import cv2

    from . import synthetic as syn

    from app import storage
    from app.main import app
    from tests.people import admin

    me, other, adm = seller(app, "me@example.com"), seller(app, "other@example.com"), admin(app, "admin@example.com")
    img, _ = syn.make_room()
    r = me.post("/api/rooms", files={"image": ("r.jpg", cv2.imencode(".jpg", img)[1].tobytes(), "image/jpeg")})
    assert r.status_code == 200, r.text
    room = r.json()
    storage.put_bytes("scans", f"{room['id']}/floor.png", b"an alpha")
    storage.put_bytes("renders", f"{room['id']}/0123456789abcdef.jpg", b"a render")

    for url in (room["image_url"], f"/files/scans/{room['id']}/floor.png",
                f"/files/renders/{room['id']}/0123456789abcdef.jpg"):
        assert me.get(url).status_code == 200, url
        assert adm.get(url).status_code == 200, url
        assert other.get(url).status_code == 404, url
        assert anonymous(app).get(url).status_code == 404, url


def test_what_no_page_asks_for_is_the_admins_alone(client):
    """The masks, the depth points, the training log, a render of no room: nothing in
    the browser fetches them, so nobody but the admin gets them."""
    from app import storage
    from app.main import app
    from tests.people import admin

    me, adm = seller(app, "me@example.com"), admin(app, "admin@example.com")
    storage.put_bytes("masks", "0123456789abcdef.png", b"a mask")
    storage.put_bytes("training", "sellers/someone/edits.jsonl", b"{}")
    storage.put_bytes("renders", "0123456789abcdef.jpg", b"a render from before rooms had owners")
    for url in ("/files/masks/0123456789abcdef.png", "/files/training/sellers/someone/edits.jsonl",
                "/files/renders/0123456789abcdef.jpg"):
        assert me.get(url).status_code == 404, url
        assert anonymous(app).get(url).status_code == 404, url
        assert adm.get(url).status_code == 200, url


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


def test_a_file_is_never_kept_by_a_cache_on_the_way(client):
    """A proxy in front of the app (Cloudflare) keeps every .jpg and .png it is not told
    to leave alone, and would give a seller's photo to whoever asks next, without asking
    here. A refusal is not kept either, or the owner would be refused after a stranger."""
    from app.main import app

    me = seller(app, "me@example.com")
    prod = product(me)
    for someone, status in ((me, 200), (anonymous(app), 404)):
        r = someone.get(prod["image_url"])
        assert r.status_code == status
        assert r.headers["cache-control"] == "private, no-cache"


def test_the_browser_may_keep_its_copy_but_asks_first(client):
    """The copy a browser has is confirmed without sending the photo again - to who may
    have it only."""
    from app.main import app

    me = seller(app, "me@example.com")
    prod = product(me)
    tag = me.get(prod["image_url"]).headers["etag"]
    for sent in (tag, f"W/{tag}"):  # a proxy may weaken the tag
        r = me.get(prod["image_url"], headers={"If-None-Match": sent})
        assert (r.status_code, r.content) == (304, b"")
        assert r.headers["cache-control"] == "private, no-cache"
    assert me.get(prod["image_url"], headers={"If-None-Match": '"another"'}).status_code == 200
    assert anonymous(app).get(prod["image_url"], headers={"If-None-Match": tag}).status_code == 404


def test_an_answer_of_the_api_is_kept_nowhere(client):
    from app.main import app

    me = seller(app, "me@example.com")
    assert me.get("/api/auth/me").headers["cache-control"] == "no-store"
    assert anonymous(app).get("/api/marbles").headers["cache-control"] == "no-store"
