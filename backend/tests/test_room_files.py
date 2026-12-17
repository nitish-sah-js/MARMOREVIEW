"""A room's files in the bucket (`services/room_files.py`).

A room is worked on from this machine's disk. With a bucket, its photo, its scan and
its fine-tuning log are copied there after a change, and fetched back on a machine
that does not hold them. The depth points and the lighting map are not kept: they are
made again from the photo.
"""
from __future__ import annotations

import pytest

from .conftest import BUCKET


@pytest.fixture()
def room(tmp_path, monkeypatch, database):
    """A room of a seller's, with the files a scan leaves on this machine."""
    from app import models, storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    with models.session() as s:
        s.add(models.User(id="seller1", email="seller@example.com", password_hash="x"))
        s.commit()
        row = models.Room(id="room1", owner_id="seller1", image="room1.jpg", width=800, height=600, focal_px=700.0)
        s.add(row)
        s.commit()
        s.refresh(row)
    for kind, name, data in (("rooms", "room1.jpg", b"the photo"),
                             ("scans", "room1/scan.json", b"{}"),
                             ("scans", "room1/floor.png", b"the floor's alpha"),
                             ("scans", "room1/shading.npy", b"the lighting map: megabytes"),
                             ("scans", "room1/shading.json", b'{"model": "m"}'),
                             ("geometry", "room1.npz", b"the depth points: megabytes"),
                             ("training", "room1/fixes/1/mask.png", b"a hand fix")):
        storage.put_bytes(kind, name, data)
    return row


def _keys(client) -> set[str]:
    return {o["Key"] for o in client.list_objects_v2(Bucket=BUCKET).get("Contents", [])}


def _lose_the_disk(tmp_path) -> None:
    """A new server: the storage folder is empty."""
    import shutil

    for child in tmp_path.iterdir():
        shutil.rmtree(child)


KEPT = {"rooms/room1.jpg", "scans/room1/scan.json", "scans/room1/floor.png", "training/room1/fixes/1/mask.png"}


def test_a_rooms_photo_scan_and_fixes_go_to_the_bucket(room, bucket):
    from app.services import room_files

    assert room_files.push(room) == 4
    # the lighting map and the depth points are made again from the photo: not kept
    assert _keys(bucket) == KEPT


def test_only_what_changed_is_sent_again(room, bucket):
    from app import storage
    from app.services import room_files

    room_files.push(room)
    assert room_files.push(room) == 0

    storage.put_bytes("scans", "room1/scan.json", b'{"splits": 1}')
    storage.put_bytes("scans", "room1/wall-1.png", b"a new wall")
    assert room_files.push(room) == 2
    assert bucket.get_object(Bucket=BUCKET, Key="scans/room1/scan.json")["Body"].read() == b'{"splits": 1}'


def test_a_file_that_went_goes_from_the_bucket_too(room, bucket):
    """A surface taken out of the scan takes its alpha with it."""
    from app import storage
    from app.services import room_files

    room_files.push(room)
    storage.path("scans", "room1/floor.png").unlink()
    room_files.push(room)
    assert _keys(bucket) == KEPT - {"scans/room1/floor.png"}


def test_a_machine_without_the_room_fetches_it(room, bucket, tmp_path):
    from app import storage
    from app.services import room_files

    room_files.push(room)
    _lose_the_disk(tmp_path)

    assert room_files.pull(room) == 4
    assert storage.path("rooms", "room1.jpg").read_bytes() == b"the photo"
    assert storage.path("scans", "room1/floor.png").read_bytes() == b"the floor's alpha"
    assert storage.path("training", "room1/fixes/1/mask.png").read_bytes() == b"a hand fix"
    # and what it fetched is not sent back
    assert room_files.push(room) == 0


def test_opening_a_room_this_machine_lost_brings_it_back(room, bucket, tmp_path, monkeypatch):
    """Whatever route asks for the room: it is found with its files, and the depth
    points and the lighting map are made again from its photo."""
    from app import storage
    from app.services import room_files, scanning

    made = []
    monkeypatch.setattr(scanning, "remake", lambda r: made.append(r.id))
    room_files.push(room)
    _lose_the_disk(tmp_path)

    found = scanning.find_room("room1")

    assert found.id == "room1"
    assert storage.path("scans", "room1/scan.json").exists()
    assert made == ["room1"]
    # a room that is here is not fetched, and nothing is made again
    scanning.find_room("room1")
    assert made == ["room1"]


def test_a_push_can_be_asked_for_without_waiting(room, bucket):
    from app.services import room_files

    room_files.push_later("room1")
    room_files.push_later("room1")
    room_files.wait()
    assert _keys(bucket) == KEPT


def test_a_deleted_rooms_files_leave_the_bucket(room, bucket):
    from app.services import room_files

    room_files.push(room)
    bucket.put_object(Bucket=BUCKET, Key="scans/room2/scan.json", Body=b"another room's")
    room_files.forget(room)
    assert _keys(bucket) == {"scans/room2/scan.json"}


def test_without_a_bucket_nothing_is_sent_or_fetched(room, tmp_path):
    from app.services import room_files, scanning

    assert room_files.push(room) == 0
    room_files.push_later("room1")
    room_files.wait()
    assert room_files.pull(room) == 0
    room_files.forget(room)
    assert scanning.find_room("room1").id == "room1"


def test_a_preset_keeps_everything_so_that_starting_from_it_needs_no_model(room, bucket):
    from app import models
    from app.services import room_files

    with models.session() as s:
        row = s.get(models.Room, "room1")
        row.preset, row.preset_name = "seller", "Kitchen"
        s.add(row)
        s.commit()
        s.refresh(row)

    room_files.push(row)
    assert _keys(bucket) == KEPT | {"scans/room1/shading.npy", "scans/room1/shading.json", "geometry/room1.npz"}


def test_the_last_finished_picture_is_kept_and_only_that_one(room, bucket):
    from app import models, storage
    from app.services import room_files

    def finished(name: str):
        storage.put_bytes("renders", f"room1/{name}", b"a picture")
        with models.session() as s:
            row = s.get(models.Room, "room1")
            row.last_render = f"room1/{name}"
            s.add(row)
            s.commit()
            s.refresh(row)
        return row

    room_files.push(finished("first.jpg"))
    assert _keys(bucket) == KEPT | {"renders/room1/first.jpg"}
    room_files.push(finished("second.jpg"))
    assert _keys(bucket) == KEPT | {"renders/room1/second.jpg"}


# ------------------------------------------------------------------ through the app

from .test_api import _post_marble, _scene_room, client  # noqa: E402,F401  (client: the fixture, a signed-in seller)


def test_an_uploaded_room_goes_to_the_bucket_and_so_does_a_change_to_it(client, monkeypatch, bucket):
    from app import storage
    from app.services import room_files

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    room_files.wait()
    kept = _keys(bucket)
    assert {f"rooms/{rid}.jpg", f"scans/{rid}/scan.json", f"scans/{rid}/floor.png"} <= kept
    assert not any(key.endswith((".npz", ".npy")) for key in kept)

    # a wall split in two: the scan's record changed, and the bucket follows
    r = client.put(f"/api/rooms/{rid}/scan/surfaces/wall-1/splits",
                   json={"lines": [[100, 0, 100, 400]], "parts": {}})
    assert r.status_code == 200, r.text
    room_files.wait()
    in_bucket = bucket.get_object(Bucket=BUCKET, Key=f"scans/{rid}/scan.json")["Body"].read()
    assert in_bucket == storage.path("scans", f"{rid}/scan.json").read_bytes()


def test_a_products_photo_this_machine_lost_is_still_served(client, bucket):
    from app import storage

    product = _post_marble(client).json()
    photo = client.get(product["image_url"]).content
    storage.path("marbles", f"{product['id']}.jpg").unlink()  # a new server: the disk does not have it

    r = client.get(product["image_url"])
    assert r.status_code == 200 and r.content == photo


def test_a_room_the_admin_deletes_leaves_the_bucket(client, monkeypatch, bucket):
    from app.main import app
    from app.services import room_files
    from tests.people import admin

    _, room = _scene_room(client, monkeypatch)
    room_files.wait()
    assert any(key.startswith(f"scans/{room['id']}/") for key in _keys(bucket))

    assert admin(app, "admin@example.com").delete(f"/api/admin/rooms/{room['id']}").status_code == 200
    assert not any(room["id"] in key for key in _keys(bucket))
