"""A room when it is uploaded, and when it is looked up again.

The upload runs the depth model, the scan and the lighting once (`estimate_geometry`,
`scan_room`, `decompose_room`); every later request finds the room and its scan again
(`find_room`, `ok_scan`). The endpoints in `app/api` call these. Nothing here reads a request; a room or a scan
that is not there is refused with the status the endpoint answers (404, 409).
"""
from __future__ import annotations

import io
import json
import logging
import time

import numpy as np
from PIL import Image
from fastapi import HTTPException

from .. import storage, training
from ..models import Room, session
from ..pipeline import depth, geometry, intrinsic, labels, objects, scan

log = logging.getLogger("marble")


def exif_focal(data: bytes, width: int, height: int) -> float | None:
    try:
        exif = Image.open(io.BytesIO(data)).getexif().get_ifd(0x8769)
        f35 = exif.get(41989)  # FocalLengthIn35mmFilm
        if f35 and 10 <= float(f35) <= 200:
            return geometry.focal_from_35mm(float(f35), width, height)
    except Exception:
        pass
    return None


def estimate_geometry(room_id: str, img: np.ndarray, focal: float | None) -> depth.RoomGeometry | None:
    """Metric 3D points of the room (cached per room), or None without MoGe."""
    est = depth.get_estimator()
    if est is None:
        return None
    t = time.perf_counter()
    try:
        geo = est.estimate(img, focal)
    except Exception:
        log.exception("geometry estimation failed for %s", room_id)
        return None
    geo.save(storage.path("geometry", f"{room_id}.npz"))
    log.info("geometry %s via %s in %.2fs (f=%.0f)", room_id, est.name, time.perf_counter() - t, geo.focal_px)
    return geo


def scan_room(room_id: str, img: np.ndarray, geo: depth.RoomGeometry | None) -> scan.RoomScan:
    """Label the photo and find its surfaces (cached per room); "unavailable" without
    the label model or MoGe geometry, or if anything fails (the manual tools still work)."""
    if geo is None:
        return scan.RoomScan("unavailable")
    labeler = labels.get_labeler()
    if labeler is None:
        return scan.RoomScan("unavailable")
    t = time.perf_counter()
    try:
        # The model's classes too, when it gives them: they tell a worktop the
        # labeller called "shelf" from a basin's rim at the same height.
        label_full = getattr(labeler, "label_full", None)
        if label_full is not None:
            label_map, hints = label_full(img)
        else:
            label_map, hints = labeler.label(img), None
        log.info("labels %s via %s in %.2fs", room_id, labeler.name, time.perf_counter() - t)
        # MoGe points are only consistent with MoGe's own focal length.
        # SAM embeds this in-memory photo; later clicks on the room (read back from the
        # saved JPEG) reuse that embedding, as clicks always did for their first image.
        result = scan.scan_room(img, label_map, geo, geo.focal_px, objects.get_refiner(room_id),
                                hints=hints)
        scan.save_scan(room_id, result)
        training.save_auto(room_id)
    except Exception:
        log.exception("room scan failed for %s", room_id)
        return scan.RoomScan("unavailable")
    log.info("scan %s in %.2fs (label + planes + alphas + quads)", room_id, time.perf_counter() - t)
    return result


def decompose_room(room_id: str, img: np.ndarray) -> None:
    """Cache the room's lighting (intrinsic shading) for every later render; without the
    model, or if it fails, renders light the tile from the photo's blurred luminance."""
    dec = intrinsic.get_decomposer()
    if dec is None:
        return
    t = time.perf_counter()
    try:
        intrinsic.save_shading(room_id, dec.shading(img))
    except Exception:
        log.exception("intrinsic decomposition failed for %s", room_id)
        return
    log.info("shading %s via %s in %.2fs", room_id, dec.name, time.perf_counter() - t)


def find_room(room_id: str) -> Room:
    with session() as s:
        room = s.get(Room, room_id)
    if not room:
        raise HTTPException(404, "room not found")
    return room


def scan_summary(room_id: str) -> dict:
    """What the room's scan holds, from its scan.json alone (the alphas are not read)."""
    p = scan._dir(room_id) / "scan.json"
    try:
        meta = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"scan_status": "none", "surfaces": 0, "hand_surfaces": 0}
    surfaces = meta.get("surfaces", [])
    return {"scan_status": meta.get("status", "none"), "surfaces": len(surfaces),
            "hand_surfaces": sum(s.get("made_by") == "hand" for s in surfaces)}


def ok_scan(room_id: str) -> scan.RoomScan:
    room_scan = scan.load_scan(room_id)
    if room_scan is None or room_scan.status != "ok":
        raise HTTPException(409, "this room has no automatic scan")
    return room_scan


SURFACE_NAMES = {"floor": ("floor", "Floor"), "wall": ("wall", "Wall"), "countertop": ("counter", "Countertop")}
