"""A thousand rooms a day: an upload waits its turn at the GPU and is told how many
are ahead, the admin's rooms come a page at a time, and an old room gives its two
large files back to the disk until somebody opens it again."""
from __future__ import annotations

import importlib.util
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import pytest

from . import synthetic as syn
from .people import PASSWORD
from .test_api import _scene_room, client  # noqa: F401  (client: a signed-in seller)


def _until(what, timeout: float = 10.0) -> None:
    end = time.monotonic() + timeout
    while not what():
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.01)


def _photo() -> dict:
    img, _ = syn.make_room()
    return {"image": ("r.jpg", cv2.imencode(".jpg", img)[1].tobytes(), "image/jpeg")}


# ------------------------------------------------------------------ the line


def test_an_upload_waits_its_turn_and_says_how_many_are_ahead(client):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services import scan_queue

    asking = TestClient(app)  # the same seller in another tab: it asks while the upload waits
    assert asking.post("/api/auth/login", json={"email": "the-tests@example.com", "password": PASSWORD}).status_code == 200
    scanning_now, let_go = threading.Event(), threading.Event()

    def somebody_elses_scan():
        with scan_queue.turn("somebody-else"):
            scanning_now.set()
            let_go.wait(20)

    threading.Thread(target=somebody_elses_scan, daemon=True).start()
    assert scanning_now.wait(5)
    answer = {}
    upload = threading.Thread(daemon=True, target=lambda: answer.update(
        r=client.post("/api/rooms", files=_photo(), data={"ticket": "my-upload-1"})))
    upload.start()
    try:
        _until(lambda: asking.get("/api/scan-queue/my-upload-1").json() == {"ahead": 1})
        assert "r" not in answer  # it is waiting: nothing was scanned beside the other one
    finally:
        let_go.set()
    upload.join(30)
    assert answer["r"].status_code == 200, answer["r"].text
    assert asking.get("/api/scan-queue/my-upload-1").json() == {"ahead": None}  # done: not in the line


def test_a_ticket_is_a_plain_token(client):
    assert client.post("/api/rooms", files=_photo(), data={"ticket": "no spaces, please!"}).status_code == 422
    assert client.post("/api/rooms", files=_photo(), data={"ticket": "short"}).status_code == 422
    assert client.post("/api/rooms", files=_photo()).status_code == 200  # and it is not needed


# ------------------------------------------------------------------ the admin's rooms, a page at a time


def test_the_admins_rooms_come_a_page_at_a_time(client):
    from app import models
    from app.main import app
    from tests.people import admin

    adm = admin(app, "admin@example.com")
    owner = client.get("/api/auth/me").json()["id"]
    day = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with models.session() as s:
        for n in range(5):
            s.add(models.Room(id=f"room{n}", owner_id=owner, image=f"room{n}.jpg", width=8, height=6, focal_px=7.0,
                              created_at=day + timedelta(days=n)))
        s.commit()

    first = adm.get("/api/admin/rooms?limit=2").json()
    assert [r["id"] for r in first["rooms"]] == ["room4", "room3"] and first["total"] == 5
    assert [r["id"] for r in adm.get("/api/admin/rooms?limit=2&offset=2").json()["rooms"]] == ["room2", "room1"]
    assert [r["id"] for r in adm.get("/api/admin/rooms?limit=2&offset=4").json()["rooms"]] == ["room0"]


def test_the_admin_asks_for_one_sellers_rooms(client):
    from app import models
    from app.main import app
    from tests.people import admin, seller

    adm = admin(app, "admin@example.com")
    ana = client.get("/api/auth/me").json()["id"]
    ben = seller(app, "ben@example.com", shop_name="Ben Tiles").get("/api/auth/me").json()["id"]
    day = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with models.session() as s:
        for n, owner in enumerate([ana, ben, ana, ben, ben]):
            s.add(models.Room(id=f"room{n}", owner_id=owner, image=f"room{n}.jpg", width=8, height=6, focal_px=7.0,
                              created_at=day + timedelta(days=n)))
        s.commit()

    page = adm.get(f"/api/admin/rooms?seller_id={ben}&limit=2").json()
    assert [r["id"] for r in page["rooms"]] == ["room4", "room3"] and page["total"] == 3
    rest = adm.get(f"/api/admin/rooms?seller_id={ben}&limit=2&offset=2").json()
    assert [r["id"] for r in rest["rooms"]] == ["room1"]
    assert adm.get("/api/admin/rooms?seller_id=nobody").json()["rooms"] == []

    rows = adm.get("/api/admin/room-sellers").json()  # the latest upload first
    assert [(r["owner_id"], r["rooms"]) for r in rows] == [(ben, 3), (ana, 2)]
    assert rows[0]["seller"] == "Ben Tiles" and rows[0]["email"] == "ben@example.com"


# ------------------------------------------------------------------ a room says what it is


def test_a_room_says_whether_it_is_a_preset(client, monkeypatch):
    _, room = _scene_room(client, monkeypatch)
    assert room["preset"] is None
    client.post(f"/api/rooms/{room['id']}/preset", json={"name": "Kitchen"})
    assert client.get(f"/api/rooms/{room['id']}").json()["preset"] == {"name": "Kitchen", "shared": False}
    copy = client.post(f"/api/presets/{room['id']}/open").json()
    assert copy["preset"] is None  # a copy is a room like any other


def test_a_room_says_whether_it_is_the_callers_own(client, monkeypatch):
    """The admin opens every room, but only a room's owner keeps it as a preset: the
    page shows that button on a room that is `mine`."""
    from app.main import app
    from tests.people import admin

    _, room = _scene_room(client, monkeypatch)
    assert room["mine"] is True
    assert client.get(f"/api/rooms/{room['id']}").json()["mine"] is True
    assert admin(app, "admin@example.com").get(f"/api/rooms/{room['id']}").json()["mine"] is False
    assert client.post(f"/api/presets/{_preset_of(client, room)}/open").json()["mine"] is True


def _preset_of(client, room) -> str:
    assert client.post(f"/api/rooms/{room['id']}/preset", json={"name": "Kitchen"}).status_code == 200
    return room["id"]


# ------------------------------------------------------------------ an old room's large files


@pytest.fixture()
def old_room(client, monkeypatch):
    """A scanned room of forty days ago, with its depth points, its lighting map and
    two finished pictures."""
    from app import models, storage

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    storage.put_bytes("scans", f"{rid}/shading.npy", b"the lighting map: megabytes")
    storage.put_bytes("scans", f"{rid}/shading.json", b'{"model": "m"}')
    storage.put_bytes("renders", f"{rid}/before.jpg", b"an earlier picture")
    storage.put_bytes("renders", f"{rid}/last.jpg", b"the last picture")
    with models.session() as s:
        row = s.get(models.Room, rid)
        row.created_at = datetime.now(timezone.utc) - timedelta(days=40)
        row.last_render = f"{rid}/last.jpg"
        s.add(row)
        s.commit()
        s.refresh(row)
    return row


def _large_files(rid) -> list[bool]:
    from app import storage

    return [storage.path("geometry", f"{rid}.npz").exists(), storage.path("scans", f"{rid}/shading.npy").exists()]


def test_an_old_room_gives_up_its_large_files_and_keeps_the_rest(old_room):
    from app import models, storage
    from app.services import room_files

    rid = old_room.id
    assert _large_files(rid) == [True, True]

    freed = room_files.slim(old_room)

    assert freed > 0 and _large_files(rid) == [False, False]
    assert not storage.path("renders", f"{rid}/before.jpg").exists()
    for kind, name in (("rooms", old_room.image), ("scans", f"{rid}/scan.json"), ("scans", f"{rid}/floor.png"),
                       ("renders", f"{rid}/last.jpg")):
        assert storage.path(kind, name).exists(), name
    with models.session() as s:
        assert s.get(models.Room, rid).files == "slim"


def test_a_slim_room_gets_its_large_files_back_when_it_is_opened(old_room, client, monkeypatch):
    from app import models, storage
    from app.services import room_files, scanning

    rid = old_room.id
    room_files.slim(old_room)
    monkeypatch.setattr(scanning, "estimate_geometry",
                        lambda room_id, img, focal: storage.put_bytes("geometry", f"{room_id}.npz", b"made again"))
    monkeypatch.setattr(scanning, "decompose_room",
                        lambda room_id, img: storage.put_bytes("scans", f"{room_id}/shading.npy", b"made again"))

    assert client.get(f"/api/rooms/{rid}").status_code == 200

    assert _large_files(rid) == [True, True]
    with models.session() as s:
        assert s.get(models.Room, rid).files == "full"


def test_a_preset_is_never_made_slim(old_room, client):
    from app.services import room_files

    client.post(f"/api/rooms/{old_room.id}/preset", json={"name": "Kitchen"})
    from app import models

    with models.session() as s:
        row = s.get(models.Room, old_room.id)
    assert room_files.slim(row) == 0
    assert _large_files(old_room.id) == [True, True]


def _script():
    path = Path(__file__).resolve().parents[1] / "scripts" / "slim_rooms.py"
    spec = importlib.util.spec_from_file_location("slim_rooms", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_clean_up_takes_the_old_rooms_only_and_only_when_told_to(old_room, client, monkeypatch, capsys):
    _, fresh = _scene_room(client, monkeypatch)  # a room of today
    script = _script()

    assert script.main(["--days", "30"]) == 0
    assert "would" in capsys.readouterr().out
    assert _large_files(old_room.id) == [True, True]  # a dry run: nothing went

    assert script.main(["--days", "30", "--run"]) == 0
    assert old_room.id in capsys.readouterr().out
    assert _large_files(old_room.id) == [False, False]
    assert _large_files(fresh["id"])[0] is True  # too young to clean up
