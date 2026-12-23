"""The jobs waiting for a GPU worker, and who is at which.

The workers are programs on other machines (`app/worker.py`). They ask for work
(`take`), say they are still at it (`alive`) and bring the answer (`finish`, `fail`);
the request that needs the answer waits for it (`submit`, `wait`). Two lanes: a room's
scan takes seconds, and a click in the editor must not stand behind one.

A worker that goes silent loses its job: it goes back to the front, for the next one.
The board tells the log who joined, who left and who did what; `check`, every few
seconds, is what notices a silent one when nobody asks for anything.
The board is this process's own, like the line of `scan_queue.py`: one server, any
number of workers.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field

from .. import logs

log = logging.getLogger("marble.workers")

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


def kind_of(meta: dict) -> str:
    """What a job is called: a scan, the lighting or depth of a room made again, a click."""
    if meta.get("do") == "segment":
        return "click"
    steps = meta.get("steps", ["scan"])
    return "scan" if "scan" in steps else "lighting" if "light" in steps else "depth"


def title(meta: dict) -> str:
    """A job in the log: what it is and the start of its room's id (a tile's photo has none)."""
    room = str(meta.get("room") or meta.get("key") or "?")
    return f"{kind_of(meta)} {'tile' if room.startswith('tile-') else room[:4]}"


def lasted(seconds: float) -> str:
    """45s, 12m, 2h 10m"""
    m = int(seconds) // 60
    return f"{int(seconds)}s" if m < 1 else f"{m}m" if m < 60 else f"{m // 60}h {m % 60}m"


@dataclass(eq=False)
class Worker:
    """One run of the worker program, from its first ask for work until it leaves."""

    name: str
    card: str
    since: float
    heard: float
    done: dict[str, int] = field(default_factory=dict)  # by what they were (`kind_of`)
    failed: int = 0

    @property
    def who(self) -> logs.Who:
        return logs.Who(self.name, self.card)

    def summary(self, now: float) -> str:
        did = [f"{n} {kind}{'s' if n != 1 and kind in ('scan', 'click') else ''}" for kind, n in self.done.items()]
        did += [f"{self.failed} failed"] * bool(self.failed)
        return f"after {lasted(now - self.since)}: {', '.join(did) or 'no work'}"


@dataclass(eq=False)
class Job:
    lane: str
    meta: dict
    files: dict[str, bytes]
    ticket: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: str = "waiting"  # waiting | running | done | failed
    attempts: int = 0
    worker: Worker | None = None
    came: float = 0.0
    taken: float = 0.0
    until: float = 0.0  # the worker must be heard from before this
    answer: tuple[dict, dict[str, bytes]] = ({}, {})
    error: str = ""


class Board:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._changed = threading.Condition()
        self._jobs: list[Job] = []  # in order; a job leaves it when its answer was taken
        self._seen = {lane: clock() for lane in LANES}  # (a server that just started: the workers are coming back)
        self._workers: dict[str, Worker] = {}  # by the id of their run
        self._gone: set[str] = set()  # the runs that said goodbye (an ask of theirs may still be held open)

    # ---------------------------------------------------------- who needs the answer

    def submit(self, lane: str, meta: dict, files: dict[str, bytes] | None = None, ticket: str = "") -> Job:
        job = Job(lane, meta, files or {}, ticket, came=self._clock())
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

    def take(self, lane: str, worker: str, run: str = "", card: str = "") -> Job | None:
        """The next job of the lane, now this worker's; None when there is none. `run` is the
        id of this run of the worker's program (one of before that knows it by its name)."""
        run = run or f"name {worker}"
        with self._changed:
            if run in self._gone:
                return None
            now = self._seen[lane] = self._clock()
            me = self._workers.get(run)
            if me is None:
                me = self._workers[run] = Worker(worker or "a worker", card or "unknown GPU", now, now)
                log.info("+ %s joined (%d online)", me.who, len(self._workers), extra=logs.GOOD)
            me.heard = now
            self._sweep()
            job = next((j for j in self._jobs if j.lane == lane and j.state == "waiting"), None)
            if job is not None:
                job.state, job.worker, job.taken = "running", me, now
                job.attempts += 1
                job.until = now + LEASE_S
                if lane == "scan":
                    log.info("%s: %s took it, waited %.1fs", title(job.meta), me.who, now - job.came, extra=logs.STARTED)
            return job

    def alive(self, job_id: str, run: str = "") -> bool:
        """The worker is still at it. False: nobody needs the answer any more."""
        with self._changed:
            self._hear(job_id, run)
            job = self._open(job_id)
            if job is None:
                return False
            self._seen[job.lane] = self._clock()
            job.until = self._clock() + LEASE_S
            return True

    def finish(self, job_id: str, meta: dict, files: dict[str, bytes], run: str = "") -> bool:
        """The answer (the first one that comes). False: nobody needs it any more."""
        return self._end(job_id, "done", run, answer=(meta, files))

    def fail(self, job_id: str, error: str, run: str = "") -> bool:
        return self._end(job_id, "failed", run, error=error)

    def leave(self, run: str) -> None:
        """The worker was stopped and says so: what it was at goes back to the front now."""
        with self._changed:
            me = self._workers.pop(run, None)
            if me is None:
                return
            self._gone.add(run)
            log.info("- %s left %s (%s)", me.who, me.summary(self._clock()), self._online(), extra=logs.LEFT)
            for job in self._jobs:
                if job.state == "running" and job.worker is me:
                    job.state = "waiting"
                    job.attempts -= 1  # it did not bring the worker down
                    log.warning("%s: back in the line, %s left it", title(job.meta), me.who)

    def check(self) -> None:
        """Notice the workers that went silent."""
        with self._changed:
            self._sweep()

    # ---------------------------------------------------------- inside the lock

    def _open(self, job_id: str) -> Job | None:
        return next((j for j in self._jobs if j.id == job_id and j.state in ("waiting", "running")), None)

    def _hear(self, job_id: str, run: str) -> Worker | None:
        """The worker that speaks about a job: the run it names, else whoever took the job."""
        me = self._workers.get(run) if run else next((j.worker for j in self._jobs if j.id == job_id), None)
        if me is not None:
            me.heard = self._clock()
        return me

    def _online(self) -> str:
        return f"{len(self._workers)} online" + ("" if self._workers else ": scans will be refused")

    def _end(self, job_id: str, state: str, run: str, **what) -> bool:
        with self._changed:
            me = self._hear(job_id, run)
            job = self._open(job_id)
            if job is None:
                return False
            me = me or job.worker
            kind, took = kind_of(job.meta), self._clock() - job.taken
            who = me.who if me else logs.Who("a worker")
            if state == "done":
                if me:
                    me.done[kind] = me.done.get(kind, 0) + 1
                log.info("%s: done by %s in %.1fs", title(job.meta), who, took, extra=logs.GOOD)
            else:
                if me:
                    me.failed += 1
                log.error("%s: failed on %s after %.1fs: %s", title(job.meta), who, took, logs.clean(what["error"]))
            job.state = state
            for name, value in what.items():
                setattr(job, name, value)
            self._changed.notify_all()
            return True

    def _sweep(self) -> None:
        """Take the jobs back from the workers that went silent. (A job keeps its place
        in the list, so it is the front one again.)"""
        now = self._clock()
        for run, w in list(self._workers.items()):
            if now - w.heard > ONLINE_S:
                del self._workers[run]
                log.warning("- %s went silent %s ago, %s (%s)", w.who, lasted(now - w.heard), w.summary(now),
                            self._online(), extra=logs.BAD)
        for job in self._jobs:
            if job.state == "running" and now > job.until:
                if job.attempts < ATTEMPTS:
                    job.state = "waiting"
                    log.warning("%s: back in the line, %s went silent on it (try %d of %d)", title(job.meta),
                                job.worker.who, job.attempts, ATTEMPTS)
                else:
                    job.state = "failed"
                    job.error = f"{job.attempts} workers went silent on it, the last was {job.worker.name}"
                    log.error("%s: given up, %s", title(job.meta), job.error)
                self._changed.notify_all()


board = Board()
