"""The real-room benchmark's rooms: a room a person corrected, frozen as ground truth.

The admin's "This room is correct" button (`/api/admin/benchmark/{room_id}`) and
`scripts/benchmark.py --add` both call `freeze`; `scripts/benchmark.py --run` scores
today's scan against what is frozen here.

    storage/benchmark/rooms/{room_id}/
        image.jpg          the photo
        geometry.npz       its depth points (the scan needs them; MoGe is not re-run)
        gt_floor.png       the corrected surfaces, one mask per kind (255 = the surface):
        gt_wall.png          every wall together; the countertop's top and every
        gt_countertop.png    front face of it together
        meta.json          where it came from, when, the scan version it was fixed on
                           (written last: marks the room complete)

These are customers' photos, like the training log: only the admin may add them.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from . import storage
from .pipeline import scan

KINDS = ("floor", "wall", "countertop")
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
# A scan surface's kind -> the benchmark's kind (a front face is the countertop's).
SURFACE_KIND = {"floor": "floor", "wall": "wall", "countertop": "countertop", "counter_edge": "countertop"}


def root() -> Path:
    return storage.root() / "benchmark"


def room_dir(room_id: str, base: Path | None = None) -> Path:
    if not _ID.fullmatch(room_id):  # never a path: `..` would reach outside the benchmark
        raise ValueError(f"not a room id: {room_id!r}")
    return (base or root()) / "rooms" / room_id


def kind_masks(room_scan: scan.RoomScan, shape: tuple[int, int]) -> dict[str, np.ndarray]:
    """The scan's surfaces as one bool mask per kind (alpha >= 0.5)."""
    out = {k: np.zeros(shape, bool) for k in KINDS}
    for s in room_scan.surfaces:
        k = SURFACE_KIND.get(s.kind)
        if k is not None and s.alpha.shape == shape:
            out[k] |= s.alpha >= 0.5
    return out


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _png(mask: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", mask.astype(np.uint8) * 255)
    if not ok:
        raise RuntimeError("could not encode a mask")
    return buf.tobytes()


def scan_fingerprint(room_id: str) -> str | None:
    """The room's saved scan file's hash: every fix rewrites it, so a frozen room whose
    fingerprint differs was changed after it was frozen."""
    p = scan._dir(room_id) / "scan.json"
    return hashlib.sha1(p.read_bytes()).hexdigest() if p.exists() else None


def freeze(room_id: str, room_scan: scan.RoomScan, photo: np.ndarray, geometry_npz: Path,
           base: Path | None = None, note: str = "", by: str | None = None,
           fingerprint: str | None = None) -> dict:
    """Write the room's (corrected) scan as ground truth; a room frozen again is replaced.
    Returns its meta."""
    h, w = photo.shape[:2]
    masks = kind_masks(room_scan, (h, w))
    d = room_dir(room_id, base)
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").unlink(missing_ok=True)  # incomplete until the new meta is written
    ok, buf = cv2.imencode(".jpg", photo, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise RuntimeError("could not encode the photo")
    _write(d / "image.jpg", buf.tobytes())
    tmp = d / f"geometry.npz.{os.getpid()}.tmp"
    shutil.copyfile(geometry_npz, tmp)
    os.replace(tmp, d / "geometry.npz")
    for k, m in masks.items():
        _write(d / f"gt_{k}.png", _png(m))
    meta = {
        "room_id": room_id, "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "by": by,
        "scan_version": room_scan.version, "size": [w, h],
        "photo_sha1": hashlib.sha1(buf.tobytes()).hexdigest(),
        "surfaces": [{"id": s.id, "kind": s.kind, "source": s.source} for s in room_scan.surfaces],
        "hand_surfaces": sum(s.source == "hand" for s in room_scan.surfaces),
        "truth_px": {k: int(m.sum()) for k, m in masks.items()}, "note": note,
        "scan_fingerprint": fingerprint,
    }
    _write(d / "meta.json", json.dumps(meta, indent=1).encode("utf-8"))
    return meta


def changed_since(room_id: str, meta: dict | None) -> bool:
    """The frozen room was fixed again after it was frozen (its copy is the older one)."""
    return meta is not None and meta.get("scan_fingerprint") != scan_fingerprint(room_id)


def status(room_id: str) -> dict | None:
    """The frozen room's meta, or None when it is not in the benchmark."""
    p = room_dir(room_id) / "meta.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def remove(room_id: str) -> bool:
    d = room_dir(room_id)
    if not d.exists():
        return False
    shutil.rmtree(d)
    return True


def count() -> int:
    d = root() / "rooms"
    return sum(1 for p in d.glob("*/meta.json")) if d.exists() else 0
