"""The jobs waiting for a GPU worker, and who is at which.

The workers are programs on other machines (`app/worker.py`). They ask for work
(`take`), say they are still at it (`alive`) and bring the answer (`finish`, `fail`);
the request that needs the answer waits for it (`submit`, `wait`). Two lanes: a room's
scan takes seconds, and a click in the editor must not stand behind one.

A worker that goes silent loses its job: it goes back to the front, for the next one.
The board is this process's own, like the line of `scan_queue.py`: one server, any
number of workers.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field

LANES = ("scan", "clicks")
LEASE_S = 20.0  # a worker says it is alive every few seconds; silent for this long, it is gone
ONLINE_S = 20.0  # a lane nobody has asked for work in for this long has no worker
ATTEMPTS = 3  # a photo that brings three workers down is the photo's fault


class NoWorker(Exception):
    """No worker is there to do it."""


class TookTooLong(Exception):
    """The answer did not come in the time there was."""


class JobFailed(Exception):
    """The worker could not do it (its reason, for the log)."""


@dataclass(eq=False)
class Job:
    lane: str
    meta: dict
    files: dict[str, bytes]
    ticket: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: str = "waiting"  # waiting | running | done | failed
    attempts: int = 0
    worker: str = ""
    until: float = 0.0  # the worker must be heard from before this
    answer: tuple[dict, dict[str, bytes]] = ({}, {})
    error: str = ""


class Board:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._changed = threading.Condition()
        self._jobs: list[Job] = []  # in order; a job leaves it when its answer was taken
        self._seen = {lane: clock() for lane in LANES}  # (a server that just started: the workers are coming back)

    # ---------------------------------------------------------- who needs the answer

    def submit(self, lane: str, meta: dict, files: dict[str, bytes] | None = None, ticket: str = "") -> Job:
        job = Job(lane, meta, files or {}, ticket)
        with self._changed:
            self._jobs.append(job)
        return job

    def wait(self, job: Job, timeout: float) -> tuple[dict, dict[str, bytes]]:
        """The job's answer. However it ends, the job is off the board after it."""
        end = time.monotonic() + timeout
        with self._changed:
            try:
                while True:
                    self._sweep()
                    if job.state == "done":
                        return job.answer
                    if job.state == "failed":
                        raise JobFailed(job.error)
                    if self._clock() - self._seen[job.lane] > ONLINE_S:
                        raise NoWorker(job.lane)
                    left = end - time.monotonic()
                    if left <= 0:
                        raise TookTooLong(job.lane)
                    self._changed.wait(min(left, 1.0))  # (awake now and then: a silent worker tells nobody)
            finally:
                self._jobs.remove(job)

    def ahead(self, ticket: str) -> int | None:
        """How many rooms go before this ticket's (0: it is being scanned); None: not on the board."""
        with self._changed:
            waiting = 0
            for job in self._jobs:
                if job.state == "waiting" and job.lane == "scan":
                    waiting += 1
                if job.ticket == ticket and ticket:
                    return waiting if job.state == "waiting" else 0
        return None

    # ---------------------------------------------------------- the workers

    def take(self, lane: str, worker: str) -> Job | None:
        """The next job of the lane, now this worker's; None when there is none."""
        with self._changed:
            self._seen[lane] = self._clock()
            self._sweep()
            job = next((j for j in self._jobs if j.lane == lane and j.state == "waiting"), None)
            if job is not None:
                job.state, job.worker = "running", worker
                job.attempts += 1
                job.until = self._clock() + LEASE_S
            return job

    def alive(self, job_id: str) -> bool:
        """The worker is still at it. False: nobody needs the answer any more."""
        with self._changed:
            job = self._open(job_id)
            if job is None:
                return False
            self._seen[job.lane] = self._clock()
            job.until = self._clock() + LEASE_S
            return True

    def finish(self, job_id: str, meta: dict, files: dict[str, bytes]) -> bool:
        """The answer (the first one that comes). False: nobody needs it any more."""
        return self._end(job_id, "done", answer=(meta, files))

    def fail(self, job_id: str, error: str) -> bool:
        return self._end(job_id, "failed", error=error)

    # ---------------------------------------------------------- inside the lock

    def _open(self, job_id: str) -> Job | None:
        return next((j for j in self._jobs if j.id == job_id and j.state in ("waiting", "running")), None)

    def _end(self, job_id: str, state: str, **what) -> bool:
        with self._changed:
            job = self._open(job_id)
            if job is None:
                return False
            job.state = state
            for name, value in what.items():
                setattr(job, name, value)
            self._changed.notify_all()
            return True

    def _sweep(self) -> None:
        """Take the jobs back from the workers that went silent. (A job keeps its place
        in the list, so it is the front one again.)"""
        now = self._clock()
        for job in self._jobs:
            if job.state == "running" and now > job.until:
                job.state, job.error = ("waiting", "") if job.attempts < ATTEMPTS else (
                    "failed", f"{job.attempts} workers went silent on it, the last was {job.worker}")
                self._changed.notify_all()


board = Board()
