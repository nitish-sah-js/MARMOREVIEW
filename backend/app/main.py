"""The app: its middleware, its routers, the models' warm-up and the built frontend.

The endpoints live in `app/api/`, the room logic they share in `app/services/`, the
vision and the render in `app/pipeline/`. This module only puts them together, in the
order that matters: the routers first, the built frontend (mounted at `/`) last.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from . import errors, logs, models
from .api import (accounts, admin_rooms, catalogue, compose, editor, files, phone_upload, presets, rooms,
                  tilescan, workers)
from .pipeline import config, depth, intrinsic, labels
from .pipeline.segment import get_segmenter
from .services import job_board

logs.setup(where=lambda: "scans run on the GPU workers" if config.gpu_on_workers() else "scans run on this PC")
log = logging.getLogger("marble")


def _allowed_origins() -> list[str]:
    """The origins the API answers to.

    The app and its API are one origin, so no CORS is needed at all; a frontend
    served from somewhere else lists its origin in MARBLE_ALLOWED_ORIGINS. A
    wildcard is not possible: the browser refuses credentials with one, and the
    session travels in a cookie.
    """
    raw = os.environ.get("MARBLE_ALLOWED_ORIGINS", "")
    return [o.strip() for o in raw.split(",") if o.strip()]


app = FastAPI(title="Marble Visualizer")
# An error nobody planned for is logged and answered in the API's own shape.
errors.install(app)

@app.on_event("startup")
def _open_database() -> None:
    """Open the database when the server starts: its tables are brought up to date
    before the first request, and a missing address or a database that does not
    answer stops the server with its reason, instead of failing every request."""
    models.engine()


# The models an upload uses, in the order it uses them (so the GPU fills the same way).
_MODELS = (("geometry", depth.get_estimator), ("labels", labels.get_labeler),
           ("segmenter", get_segmenter), ("lighting", intrinsic.get_decomposer))


def _load_models() -> None:
    t = time.perf_counter()
    for name, get in _MODELS:
        try:
            get()  # each getter loads once, under its own lock, and keeps the model
        except Exception:
            log.exception("preloading the %s model failed", name)
    log.info("models preloaded in %.1fs", time.perf_counter() - t)


@app.on_event("startup")
def _preload_models() -> threading.Thread | None:
    """Load the models when the server starts, in the background: the first upload
    then does not wait 1-2 minutes for them (an upload during the warm-up waits for
    the same model, behind its getter's lock). `MARBLE_PRELOAD=off` turns it off, and
    with `MARBLE_GPU=workers` there is nothing to load: the models are the workers'."""
    if not config.preload_enabled() or config.gpu_on_workers():
        return None
    thread = threading.Thread(target=_load_models, name="preload-models", daemon=True)
    thread.start()
    return thread


@app.on_event("startup")
def _watch_workers() -> threading.Thread | None:
    """Notice a GPU worker that went silent also while nobody uses the app."""
    if not config.gpu_on_workers():
        return None

    def watch() -> None:
        while True:
            time.sleep(2)
            try:
                job_board.board.check()
            except Exception:
                log.exception("the check of the GPU workers failed")

    thread = threading.Thread(target=watch, name="watch-workers", daemon=True)
    thread.start()
    return thread


app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)


@app.middleware("http")
async def _no_cache_on_the_way(request: Request, call_next):
    """What a seller asks for is theirs: no proxy in front of the app may keep it
    (Cloudflare keeps every .jpg and .png it is not told to leave alone, and would give
    it to whoever asks next). The browser may keep a file, and asks here before it uses
    it again; an answer of the API is kept nowhere. Refusals too."""
    response = await call_next(request)
    if request.url.path.startswith("/files/"):
        response.headers["Cache-Control"] = "private, no-cache"
    elif request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# The outermost of them, so its time is the whole request's.
app.add_middleware(logs.Requests)

# The accounts (signup, login, the profile) and the catalogues (the sellers'
# products, their libraries, the admin's views of them).
app.include_router(accounts.router)
app.include_router(catalogue.router)
# The tile scan: where the tile is in a seller's photo, and its preview.
app.include_router(tilescan.router)
# A room (its upload, its scan, its surfaces), the manual editor, the room view.
app.include_router(rooms.router)
# A room photo from the phone to the computer (the QR on the first screen).
app.include_router(phone_upload.router)
app.include_router(editor.router)
app.include_router(compose.router)
# The preset rooms: a seller's own, and the ones the admin shares.
app.include_router(presets.router)
# The admin's rooms and the real-room benchmark.
app.include_router(admin_rooms.router)
# What the GPU workers ask: the next job, and where its answer goes.
app.include_router(workers.router)
# The files (who may have one) and the health check.
app.include_router(files.router)

# The built frontend, last: it is mounted at `/`, so a router included after it
# would never be reached.
_frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _frontend.is_dir():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
