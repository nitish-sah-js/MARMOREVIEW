"""A GPU worker: it takes jobs from the app over the internet and brings the answers.

    cd backend
    .venv/Scripts/python -m app.worker

It needs the address of the app and the key the app knows its workers by, in this
machine's `.env.local` or the shell:

    MARBLE_SERVER=https://the-apps-address
    MARBLE_WORKER_KEY=the same key as in the app's own settings

Nothing connects to a worker: it asks the app. It needs no database, keeps no room (a
job's files are removed when it is done), and any number of them may run, one a GPU.
Two jobs at once: a room's scan, and beside it the editor's clicks, so that a click
does not stand behind a scan.
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import shutil
import socket
import sys
import threading
import time

import httpx
import numpy as np

from . import storage
from .pipeline import depth, intrinsic, labels, segment
from .services import gpu, scanning, wire
from .services.job_board import LANES, LEASE_S

log = logging.getLogger("marble.worker")

ALIVE_EVERY_S = LEASE_S / 4
ASK_TIMEOUT_S = 60.0


class Wrong(Exception):
    """The app does not take this worker: its key or its version."""


# ------------------------------------------------------------------ the jobs


def _own(name: str) -> str:
    """A room's name on this machine: never the app's own folder, when both share a disk."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name):
        raise ValueError("not a room's id")
    return f"worker-{name}"


def do_room(meta: dict, files: dict[str, bytes]) -> tuple[dict, dict[str, bytes]]:
    """The steps asked for, with the same code the app runs on its own GPU."""
    room, steps, focal = _own(meta["room"]), meta["steps"], meta.get("focal")
    img = storage.decode_image(files["photo.jpg"], storage.MAX_ROOM_SIDE)
    folder, points = storage.root() / "scans" / room, storage.path("geometry", f"{room}.npz")
    out: dict[str, bytes] = {}
    try:
        geo = scanning.estimate_geometry(room, img, focal) if gpu.POINTS in steps else None
        if points.exists():
            out["points.npz"] = points.read_bytes()
        if gpu.SURFACES in steps:
            scanning.scan_room(room, img, geo, keep_for_training=False)
        if gpu.LIGHT in steps:
            scanning.decompose_room(room, img)
        for p in folder.glob("*") if folder.is_dir() else ():
            if p.name in ("shading.npy", "shading.json"):
                out[p.name.replace("shading", "light")] = p.read_bytes()
            elif p.suffix in (".png", ".json"):
                out[f"scan/{p.name}"] = p.read_bytes()
        return {}, out
    finally:
        points.unlink(missing_ok=True)
        shutil.rmtree(folder, ignore_errors=True)


def do_segment(meta: dict, files: dict[str, bytes]) -> tuple[dict, dict[str, bytes]]:
    """One question to the click segmenter. The room keeps its name, so the photo's
    embedding is made once for all the clicks on it."""
    seg, call, args = segment.get_segmenter(), meta["call"], meta["args"]
    key, img = _own(meta["key"]), storage.decode_image(files["photo.jpg"], 1 << 16)
    scores = None
    if call == "segment":
        masks = seg.segment(key, img, args["points"], args["labels"])
    elif call not in ("predict_boxes", "predict_points"):
        raise ValueError(f"no such call: {call!r}")
    elif not hasattr(seg, call):
        masks = None
    elif call == "predict_boxes":
        given = args["point_labels"]
        masks = seg.predict_boxes(key, img, np.asarray(args["boxes"], np.float32), np.asarray(args["points"], np.float32),
                                  None if given is None else np.asarray(given, np.int32))
    else:
        found = seg.predict_points(key, img, np.asarray(args["points"], np.float32))
        masks = None if found is None else [m for m, _ in found]
        scores = None if found is None else [np.asarray(s).tolist() for _, s in found]
    if masks is None:
        return {"shape": None}, {}
    masks = np.asarray(masks, bool)
    return {"shape": list(masks.shape), "scores": scores}, {"masks": wire.pack_bits(masks)}


_DO = {"room": do_room, "segment": do_segment}


def work(package: bytes) -> tuple[str, bytes]:
    """(the job's id, the package that answers it). A job that fails is answered too."""
    meta, files = wire.unpack(package)
    t = time.perf_counter()
    try:
        answer = wire.pack(*_DO[meta["do"]](meta, files))
        log.info("%s done in %.1fs", meta["do"], time.perf_counter() - t)
    except Exception as e:
        log.exception("a %s job failed", meta.get("do"))
        answer = wire.pack({"error": f"{type(e).__name__}: {e}"})
    return meta["id"], answer


# ------------------------------------------------------------------ the lane


class Lane(threading.Thread):
    """Asks for the jobs of one lane, one after the other, until `stop`."""

    def __init__(self, client: httpx.Client, lane: str, name: str, stop: threading.Event):
        super().__init__(name=f"lane-{lane}", daemon=True)
        self.client, self.lane, self.worker, self.stop = client, lane, name, stop

    def run(self) -> None:
        pause, told = 1.0, False
        while not self.stop.is_set():
            try:
                self.once()
                if told:
                    log.info("%s: connected again", self.lane)
                pause, told = 1.0, False
            except Wrong as e:
                log.error("%s: %s", self.lane, e)
                pause, told = 30.0, True
                self.stop.wait(pause)
            except Exception as e:  # the app restarts, the internet is away: ask again
                if not told:
                    log.warning("%s: the app does not answer (%s: %s); asking again", self.lane, type(e).__name__, e)
                told = True
                self.stop.wait(pause)
                pause = min(pause * 2, 10.0)

    def once(self) -> bool:
        """Ask for one job and do it; False when there was none."""
        r = self.client.post("/api/workers/next",
                             params={"lane": self.lane, "worker": self.worker, "version": wire.VERSION})
        if r.status_code in (401, 409):
            raise Wrong("the app does not know this key (MARBLE_WORKER_KEY)" if r.status_code == 401
                        else r.json()["detail"])
        r.raise_for_status()
        if r.status_code == 204:
            return False
        # The app gives the job to another worker when it does not hear from this one.
        done = threading.Event()
        job_id = wire.unpack(r.content)[0]["id"]
        threading.Thread(target=self._alive, args=(job_id, done), daemon=True).start()
        try:
            _, answer = work(r.content)
            for wait in (1, 3, None):  # an answer of ten seconds' work is worth a second try
                try:
                    self.client.post(f"/api/workers/jobs/{job_id}/done", content=answer).raise_for_status()
                    break
                except httpx.HTTPError:
                    if wait is None:
                        raise
                    time.sleep(wait)
        finally:
            done.set()
        return True

    def _alive(self, job_id: str, done: threading.Event) -> None:
        while not done.wait(ALIVE_EVERY_S):
            try:
                self.client.post(f"/api/workers/jobs/{job_id}/alive")
            except Exception:
                pass  # the next one, or the answer itself, gets through


# ------------------------------------------------------------------ the program


def missing_models() -> list[str]:
    """Load every model; the names of those that are not there. A worker without one
    would answer every upload with a room that has no surfaces."""
    out = []
    if depth.get_estimator() is None:
        out.append("the depth model")
    if labels.get_labeler() is None:
        out.append("the label model")
    if not hasattr(segment.get_segmenter(), "predict_boxes"):
        out.append("SAM 2")
    if intrinsic.enabled() and intrinsic.get_decomposer() is None:
        out.append("the lighting model")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--server", default=os.environ.get("MARBLE_SERVER", ""), help="the app's address (default: MARBLE_SERVER)")
    ap.add_argument("--name", default=socket.gethostname(), help="what the app's log calls this worker")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    key = os.environ.get("MARBLE_WORKER_KEY", "").strip()
    server = args.server.strip().rstrip("/")
    if not server or not key:
        print("Set MARBLE_SERVER (the app's address) and MARBLE_WORKER_KEY in .env.local.", file=sys.stderr)
        return 2
    if server.startswith("http://") and not re.match(r"http://(127\.0\.0\.1|localhost)(:|/|$)", server):
        log.warning("%s is not https: the key and the photos can be read on the way", server)

    log.info("loading the models")
    t = time.perf_counter()
    missing = missing_models()
    if missing:
        print(f"This worker cannot start without {', '.join(missing)}: see the log above, and the README "
              "(requirements-ml.txt).", file=sys.stderr)
        return 1
    log.info("models loaded in %.1fs; asking %s for work", time.perf_counter() - t, server)
    stop = threading.Event()
    with httpx.Client(base_url=server, headers={"Authorization": f"Bearer {key}"}, timeout=ASK_TIMEOUT_S) as client:
        lanes = [Lane(client, lane, args.name, stop) for lane in LANES]
        for lane in lanes:
            lane.start()
        try:
            while all(lane.is_alive() for lane in lanes):
                time.sleep(1)
        except KeyboardInterrupt:
            stop.set()
            return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
