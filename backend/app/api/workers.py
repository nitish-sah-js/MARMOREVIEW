"""What the GPU workers ask (`app/worker.py`): the next job, and a place for its answer.

A worker is a program with the key `MARBLE_WORKER_KEY`, not a person with an account: it
gets the photo it works on and nothing else. Without a key set here, nobody is a worker.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from ..services import wire
from ..services.job_board import LANES, board

log = logging.getLogger("marble.gpu")
router = APIRouter()

HOLD_S = 15.0  # how long an ask for work is held open before "nothing"
MIN_KEY = 24


def require_worker(request: Request) -> None:
    key = os.environ.get("MARBLE_WORKER_KEY", "").strip()
    scheme, _, sent = (request.headers.get("authorization") or "").partition(" ")
    if len(key) < MIN_KEY or scheme.lower() != "bearer" or not hmac.compare_digest(sent.strip().encode(), key.encode()):
        raise HTTPException(401, "not a worker")


async def _package(request: Request) -> tuple[dict, dict[str, bytes]]:
    """The body, read up to the size an answer may have."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > wire.MAX_BYTES:
            raise HTTPException(413, "too large")
    try:
        return await run_in_threadpool(wire.unpack, bytes(data))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/workers/next", dependencies=[Depends(require_worker)])
async def next_job(request: Request, lane: str = "", worker: str = "", version: int = 0):
    """The next job of a lane, as a package; 204 after a while when there is none."""
    if version != wire.VERSION:
        raise HTTPException(409, f"this worker speaks version {version}, the app {wire.VERSION}: update it")
    if lane not in LANES:
        raise HTTPException(422, f"lane: one of {', '.join(LANES)}")
    end = time.monotonic() + HOLD_S
    while True:
        job = board.take(lane, worker[:64])
        if job is not None:
            return Response(await run_in_threadpool(wire.pack, {**job.meta, "id": job.id}, job.files),
                            media_type="application/zip")
        if time.monotonic() > end or await request.is_disconnected():
            return Response(status_code=204)
        await asyncio.sleep(0.1)


@router.post("/api/workers/jobs/{job_id}/alive", dependencies=[Depends(require_worker)])
def job_alive(job_id: str):
    """The worker is still at it; `wanted` false: nobody needs the answer any more."""
    return {"wanted": board.alive(job_id)}


@router.post("/api/workers/jobs/{job_id}/done", dependencies=[Depends(require_worker)])
async def job_done(job_id: str, request: Request):
    meta, files = await _package(request)
    if "error" in meta:
        return {"wanted": board.fail(job_id, str(meta["error"])[:500])}
    return {"wanted": board.finish(job_id, meta, files)}
