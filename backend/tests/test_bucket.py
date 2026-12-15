"""The bucket: the copy of the durable files that outlives this machine's disk.

Without `MARBLE_S3_BUCKET` the files are on this machine only, as they always were.
With it, a product's photo is written to the bucket too, and one this machine does
not hold (a new server, a wiped disk) is fetched back the first time it is asked for.
"""
from __future__ import annotations

import numpy as np
import pytest

from .conftest import BUCKET


@pytest.fixture()
def local(tmp_path, monkeypatch):
    """The storage folder of this machine, empty (and no bucket, unless the test asks
    for one: `conftest.py` takes every bucket setting away)."""
    from app import storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    return tmp_path


def _in_bucket(client, key: str) -> bytes | None:
    try:
        return client.get_object(Bucket=BUCKET, Key=key)["Body"].read()
    except client.exceptions.NoSuchKey:
        return None


# ------------------------------------------------------------------ the store itself


def test_what_is_put_in_the_bucket_comes_back(local, bucket):
    from app import storage

    store = storage.bucket()
    assert store.put("marbles", "a.jpg", b"a photo") == "/files/marbles/a.jpg"  # the app serves it, not the bucket
    assert store.get("marbles", "a.jpg") == b"a photo"
    assert store.exists("marbles", "a.jpg") and not store.exists("marbles", "b.jpg")
    assert _in_bucket(bucket, "marbles/a.jpg") == b"a photo"


def test_a_file_the_bucket_does_not_have_is_a_missing_file(local, bucket):
    from app import storage

    with pytest.raises(FileNotFoundError):
        storage.bucket().get("marbles", "nope.jpg")


def test_deleting_twice_is_not_an_error(local, bucket):
    from app import storage

    store = storage.bucket()
    store.put("marbles", "a.jpg", b"a photo")
    store.delete("marbles", "a.jpg")
    store.delete("marbles", "a.jpg")
    assert not store.exists("marbles", "a.jpg")


def test_a_name_may_have_folders(local, bucket):
    from app import storage

    store = storage.bucket()
    store.put("scans", "room1/floor.png", b"an alpha")
    assert store.get("scans", "room1/floor.png") == b"an alpha"
    assert _in_bucket(bucket, "scans/room1/floor.png") == b"an alpha"


def test_the_files_under_a_folder_can_be_listed(local, bucket):
    """What a room left in the bucket is found again by its folder."""
    from app import storage

    store = storage.bucket()
    for name in ("room1/scan.json", "room1/floor.png", "room2/scan.json"):
        store.put("scans", name, b"x")
    assert sorted(store.names("scans", "room1/")) == ["room1/floor.png", "room1/scan.json"]
    assert store.names("scans", "room9/") == []


def test_without_the_setting_there_is_no_bucket(local):
    from app import storage

    assert storage.bucket() is None


def test_the_bucket_may_be_any_server_that_speaks_s3(local, monkeypatch):
    """A self-hosted store (MinIO) or another provider is an address and a pair of keys."""
    from app import storage

    monkeypatch.setenv("MARBLE_S3_BUCKET", BUCKET)
    monkeypatch.setenv("MARBLE_S3_ENDPOINT", "http://localhost:9000")
    monkeypatch.setenv("MARBLE_S3_ACCESS_KEY", "a-key")
    monkeypatch.setenv("MARBLE_S3_SECRET_KEY", "a-secret")
    assert storage.bucket().endpoint == "http://localhost:9000"


# ------------------------------------------------------------------ a product's photo


def test_a_products_photo_is_kept_on_this_machine_and_in_the_bucket(bucket, local):
    from app import storage

    storage.put_bytes("marbles", "a.jpg", b"a photo")
    assert (local / "marbles" / "a.jpg").read_bytes() == b"a photo"
    assert _in_bucket(bucket, "marbles/a.jpg") == b"a photo"

    storage.save_image("marbles", "b.png", np.full((4, 6, 3), 200, np.uint8))
    assert _in_bucket(bucket, "marbles/b.png") == (local / "marbles" / "b.png").read_bytes()


def test_a_photo_this_machine_lost_is_fetched_back(bucket, local):
    """A new server, or a disk that was wiped: the photo is in the bucket."""
    from app import storage

    storage.put_bytes("marbles", "a.jpg", b"a photo")
    (local / "marbles" / "a.jpg").unlink()

    assert storage.get_bytes("marbles", "a.jpg") == b"a photo"
    assert (local / "marbles" / "a.jpg").read_bytes() == b"a photo"  # and it is here again


def test_the_file_itself_can_be_asked_for(bucket, local):
    """What needs a path (the file route, the corpus) gets one, fetched if it must be."""
    from app import storage

    storage.put_bytes("marbles", "a.jpg", b"a photo")
    (local / "marbles" / "a.jpg").unlink()

    assert storage.local("marbles", "a.jpg").read_bytes() == b"a photo"
    with pytest.raises(FileNotFoundError):
        storage.local("marbles", "nope.jpg")


def test_a_deleted_photo_is_gone_from_both(bucket, local):
    from app import storage

    storage.put_bytes("marbles", "a.jpg", b"a photo")
    storage.delete_file("marbles", "a.jpg")
    assert not (local / "marbles" / "a.jpg").exists()
    assert _in_bucket(bucket, "marbles/a.jpg") is None


def test_a_photo_that_cannot_reach_the_bucket_is_not_kept(bucket, local, monkeypatch):
    """A product whose photo is only on this disk is not safe: the save fails instead."""
    from app import storage

    monkeypatch.setenv("MARBLE_S3_BUCKET", "a-bucket-that-is-not-there")
    with pytest.raises(Exception):
        storage.put_bytes("marbles", "a.jpg", b"a photo")
    assert not (local / "marbles" / "a.jpg").exists()


def test_a_rooms_working_files_stay_on_this_machine(bucket, local):
    """The editor's masks and the renders are written many times a minute: they are
    not sent to the bucket file by file."""
    from app import storage

    storage.put_bytes("masks", "m1.png", b"a mask")
    storage.put_bytes("renders", "r1.jpg", b"a render")
    assert _in_bucket(bucket, "masks/m1.png") is None and _in_bucket(bucket, "renders/r1.jpg") is None
    assert storage.get_bytes("masks", "m1.png") == b"a mask"


def test_without_a_bucket_the_files_are_where_they_were(local):
    from app import storage

    storage.put_bytes("marbles", "a.jpg", b"a photo")
    assert storage.get_bytes("marbles", "a.jpg") == b"a photo"
    assert storage.local("marbles", "a.jpg") == local / "marbles" / "a.jpg"
    storage.delete_file("marbles", "a.jpg")
    with pytest.raises(FileNotFoundError):
        storage.get_bytes("marbles", "a.jpg")
