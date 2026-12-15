"""The files the app keeps: the photos, the renders, the scans, the masks.

The app works from this machine's disk: `LocalBlobStore` writes under `ROOT`
(`MARBLE_STORAGE`, default `backend/storage`). With a bucket set (`MARBLE_S3_BUCKET`,
`S3BlobStore`: S3, or any store that speaks its protocol) the files that must
outlive this disk (`MIRRORED`) are written to the bucket as well, and one this
machine does not hold is fetched back the first time it is asked for. Without a
bucket nothing changes: the files are here only.

`path()` is the local store's own path, for the data that is worked on here (the
geometry cache, the scan's PNGs, the training log, the scripts). A mirrored file
may not be on this disk yet: ask for it with `local()`, never with `path()`.
"""
from __future__ import annotations

import os
import threading
import uuid
from pathlib import Path
from typing import Callable, Protocol

import cv2
import numpy as np

ROOT = Path(os.environ.get("MARBLE_STORAGE", Path(__file__).resolve().parent.parent / "storage"))
MAX_ROOM_SIDE = 1600
MAX_MARBLE_SIDE = 2048


def root() -> Path:
    ROOT.mkdir(parents=True, exist_ok=True)
    return ROOT


def new_id() -> str:
    return uuid.uuid4().hex[:16]


class BlobStore(Protocol):
    """Where files live: `LocalBlobStore` (this machine), `S3BlobStore` (a bucket)."""

    def put(self, kind: str, name: str, data: bytes) -> str:
        """Write the bytes; returns the URL the app serves them at."""

    def get(self, kind: str, name: str) -> bytes:
        """The bytes of the file; raises FileNotFoundError."""

    def delete(self, kind: str, name: str) -> None:
        """Remove the file; a file that is already gone is not an error."""

    def exists(self, kind: str, name: str) -> bool:
        """Whether the file is there."""

    def url(self, kind: str, name: str) -> str:
        """Where the app serves the file."""


class LocalBlobStore:
    """The files on this machine, under `ROOT`.

    `root_getter` is called for every operation, so a test that points `ROOT`
    somewhere else (a temporary folder) is followed by the store as well.
    """

    def __init__(self, root_getter: Callable[[], Path]):
        self._root = root_getter

    def path(self, kind: str, name: str) -> Path:
        p = self._root() / kind / name
        p.parent.mkdir(parents=True, exist_ok=True)  # a name may have folders (`<room>/<file>`)
        return p

    def put(self, kind: str, name: str, data: bytes) -> str:
        p = self.path(kind, name)
        tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)  # atomic: a reader never sees half a file
        return self.url(kind, name)

    def get(self, kind: str, name: str) -> bytes:
        p = self.path(kind, name)
        if not p.exists():
            raise FileNotFoundError(p)
        return p.read_bytes()

    def delete(self, kind: str, name: str) -> None:
        self.path(kind, name).unlink(missing_ok=True)

    def exists(self, kind: str, name: str) -> bool:
        return self.path(kind, name).exists()

    def url(self, kind: str, name: str) -> str:
        return f"/files/{kind}/{name}"


class S3BlobStore:
    """The files in a bucket: S3, or any store that speaks its protocol (a key is
    `kind/name`). The bucket is private: the app serves a file, never the bucket."""

    def __init__(self, client, bucket_name: str, endpoint: str | None = None):
        self._client = client
        self._bucket = bucket_name
        self.endpoint = endpoint  # None: the provider's own

    def _missing(self, error) -> bool:
        return error.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound")

    def put(self, kind: str, name: str, data: bytes) -> str:
        self._client.put_object(Bucket=self._bucket, Key=f"{kind}/{name}", Body=data)
        return self.url(kind, name)

    def get(self, kind: str, name: str) -> bytes:
        from botocore.exceptions import ClientError

        try:
            return self._client.get_object(Bucket=self._bucket, Key=f"{kind}/{name}")["Body"].read()
        except ClientError as e:
            if self._missing(e):
                raise FileNotFoundError(f"{kind}/{name}") from None
            raise

    def delete(self, kind: str, name: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=f"{kind}/{name}")

    def exists(self, kind: str, name: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self._client.head_object(Bucket=self._bucket, Key=f"{kind}/{name}")
        except ClientError as e:
            if self._missing(e):
                return False
            raise
        return True

    def names(self, kind: str, prefix: str = "") -> list[str]:
        """The names of the files of this kind that start with `prefix` (a room's folder)."""
        start = f"{kind}/"
        pages = self._client.get_paginator("list_objects_v2").paginate(Bucket=self._bucket, Prefix=start + prefix)
        return [item["Key"][len(start):] for page in pages for item in page.get("Contents", [])]

    def url(self, kind: str, name: str) -> str:
        return f"/files/{kind}/{name}"


# The store of this machine: what the app works from.
_local = LocalBlobStore(lambda: root())

# The kinds whose files are also written to the bucket, when there is one: a
# product's photo is the seller's own and cannot be made again.
MIRRORED = ("marbles",)

_buckets: dict[tuple, S3BlobStore] = {}
_buckets_lock = threading.Lock()


def bucket() -> S3BlobStore | None:
    """The bucket the mirrored files are kept in (None: none is set, the files are on
    this machine only). `MARBLE_S3_BUCKET` names it; `MARBLE_S3_ENDPOINT` is the
    server's address (left out: the provider's own), `MARBLE_S3_ACCESS_KEY` and
    `MARBLE_S3_SECRET_KEY` the keys, `MARBLE_S3_REGION` the region. Read when asked for."""
    name = os.environ.get("MARBLE_S3_BUCKET", "").strip()
    if not name:
        return None
    endpoint = os.environ.get("MARBLE_S3_ENDPOINT", "").strip() or None
    settings = (name, endpoint, os.environ.get("MARBLE_S3_ACCESS_KEY", ""),
                os.environ.get("MARBLE_S3_SECRET_KEY", ""), os.environ.get("MARBLE_S3_REGION", "") or "us-east-1")
    with _buckets_lock:
        if settings not in _buckets:
            import boto3  # only a deployment with a bucket needs it

            client = boto3.client("s3", endpoint_url=endpoint, region_name=settings[4],
                                  aws_access_key_id=settings[2] or None,
                                  aws_secret_access_key=settings[3] or None)
            _buckets[settings] = S3BlobStore(client, name, endpoint)
        return _buckets[settings]


def _mirror(kind: str) -> S3BlobStore | None:
    """The bucket, for a kind that is kept there too."""
    return bucket() if kind in MIRRORED else None


def path(kind: str, name: str) -> Path:
    """The file's path on this machine, for the data that is worked on here (the
    geometry cache, the scan's PNGs, the training log) and for the scripts. A mirrored
    file may not be here yet: `local()` fetches it."""
    return _local.path(kind, name)


def local(kind: str, name: str) -> Path:
    """The file on this machine, fetched from the bucket if this disk does not hold
    it; FileNotFoundError when it is nowhere."""
    p = _local.path(kind, name)
    if not p.exists():
        remote = _mirror(kind)
        if remote is None:
            raise FileNotFoundError(f"{kind}/{name}")
        _local.put(kind, name, remote.get(kind, name))
    return p


def url(kind: str, name: str) -> str:
    """Where the app serves the file."""
    return _local.url(kind, name)


def put_bytes(kind: str, name: str, data: bytes) -> str:
    """Write the bytes; returns the URL. A mirrored file goes to the bucket first: one
    that could not be kept there is not kept here either."""
    remote = _mirror(kind)
    if remote is not None:
        remote.put(kind, name, data)
    return _local.put(kind, name, data)


def get_bytes(kind: str, name: str) -> bytes:
    """The bytes of the file."""
    return local(kind, name).read_bytes()


def delete_file(kind: str, name: str) -> None:
    """Remove the file (from the bucket too, when it is kept there)."""
    _local.delete(kind, name)
    remote = _mirror(kind)
    if remote is not None:
        remote.delete(kind, name)


def decode_image(data: bytes, max_side: int) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not a supported image")
    h, w = img.shape[:2]
    scale = max_side / max(h, w)
    if scale < 1:
        img = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    return img


def save_image(kind: str, name: str, img: np.ndarray, quality: int = 92) -> Path:
    p = path(kind, name)
    params = [cv2.IMWRITE_JPEG_QUALITY, quality] if p.suffix == ".jpg" else []
    ok, buf = cv2.imencode(p.suffix, img, params)
    if not ok:
        raise RuntimeError(f"could not encode {name}")
    put_bytes(kind, name, buf.tobytes())
    return p


def load_image(kind: str, name: str, flags=cv2.IMREAD_COLOR) -> np.ndarray:
    data = get_bytes(kind, name)
    img = cv2.imdecode(np.frombuffer(data, np.uint8), flags)
    if img is None:
        raise FileNotFoundError(f"{kind}/{name}")
    return img
