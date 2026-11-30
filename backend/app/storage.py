"""The files the app keeps: the photos, the renders, the scans, the masks.

Every durable file goes through a `BlobStore`, so the backend can move to a
bucket (S3, or any cloud storage) without touching the callers: the interface
stays the same, only the implementation changes. `LocalBlobStore` writes under
`ROOT` (`MARBLE_STORAGE`, default `backend/storage`).

`path()` is the local store's own path. The data that stays on the machine (the
geometry cache, the scan's PNGs, the training log) is read and written through
it, because a bucket has no paths; the operational scripts use it too. Nothing
that must survive the move to a bucket may use it.
"""
from __future__ import annotations

import os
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
    """Where the files live. `LocalBlobStore` now, an `S3BlobStore` later."""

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
        d = self._root() / kind
        d.mkdir(parents=True, exist_ok=True)
        return d / name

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


# The local store. The app writes through `store`, so replacing this one line
# with a bucket store is the whole move to the cloud.
_local = LocalBlobStore(lambda: root())
store: BlobStore = _local


def path(kind: str, name: str) -> Path:
    """The file's path on this machine.

    Only for the data that stays local (the geometry cache, the scan's PNGs, the
    training log) and for the scripts: a bucket store has no paths.
    """
    return _local.path(kind, name)


def url(kind: str, name: str) -> str:
    """Where the app serves the file."""
    return store.url(kind, name)


def put_bytes(kind: str, name: str, data: bytes) -> str:
    """Write the bytes; returns the URL."""
    return store.put(kind, name, data)


def get_bytes(kind: str, name: str) -> bytes:
    """The bytes of the file."""
    return store.get(kind, name)


def delete_file(kind: str, name: str) -> None:
    """Remove the file."""
    store.delete(kind, name)


def file_exists(kind: str, name: str) -> bool:
    """Whether the file is there."""
    return store.exists(kind, name)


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
    store.put(kind, name, buf.tobytes())
    return p


def load_image(kind: str, name: str, flags=cv2.IMREAD_COLOR) -> np.ndarray:
    try:
        data = store.get(kind, name)
    except FileNotFoundError:
        raise FileNotFoundError(f"{kind}/{name}") from None
    img = cv2.imdecode(np.frombuffer(data, np.uint8), flags)
    if img is None:
        raise FileNotFoundError(f"{kind}/{name}")
    return img
