"""Preset rooms, and what is kept of every room for the admin.

A seller saves a room as a preset and starts from it again; the admin makes a preset
every seller has. Picking one always opens a copy of its own, so a preset never changes
under the next person. Every room keeps which tiles were laid on it and its last
finished picture: the seller has no list of them, the admin has.
"""
from __future__ import annotations

from .test_api import _layer, _post_marble, _scene_room, client  # noqa: F401  (client: a signed-in seller)


def _preset(client, monkeypatch, name="Kitchen"):
    """A scanned room of the caller's, saved as a preset."""
    _, room = _scene_room(client, monkeypatch)
    r = client.post(f"/api/rooms/{room['id']}/preset", json={"name": name})
    assert r.status_code == 200, r.text
    return room


def _others(app):
    from tests.people import admin, seller

    return seller(app, "other@example.com"), admin(app, "admin@example.com")


# ------------------------------------------------------------------ a seller's own presets


def test_a_seller_saves_a_room_as_a_preset_and_finds_it_in_their_list(client, monkeypatch):
    from app.main import app

    room = _preset(client, monkeypatch, "  Kitchen with an island ")
    other, _ = _others(app)

    mine = client.get("/api/presets").json()
    assert [(p["id"], p["name"], p["shared"]) for p in mine] == [(room["id"], "Kitchen with an island", False)]
    assert (mine[0]["width"], mine[0]["height"]) == (room["width"], room["height"])
    assert client.get(mine[0]["image_url"]).status_code == 200
    # it is nobody else's
    assert other.get("/api/presets").json() == []
    assert other.post(f"/api/presets/{room['id']}/open").status_code == 404
    assert other.post(f"/api/rooms/{room['id']}/preset", json={"name": "Mine now"}).status_code == 404
    # and a preset has a name
    assert client.post(f"/api/rooms/{room['id']}/preset", json={"name": "   "}).status_code == 422


def test_opening_a_preset_gives_a_copy_of_its_own(client, monkeypatch):
    """The copy has the preset's photo, scan, depth points and lighting, with no scan
    run again; what is done to it leaves the preset as it was."""
    from app import models, storage
    from app.pipeline import scan

    room = _preset(client, monkeypatch)
    storage.put_bytes("scans", f"{room['id']}/shading.npy", b"the lighting map")

    r = client.post(f"/api/presets/{room['id']}/open")
    assert r.status_code == 200, r.text
    copy = r.json()
    assert copy["id"] != room["id"]
    assert (copy["width"], copy["height"]) == (room["width"], room["height"])
    assert copy["scan"]["status"] == "ok"
    assert [s["id"] for s in copy["scan"]["surfaces"]] == [s["id"] for s in room["scan"]["surfaces"]]
    assert client.get(copy["image_url"]).content == client.get(room["image_url"]).content
    assert storage.path("geometry", f"{copy['id']}.npz").exists()
    assert storage.path("scans", f"{copy['id']}/shading.npy").read_bytes() == b"the lighting map"
    with models.session() as s:
        row = s.get(models.Room, copy["id"])
    assert (row.copied_from, row.preset) == (room["id"], "none")
    # the copy is a room like any other: it is not in the list
    assert [p["id"] for p in client.get("/api/presets").json()] == [room["id"]]

    # a wall of the copy is split: the preset's own scan does not know
    r = client.put(f"/api/rooms/{copy['id']}/scan/surfaces/wall-1/splits",
                   json={"lines": [[100, 0, 100, 400]], "parts": {}})
    assert r.status_code == 200, r.text
    assert next(x for x in scan.load_scan(copy["id"]).surfaces if x.id == "wall-1").splits
    assert not next(x for x in scan.load_scan(room["id"]).surfaces if x.id == "wall-1").splits


def test_a_preset_can_be_taken_off_the_list(client, monkeypatch):
    room = _preset(client, monkeypatch)

    assert client.delete(f"/api/rooms/{room['id']}/preset").status_code == 200
    assert client.get("/api/presets").json() == []
    assert client.post(f"/api/presets/{room['id']}/open").status_code == 404  # it is a room again
    assert client.get(f"/api/rooms/{room['id']}").status_code == 200  # and still there


# ------------------------------------------------------------------ the admin's shared presets


def test_a_preset_the_admin_makes_is_every_sellers(client, monkeypatch):
    """The admin makes it from any room; it is a copy, so the room it came from stays
    its seller's and nobody can change the preset itself but the admin."""
    from app.main import app

    _, room = _scene_room(client, monkeypatch)
    other, adm = _others(app)

    assert client.post(f"/api/admin/rooms/{room['id']}/preset", json={"name": "x"}).status_code == 403
    r = adm.post(f"/api/admin/rooms/{room['id']}/preset", json={"name": "Showroom kitchen"})
    assert r.status_code == 200, r.text
    shared = r.json()
    assert shared["id"] != room["id"] and shared["shared"] is True

    for someone in (client, other):
        listed = someone.get("/api/presets").json()
        assert [(p["id"], p["name"], p["shared"]) for p in listed] == [(shared["id"], "Showroom kitchen", True)]
        assert someone.get(listed[0]["image_url"]).status_code == 200  # its photo, to pick it by
        # the preset itself is not theirs to open as a room, to change or to take off the list
        assert someone.get(f"/api/rooms/{shared['id']}").status_code == 404
        assert someone.delete(f"/api/rooms/{shared['id']}/preset").status_code == 404
    # but anybody starts from it, in a copy of their own
    r = other.post(f"/api/presets/{shared['id']}/open")
    assert r.status_code == 200, r.text
    assert other.get(f"/api/rooms/{r.json()['id']}").status_code == 200
    assert client.get(f"/api/rooms/{r.json()['id']}").status_code == 404
    # and the admin takes it off again
    assert adm.delete(f"/api/rooms/{shared['id']}/preset").status_code == 200
    assert other.get("/api/presets").json() == []


# ------------------------------------------------------------------ what is kept of every room


def _lay(client, rid, marble, surface="floor", **look):
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [{**_layer(marble["id"], [surface]), **look}]})
    assert r.status_code == 200, r.text
    return r.json()


def _uses(rid) -> list[tuple[str, str, str]]:
    from sqlmodel import select

    from app import models

    with models.session() as s:
        rows = s.exec(select(models.TileUse).where(models.TileUse.room_id == rid).order_by(models.TileUse.at)).all()
    return [(u.surface, u.marble_id, u.marble_name) for u in rows]


def test_a_tile_laid_on_a_room_is_recorded_once(client, monkeypatch):
    """Which tile, on which surface, by whom: once, however often its joints or its
    direction are changed afterwards."""
    from sqlmodel import select

    from app import models

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    white = _post_marble(client, name="White").json()
    grey = _post_marble(client, name="Grey").json()

    _lay(client, rid, white)
    _lay(client, rid, white, grout_mm=4.0)
    _lay(client, rid, white, rotation_deg=45.0)
    assert _uses(rid) == [("floor", white["id"], "White")]

    _lay(client, rid, grey)
    _lay(client, rid, white, surface="wall-1")
    assert _uses(rid) == [("floor", white["id"], "White"), ("floor", grey["id"], "Grey"),
                          ("wall", white["id"], "White")]
    with models.session() as s:
        who = {u.owner_id for u in s.exec(select(models.TileUse)).all()}
    assert who == {client.get("/api/auth/me").json()["id"]}


def test_the_last_finished_picture_is_kept_and_the_ones_before_go(client, monkeypatch):
    from app import models, storage
    from app.api import compose as compose_api

    monkeypatch.setattr(compose_api.room_record, "GRACE_S", 0.0)  # (a picture just shown is not pulled away)
    _, room = _scene_room(client, monkeypatch)
    marble = _post_marble(client).json()

    first = _lay(client, room["id"], marble)["image_url"]
    second = _lay(client, room["id"], marble, grout_mm=4.0)["image_url"]

    name = second.split("/files/renders/", 1)[1]
    with models.session() as s:
        assert s.get(models.Room, room["id"]).last_render == name
    assert storage.path("renders", name).exists()
    assert not storage.path("renders", first.split("/files/renders/", 1)[1]).exists()


def test_the_admins_rooms_say_whose_they_are_and_what_was_laid(client, monkeypatch):
    from app.main import app

    _, room = _scene_room(client, monkeypatch)
    marble = _post_marble(client, name="White").json()
    picture = _lay(client, room["id"], marble)["image_url"]
    other, adm = _others(app)

    assert client.get("/api/admin/rooms").status_code == 403  # a seller has no list of rooms
    row = next(r for r in adm.get("/api/admin/rooms").json()["rooms"] if r["id"] == room["id"])
    assert row["seller"] == "the-tests@example.com"
    assert row["tiles"] == [{"surface": "floor", "name": "White"}]
    assert row["last_render_url"] == picture and adm.get(picture).status_code == 200
    assert (row["preset"], row["preset_name"]) == ("none", "")


def test_the_admin_sees_which_tiles_are_tried_most(client, monkeypatch):
    from app.main import app

    white = _post_marble(client, name="White").json()
    grey = _post_marble(client, name="Grey").json()
    for tiles in ((white, grey), (white,)):
        _, room = _scene_room(client, monkeypatch)
        for tile in tiles:
            _lay(client, room["id"], tile)
    _, adm = _others(app)

    assert client.get("/api/admin/tile-use").status_code == 403
    tried = adm.get("/api/admin/tile-use").json()
    assert [(t["name"], t["rooms"], t["seller"]) for t in tried] == [
        ("White", 2, "the-tests@example.com"), ("Grey", 1, "the-tests@example.com")]
    assert tried[0]["marble_id"] == white["id"]
