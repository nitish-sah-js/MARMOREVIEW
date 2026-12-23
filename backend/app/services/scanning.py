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

from . import gpu, room_files, scan_queue
from .. import auth, logs, storage, training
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
    log.debug("geometry %s via %s in %.2fs (f=%.0f)", room_id, est.name, time.perf_counter() - t, geo.focal_px)
    return geo


def scan_room(room_id: str, img: np.ndarray, geo: depth.RoomGeometry | None,
              keep_for_training: bool = True) -> scan.RoomScan:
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
        log.debug("labels %s via %s in %.2fs", room_id, labeler.name, time.perf_counter() - t)
        # MoGe points are only consistent with MoGe's own focal length.
        # SAM embeds this in-memory photo; later clicks on the room (read back from the
        # saved JPEG) reuse that embedding, as clicks always did for their first image.
        result = scan.scan_room(img, label_map, geo, geo.focal_px, objects.get_refiner(room_id),
                                hints=hints)
        scan.save_scan(room_id, result)
        if keep_for_training:
            training.save_auto(room_id)
    except Exception:
        log.exception("room scan failed for %s", room_id)
        return scan.RoomScan("unavailable")
    log.debug("scan %s in %.2fs (label + planes + alphas + quads)", room_id, time.perf_counter() - t)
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
    log.debug("shading %s via %s in %.2fs", room_id, dec.name, time.perf_counter() - t)


def scan_upload(room_id: str, img: np.ndarray, focal: float | None,
                ticket: str = "") -> tuple[depth.RoomGeometry | None, scan.RoomScan]:
    """The models' part of an upload: the depth points, the scan, the lighting. On this
    machine's GPU one room at a time (`scan_queue`), or on whichever worker is free."""
    if not gpu.on_workers():
        came = time.perf_counter()
        with scan_queue.turn(ticket):
            t = time.perf_counter()
            log.info("scan %s: started on this PC, waited %.1fs", room_id[:4], t - came, extra=logs.STARTED)
            geo = estimate_geometry(room_id, img, focal)
            room_scan = scan_room(room_id, img, geo)
            decompose_room(room_id, img)
            _done_here("scan", room_id, t)
        return geo, room_scan
    gpu.work_on_room(room_id, storage.get_bytes("rooms", f"{room_id}.jpg"), focal,
                     [gpu.POINTS, gpu.SURFACES, gpu.LIGHT], ticket)
    training.save_auto(room_id)
    points = storage.path("geometry", f"{room_id}.npz")
    geo = depth.RoomGeometry.load(points) if points.exists() else None
    return geo, scan.load_scan(room_id) or scan.RoomScan("unavailable")


def _done_here(what: str, room_id: str, since: float) -> None:
    log.info("%s %s: done by %s in %.1fs", what, room_id[:4], logs.Who("this PC", gpu.card()),
             time.perf_counter() - since, extra=logs.GOOD)


def ahead(ticket: str) -> int | None:
    """How many rooms are before the upload that carries this ticket (0: it is being
    scanned; None: it is not in the line)."""
    return gpu.board.ahead(ticket) if gpu.on_workers() else scan_queue.ahead(ticket)


def remake(room: Room) -> None:
    """Make the room's depth points and its lighting map again from its photo, where
    this machine does not hold them: they are megabytes each and are not kept in the
    bucket. Without the models nothing is made, and the room is drawn without them."""
    no_points = not storage.path("geometry", f"{room.id}.npz").exists()
    no_light = not storage.path("scans", f"{room.id}/shading.npy").exists()
    if not (no_points or no_light):
        return
    if gpu.on_workers():
        steps = [gpu.POINTS] * no_points + [gpu.LIGHT] * no_light
        try:
            gpu.work_on_room(room.id, storage.get_bytes("rooms", room.image), room.focal_exif_px, steps)
        except HTTPException as e:  # no worker now: drawn without them, and tried again next time
            log.warning("room %s: its points and lighting were not made again (%s)", room.id, e.detail)
        return
    img = storage.load_image("rooms", room.image)
    with scan_queue.turn():  # the models: in the line, like an upload's scan
        t = time.perf_counter()
        if no_points:
            estimate_geometry(room.id, img, room.focal_exif_px)
        if no_light:
            decompose_room(room.id, img)
        _done_here("lighting" if no_light else "depth", room.id, t)


def find_room(room_id: str) -> Room:
    """The room, whoever it belongs to (the admin's routes, the scripts). A room this
    machine does not hold is fetched from the bucket first."""
    with session() as s:
        room = s.get(Room, room_id)
    if not room:
        raise HTTPException(404, "room not found")
    if room_files.ensure_local(room) or room.files == "slim":
        remake(room)
        room = room_files.mark_full(room)
    return room


def own_room(room_id: str, user: auth.Caller) -> Room:
    """The room, if the caller may see it: whoever uploaded it, and the admin. Somebody
    else's answers 404 like a room that is not there, so an id cannot be probed."""
    room = find_room(room_id)
    if not auth.can_see_room(user, room):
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


def room_block(room: Room, user: auth.Caller, room_scan: scan.RoomScan | None = None) -> dict:
    """A room as the API gives it to `user`: its photo, its size, its scan (the one
    given, else the stored one), what it is called when it is a preset, and whether it
    is the caller's own (`mine`: the admin opens every room, but only its owner keeps
    one as a preset)."""
    preset = {"name": room.preset_name, "shared": room.preset != "seller"} if room.preset != "none" else None
    return {"id": room.id, "image_url": storage.url("rooms", room.image), "width": room.width,
            "height": room.height, "preset": preset, "mine": room.owner_id == user.id and not auth.is_guest(user),
            "scan": scan.scan_block(room_scan if room_scan is not None else scan.load_scan(room.id))}
