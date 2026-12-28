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
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from . import storage
from .pipeline import scan

KINDS = ("floor", "wall", "countertop")
HOLDOUTS = Path(__file__).resolve().parents[1] / "scripts"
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


def held_out() -> set[str]:
    """The rooms kept to judge a model and never trained on: every `scripts/*_holdout.json`
    (`export_training.py --exclude-rooms` leaves the same ones out)."""
    out: set[str] = set()
    for p in HOLDOUTS.glob("*_holdout.json"):
        try:
            out |= set(json.loads(p.read_text(encoding="utf-8"))["holdout"])
        except (OSError, ValueError, KeyError, TypeError):
            continue  # not a holdout file: the export says so, the admin's list goes on
    return out


def _gray(p: Path, shape) -> np.ndarray | None:
    """A recorded mask (bool), or None when it is missing or not this photo's size."""
    if not p.exists():
        return None
    m = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
    return m >= 128 if m is not None and m.shape == tuple(shape) else None


def _when(stamp: str | None) -> datetime | None:
    try:
        return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z") if stamp else None
    except ValueError:
        return None


def person_drawn(room_id: str, shape: tuple[int, int], until: str | None = None,
                 training: Path | None = None) -> tuple[dict[str, np.ndarray], int]:
    """Where a person drew the room's outline, per kind: the pixels within 1 px of what
    their own edits changed, read from the fix records (`training.log_fix`:
    `storage/training/{room}/fixes/*/`) made up to `until` (the freeze's time).

    A fix changed `added.png` (what add loops, an exact redraw or an edge's fill put in),
    `cut.png` (what cut loops or an edge's trim took out) and, when it started from the
    scan's outline (`start.png`), whatever its final selection (`mask.png`) has that the
    start had not, or lost (a snapped redraw records neither). An edge of the truth within
    1 px of those pixels was drawn by a person; the rest is the outline the fix started
    from, the scan's own. Returns ({kind: bool mask}, the number of fix records read).
    A room deleted from the app has no records left: nothing counts as drawn."""
    out = {k: np.zeros(shape, bool) for k in KINDS}
    root = (training or storage.root() / "training") / room_id / "fixes"
    limit = _when(until)
    n = 0
    for fix in sorted(root.glob("*")) if root.exists() else []:
        try:
            meta = json.loads((fix / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # an unfinished record
        kind = meta.get("kind")
        when = _when(meta.get("time"))
        if kind not in out or (limit is not None and when is not None and when > limit):
            continue
        n += 1
        changed = np.zeros(shape, bool)
        for name in ("added.png", "cut.png"):
            m = _gray(fix / name, shape)
            if m is not None:
                changed |= m
        start, mask = _gray(fix / "start.png", shape), _gray(fix / "mask.png", shape)
        if start is not None and mask is not None:
            changed |= start ^ mask
        out[kind] |= changed
    near = np.ones((3, 3), np.uint8)
    return {k: cv2.dilate(m.astype(np.uint8), near).astype(bool) for k, m in out.items()}, n
