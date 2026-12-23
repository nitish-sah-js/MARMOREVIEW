"""Where the GPU models run: in this process (`MARBLE_GPU=here`, the default), or on
the workers (`MARBLE_GPU=workers`: programs on other machines, `app/worker.py`, that
take jobs from `job_board.py`). With workers this process never loads a model.

A worker is another machine, perhaps a rented one: what it sends is checked before it
becomes a room's file (`_keep`), and no name it sends becomes a path.
"""
from __future__ import annotations

import io
import json
import logging
import re
import sys

import cv2
import numpy as np
from fastapi import HTTPException

from .. import storage
from ..pipeline import config, depth, scan
from ..pipeline.segment import get_segmenter
from . import wire
from .job_board import JobFailed, NoWorker, TookTooLong, board, title

log = logging.getLogger("marble.gpu")

# Cloudflare cuts a request after 125 s: the upload is told before that.
SCAN_WAIT_S = 110.0
CLICK_WAIT_S = 45.0

OFFLINE = "The scanner is not connected right now. Please try again in a few minutes."
BUSY = "Many rooms are being scanned right now. Please try again in a minute."
FAILED = "The scanner could not work on this photo. Please try again."

on_workers = config.gpu_on_workers


def card() -> str:
    """This machine's graphics card, for the log. Asked once the models are loaded: it
    never loads torch itself, and without a model on a card it is the processor."""
    torch = sys.modules.get("torch")
    if torch is None or not torch.cuda.is_initialized():
        return "CPU"
    return re.sub(r"NVIDIA |GeForce | GPU$", "", torch.cuda.get_device_name())


def _ask(lane: str, meta: dict, files: dict[str, bytes], timeout: float, ticket: str = ""):
    """The workers' answer; 503 with a sentence for the browser when there is none."""
    job = board.submit(lane, meta, files, ticket)
    try:
        return board.wait(job, timeout)
    except NoWorker:
        log.warning("%s: refused, no GPU worker is online", title(meta))
        raise HTTPException(503, OFFLINE) from None
    except TookTooLong:
        log.warning("%s: given up after %.0fs, %s", title(meta), timeout,
                    f"{job.worker.name} was still at it" if job.state == "running" else "every GPU worker was busy")
        raise HTTPException(503, BUSY) from None
    except JobFailed:  # (the board has told which worker, and why)
        raise HTTPException(503, FAILED) from None


# ------------------------------------------------------------------ a room

POINTS, LIGHT, SURFACES = "points", "light", "scan"
_SCAN_FILE = re.compile(r"scan/([a-z0-9-]+\.png|scan\.json)")
_SURFACE_ID = re.compile(r"[a-z0-9-]+")


def work_on_room(room_id: str, photo: bytes, focal: float | None, steps: list[str], ticket: str = "") -> None:
    """Have a worker do these steps for a room (its depth points, its surfaces, its
    lighting), and keep the files it makes, as the models would have left them here. A
    step the worker's models could not do leaves no file."""
    _, files = _ask("scan", {"do": "room", "room": room_id, "focal": focal, "steps": steps},
                    {"photo.jpg": photo}, SCAN_WAIT_S, ticket)
    size = cv2.imdecode(np.frombuffer(photo, np.uint8), cv2.IMREAD_COLOR).shape[:2]
    try:
        keep = _checked(files, size, steps)
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as e:
        log.error("a worker's answer for room %s is not a scan: %s", room_id, e)
        raise HTTPException(503, FAILED) from None
    with scan.room_lock(room_id):
        for kind, name, data in keep:
            storage.put_bytes(kind, name.format(room=room_id), data)


def _checked(files: dict[str, bytes], size: tuple[int, int], steps: list[str]) -> list[tuple[str, str, bytes]]:
    """(kind, name, bytes) of what may be kept, the scan's own record last. Raises for
    anything that is not what it should be."""
    keep = []
    if POINTS in steps and "points.npz" in files:
        geo = depth.RoomGeometry.load(io.BytesIO(files["points.npz"]))
        if geo.points.ndim != 3 or geo.points.shape != (*geo.valid.shape, 3) or geo.stride < 1:
            raise ValueError("the depth points are not a grid")
        keep.append(("geometry", "{room}.npz", files["points.npz"]))
    if LIGHT in steps and "light.npy" in files:
        if np.load(io.BytesIO(files["light.npy"])).shape[:2] != size:
            raise ValueError("the lighting map is not the photo's size")
        if not isinstance(json.loads(files["light.json"]).get("model"), str):
            raise ValueError("the lighting map does not say whose it is")
        keep += [("scans", "{room}/shading.npy", files["light.npy"]),
                 ("scans", "{room}/shading.json", files["light.json"])]
    if SURFACES in steps and "scan/scan.json" in files:
        names = [n for n in files if n.startswith("scan/")]
        bad = [n for n in names if not _SCAN_FILE.fullmatch(n)]
        if bad:
            raise ValueError(f"a scan has no file {bad[0]!r}")
        for s in json.loads(files["scan/scan.json"])["surfaces"]:
            # the id names files from now on
            if not _SURFACE_ID.fullmatch(s["id"]) or f"scan/{s['id']}.png" not in files:
                raise ValueError(f"surface {s['id']!r} has no outline")
        for n in names:
            if n.endswith(".png"):
                img = cv2.imdecode(np.frombuffer(files[n], np.uint8), cv2.IMREAD_UNCHANGED)
                if img is None or img.shape[:2] != size:
                    raise ValueError(f"{n} is not the photo's size")
        names.sort(key=lambda n: n.endswith("scan.json"))
        keep += [("scans", "{room}/" + n.removeprefix("scan/"), files[n]) for n in names]
    return keep


# ------------------------------------------------------------------ the editor's clicks


class WorkerSegmenter:
    """The click segmenter on a worker, asked like the one in this process
    (`pipeline.segment.SamSegmenter`)."""

    name = "sam2"

    def _call(self, call: str, key: str, image_bgr: np.ndarray, args: dict) -> tuple[dict, np.ndarray | None]:
        ok, jpeg = cv2.imencode(".jpg", image_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
        meta, files = _ask("clicks", {"do": "segment", "call": call, "key": key, "args": args},
                           {"photo.jpg": jpeg.tobytes()}, CLICK_WAIT_S)
        shape = meta.get("shape")
        if shape is None:
            return meta, None
        try:
            masks = wire.unpack_bits(files["masks"], shape)
            if masks.shape[-2:] != image_bgr.shape[:2]:
                raise ValueError("the mask is not the photo's size")
        except (KeyError, TypeError, ValueError) as e:
            log.error("a worker's answer to %s is no mask: %s", call, e)
            raise HTTPException(503, FAILED) from None
        return meta, masks

    def segment(self, room_id: str, image_bgr: np.ndarray, points, labels) -> np.ndarray:
        _, mask = self._call("segment", room_id, image_bgr,
                             {"points": _list(points), "labels": _list(labels)})
        if mask is None or mask.ndim != 2:
            raise HTTPException(503, FAILED)
        return mask

    # The two below are help for a loop, which is drawn without them when they answer
    # None: a worker that is away must not stop the editor.

    def predict_boxes(self, room_id: str, image_bgr: np.ndarray, boxes, points, point_labels=None):
        try:
            _, masks = self._call("predict_boxes", room_id, image_bgr,
                                  {"boxes": _list(boxes), "points": _list(points),
                                   "point_labels": None if point_labels is None else _list(point_labels)})
        except HTTPException:
            return None
        return None if masks is None or masks.ndim != 4 or len(masks) != len(boxes) else list(masks)

    def predict_points(self, room_id: str, image_bgr: np.ndarray, points):
        try:
            meta, masks = self._call("predict_points", room_id, image_bgr, {"points": _list(points)})
        except HTTPException:
            return None
        if masks is None or masks.ndim != 4:
            return None
        scores = np.asarray(meta.get("scores"), np.float32)
        return list(zip(masks, scores)) if scores.shape == masks.shape[:2] else None


def _list(values) -> list:
    return np.asarray(values).tolist()


_worker_segmenter = WorkerSegmenter()


def segmenter():
    """The click segmenter, wherever it runs."""
    return _worker_segmenter if on_workers() else get_segmenter()
