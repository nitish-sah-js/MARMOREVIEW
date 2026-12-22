"""The admin's demo rooms: made and corrected once, given to the sellers the admin chooses,
and started from in a copy, with no model run."""
from __future__ import annotations

import pytest

from .test_api import _post_marble, _scene_room, client  # noqa: F401  (client: a signed-in seller)


@pytest.fixture()
def people(client):  # noqa: F811
    from app.main import app
    from tests.people import admin, seller

    return {"a": client, "b": seller(app, "other@example.com"), "admin": admin(app)}


def _id(c) -> str:
    return c.get("/api/auth/me").json()["id"]


def _demo(adm, monkeypatch, name="Island kitchen", category="Kitchen", everyone=False) -> str:
    """A room the admin uploaded, made a demo room."""
    _, room = _scene_room(adm, monkeypatch)
    r = adm.put(f"/api/admin/demo-rooms/{room['id']}", json={"name": name, "category": category, "everyone": everyone})
    assert r.status_code == 200, r.text
    return room["id"]


def _give(adm, who, *rooms):
    return adm.put(f"/api/admin/sellers/{_id(who)}/demo-rooms", json={"room_ids": list(rooms)})


def _seen(c) -> list[str]:
    return [p["id"] for p in c.get("/api/presets").json()]


def test_a_demo_room_is_the_sellers_it_was_given_to(people, monkeypatch):
    a, b, adm = people["a"], people["b"], people["admin"]
    room = _demo(adm, monkeypatch)
    photo = adm.get(f"/api/rooms/{room}").json()["image_url"]
    assert _seen(a) == _seen(b) == []  # nobody's yet: the admin is still at it
    assert a.get(photo).status_code == 404

    assert _give(adm, a, room).status_code == 200
    [mine] = a.get("/api/presets").json()
    assert (mine["id"], mine["name"], mine["category"], mine["shared"]) == (room, "Island kitchen", "Kitchen", True)
    assert a.get(photo).status_code == 200
    # the id of a room that was not given is not a key
    assert _seen(b) == []
    assert b.get(photo).status_code == 404
    assert b.post(f"/api/presets/{room}/open").status_code == 404
    # nor is a demo room itself the seller's to open or to take away
    assert a.get(f"/api/rooms/{room}").status_code == 404
    assert a.delete(f"/api/rooms/{room}/preset").status_code == 404

    [row] = adm.get("/api/admin/demo-rooms").json()
    assert (row["sellers"], row["everyone"], row["scan_status"]) == ([_id(a)], False, "ok")
    assert _give(adm, a).status_code == 200  # and it is taken back
    assert _seen(a) == []


def test_each_seller_gets_as_many_as_the_admin_says(people, monkeypatch):
    a, b, adm = people["a"], people["b"], people["admin"]
    one, two, three = (_demo(adm, monkeypatch, name) for name in ("One", "Two", "Three"))
    _give(adm, a, one, two)
    _give(adm, b, three)
    assert set(_seen(a)) == {one, two} and _seen(b) == [three]
    r = adm.put(f"/api/admin/demo-rooms/{three}", json={"name": "Three", "category": "", "everyone": True})
    assert r.json()["everyone"] is True
    assert set(_seen(a)) == {one, two, three}
    # not everybody's any more: whoever it was given to still has it
    adm.put(f"/api/admin/demo-rooms/{three}", json={"name": "Three", "category": "", "everyone": False})
    assert set(_seen(a)) == {one, two} and _seen(b) == [three]


def test_starting_from_a_demo_room_runs_no_model(people, monkeypatch):
    from app.pipeline import depth, labels
    from app.services import scanning

    a, adm = people["a"], people["admin"]
    room = _demo(adm, monkeypatch)
    _give(adm, a, room)

    def no_model(*args, **kw):
        raise AssertionError("a model was asked for")

    for where, name in ((labels, "get_labeler"), (depth, "get_estimator"), (scanning, "scan_upload")):
        monkeypatch.setattr(where, name, no_model)
    r = a.post(f"/api/presets/{room}/open")
    assert r.status_code == 200, r.text
    assert r.json()["mine"] is True and r.json()["scan"]["status"] == "ok"
    tile = _post_marble(a).json()
    from .test_api import _layer
    r = a.post(f"/api/rooms/{r.json()['id']}/compose", json={"layers": [_layer(tile["id"], ["floor"])]})
    assert r.status_code == 200, r.text


def test_the_admins_own_tiles_stay_with_the_admin(people, monkeypatch):
    """The admin split a wall and tiled a part to see it: the seller gets the line only."""
    a, adm = people["a"], people["admin"]
    room = _demo(adm, monkeypatch, everyone=True)
    tile = _post_marble(adm).json()["id"]
    r = adm.put(f"/api/rooms/{room}/scan/surfaces/wall-1/splits",
                json={"lines": [[100, 0, 100, 400]], "parts": {"+": tile}})
    assert r.status_code == 200, r.text
    wall = next(x for x in a.post(f"/api/presets/{room}/open").json()["scan"]["surfaces"] if x["id"] == "wall-1")
    assert len(wall["splits"]) == 1 and wall["parts"] == {}
    kept = next(x for x in adm.get(f"/api/rooms/{room}").json()["scan"]["surfaces"] if x["id"] == "wall-1")
    assert kept["parts"] == {"+": tile}


def test_only_the_admin_makes_and_gives_demo_rooms(people, monkeypatch):
    a, b, adm = people["a"], people["b"], people["admin"]
    _, theirs = _scene_room(a, monkeypatch)
    body = {"name": "x", "category": "", "everyone": True}
    assert a.put(f"/api/admin/demo-rooms/{theirs['id']}", json=body).status_code == 403
    assert a.get("/api/admin/demo-rooms").status_code == 403
    assert _give(adm, a).status_code == 200
    assert a.put(f"/api/admin/sellers/{_id(b)}/demo-rooms", json={"room_ids": []}).status_code == 403
    # a seller's own room is a customer's home: not a demo room by its id, nor given away
    assert adm.put(f"/api/admin/demo-rooms/{theirs['id']}", json=body).status_code == 404
    assert _give(adm, b, theirs["id"]).status_code == 404
    assert adm.put("/api/admin/sellers/nobody/demo-rooms", json={"room_ids": []}).status_code == 404


def test_a_demo_room_that_goes_is_nobodys(people, monkeypatch):
    a, adm = people["a"], people["admin"]
    one, two = _demo(adm, monkeypatch), _demo(adm, monkeypatch)
    _give(adm, a, one, two)
    assert adm.delete(f"/api/admin/rooms/{one}").status_code == 200
    assert _seen(a) == [two]
    assert adm.delete(f"/api/rooms/{two}/preset").status_code == 200
    assert _seen(a) == [] and adm.get("/api/admin/demo-rooms").json() == []
