"""Training-data log: the automatic scan of each room and every hand fix of a surface,
kept so the scan's models can later be fine-tuned on their own mistakes.

storage/training/{room_id}/
    auto/                      the scan as the models produced it (labels.png, alpha PNGs,
                               scan.json last), written once and never overwritten
    fixes/{time}-{surface}-{n}/
        mask.png               the user's selection as drawn (before the object cut)
        start.png              the scan outline the user started editing from (if they did)
        edits.json             the user's loops, oldest first: [{mode, polygon}] (redraw /
                               add / cut, polygon in image px); [] for a click selection
        added.png, cut.png     pixels "add" loops put in / "cut" loops took out (if any):
                               the user's explicit "this is" / "this is not the surface"
        meta.json              kind, replaced surface, quad, mm sizes, room image, how the
                               selection started (origin) and how many loops (written last)
    removed/{time}-{surface}-{n}/
        {surface id}.png       the outline of each surface the customer took out (a clad
                               object's faces and a countertop's faces go together)
        meta.json              kind, the surfaces' ids and labels, who made each (scan /
                               hand), room image (written last)

On by default; MARBLE_TRAINING_LOG=off disables it. Logging never fails a request:
errors are logged as warnings.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time

import cv2
import numpy as np

from . import storage
from .pipeline import scan

log = logging.getLogger("marble.training")


def enabled() -> bool:
    return os.environ.get("MARBLE_TRAINING_LOG", "on").strip().lower() not in ("off", "0", "false", "no")


def _dir(room_id: str):
    return storage.root() / "training" / room_id


def _tmp(path):
    return path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")


def save_auto(room_id: str, refresh: bool = False) -> None:
    """Snapshot the room's saved automatic scan (call right after the scan is saved).

    Written once. `refresh` (a room scanned again by a newer scan, see
    `scripts/rescan_rooms.py`) replaces a copy an older scan version made - but
    only while no hand fix refers to it: a fix's labels are built on the copy it
    was made against."""
    if not enabled():
        return
    try:
        src, dst = scan._dir(room_id), _dir(room_id) / "auto"
        with scan.room_lock(room_id):
            if not (src / "scan.json").exists():
                return
            if (dst / "scan.json").exists():
                if not refresh or (_dir(room_id) / "fixes").exists():
                    return
                old = json.loads((dst / "scan.json").read_text(encoding="utf-8")).get("scan_version", 1)
                new = json.loads((src / "scan.json").read_text(encoding="utf-8")).get("scan_version", 1)
                if int(old) >= int(new):
                    return
                for f in dst.glob("*.png"):  # the older scan's alphas
                    f.unlink()
            dst.mkdir(parents=True, exist_ok=True)
            for f in sorted(src.glob("*.png")) + [src / "scan.json"]:  # scan.json last
                tmp = _tmp(dst / f.name)
                shutil.copyfile(f, tmp)
                os.replace(tmp, dst / f.name)
    except Exception:
        log.warning("training log: could not save the automatic scan of %s", room_id, exc_info=True)


def _write_png(path, mask: np.ndarray) -> None:
    ok, buf = cv2.imencode(".png", mask.astype(np.uint8) * 255)
    if not ok:
        raise RuntimeError(f"could not encode {path.name}")
    tmp = _tmp(path)
    tmp.write_bytes(buf.tobytes())
    os.replace(tmp, path)


def log_fix(room_id: str, room_image: str, kind: str, surface_id: str, replaced: str | None,
            mask: np.ndarray, quad, width_mm: float, height_mm: float | None, *,
            origin: str = "unknown", start: np.ndarray | None = None, loops: list[dict] | None = None,
            added: np.ndarray | None = None, cut: np.ndarray | None = None,
            scale: float | None = None) -> None:
    """Record one hand-fixed surface: the user's mask, what it fixed and how it was drawn."""
    if not enabled():
        return
    try:
        d = _dir(room_id) / "fixes" / f"{time.strftime('%Y%m%dT%H%M%S')}-{surface_id}-{storage.new_id()[:6]}"
        d.mkdir(parents=True, exist_ok=True)
        _write_png(d / "mask.png", mask)
        if start is not None:
            _write_png(d / "start.png", start)
        for name, m in (("added.png", added), ("cut.png", cut)):
            if m is not None and m.any():
                _write_png(d / name, m)
        loops = loops or []
        tmp = _tmp(d / "edits.json")
        tmp.write_text(json.dumps(loops), encoding="utf-8")
        os.replace(tmp, d / "edits.json")
        meta = {
            "room_id": room_id, "room_image": room_image, "kind": kind, "surface_id": surface_id,
            "replaced": replaced, "action": "replaced" if replaced else "added",
            "quad": [list(map(float, p)) for p in quad], "width_mm": width_mm, "height_mm": height_mm,
            "origin": origin, "loops": len(loops),
            # the room's scale at this save (real mm per mm of the depth model: what the
            # customer's measurement says the model's metric scale is off by; 1: not measured)
            "room_scale": scale,
            "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        tmp = _tmp(d / "meta.json")
        tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        os.replace(tmp, d / "meta.json")  # last: marks the record complete
    except Exception:
        log.warning("training log: could not record the fix of %s in %s", surface_id, room_id, exc_info=True)


def log_removed(room_id: str, room_image: str, kind: str, surfaces: list) -> None:
    """Record surfaces the customer took out of the scan (`ScanSurface`s, as they were):
    a surface nobody wanted there is the scan's mistake as much as a redrawn one."""
    if not enabled() or not surfaces:
        return
    first = surfaces[0].id
    try:
        d = _dir(room_id) / "removed" / f"{time.strftime('%Y%m%dT%H%M%S')}-{first}-{storage.new_id()[:6]}"
        d.mkdir(parents=True, exist_ok=True)
        for s in surfaces:
            _write_png(d / f"{s.id}.png", s.alpha >= scan.ALPHA_ON)
        meta = {
            "room_id": room_id, "room_image": room_image, "kind": kind, "action": "removed",
            "surface_ids": [s.id for s in surfaces], "labels": [s.label for s in surfaces],
            "made_by": [s.source for s in surfaces],
            "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        tmp = _tmp(d / "meta.json")
        tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        os.replace(tmp, d / "meta.json")  # last: marks the record complete
    except Exception:
        log.warning("training log: could not record the removal of %s in %s", first, room_id, exc_info=True)
