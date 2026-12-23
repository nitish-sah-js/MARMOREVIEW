"""What the app and the GPU workers write in the terminal (and in `serve.log` /
`worker.log`, when a file takes the output).

One line has the time, the level, a short name and the message. A terminal gets colour
and a file gets the date instead. What nobody needs on an ordinary day (a request that
went well, a scan's inner steps, the libraries' own talk) is written only with
`MARBLE_LOG=debug`. `NO_COLOR` turns the colour off.
"""
from __future__ import annotations

import copy
import logging
import os
import sys
import time
import warnings

SLOW_S = 5.0
# These wait by nature: a worker's ask for work is held open, an upload is scanned
# inside its request (and the scan has a line of its own).
_WAITS = {("POST", "/api/workers/next"), ("POST", "/api/rooms")}

_RESET, _GREY, _DIM = "\x1b[0m", "\x1b[90m", "\x1b[2m"
_GREEN, _CYAN, _YELLOW, _RED = "\x1b[32m", "\x1b[36m", "\x1b[33m", "\x1b[1;31m"
# `log.info(..., extra=logs.GOOD)`: the colour of the whole line, whatever its level.
GOOD, STARTED, LEFT, BAD = ({"tint": t} for t in (_GREEN, _CYAN, _YELLOW, _RED))

_LEVELS = {logging.DEBUG: ("DEBUG", _GREY), logging.INFO: ("INFO ", _DIM), logging.WARNING: ("WARN ", _YELLOW),
           logging.ERROR: ("ERROR", _RED), logging.CRITICAL: ("ERROR", _RED)}
# None of them is a level's or an event's colour.
_NAMES = [f"\x1b[1;38;5;{n}m" for n in (75, 213, 208, 141, 180, 45, 205, 111)]
_given: dict[str, str] = {}


def clean(text: str, most: int = 500) -> str:
    """Text from outside, safe in a line: it cannot start a line or a colour of its own."""
    return "".join(c if c.isprintable() else "?" for c in str(text)[:most])


def colour_of(name: str) -> str:
    """A worker's colour: the next free one the first time, the same one after."""
    return _given.setdefault(name, _NAMES[len(_given) % len(_NAMES)])


class Who(str):
    """A worker in a message: its name (in its own colour) and its card."""

    name: str

    def __new__(cls, name: str, card: str = "") -> "Who":
        who = super().__new__(cls, f"{name} ({card})" if card else name)
        who.name = name
        return who


class Steps:
    """How long the steps of one piece of work took. `done(name)` ends a step; a name that
    comes again is added up. The CPU time is the whole process's, over every core: work
    done beside it at the same moment is in it."""

    def __init__(self):
        self._start = self._last = time.perf_counter()
        self._cpu = time.process_time()
        self._took: dict[str, float] = {}

    def done(self, name: str) -> None:
        now = time.perf_counter()
        self._took[name] = self._took.get(name, 0.0) + now - self._last
        self._last = now

    def __str__(self) -> str:
        return (f"{self._last - self._start:.2f}s, {time.process_time() - self._cpu:.2f}s of CPU time ("
                + ", ".join(f"{name} {s:.2f}s" for name, s in self._took.items()) + ")")


# ------------------------------------------------------------------ the format


class _Format(logging.Formatter):
    def __init__(self, colour: bool):
        super().__init__(datefmt="%H:%M:%S" if colour else "%Y-%m-%d %H:%M:%S")
        self.colour = colour

    def formatMessage(self, record: logging.LogRecord) -> str:
        level, paint = _LEVELS.get(record.levelno, (record.levelname, ""))
        parts = record.name.split(".")
        name = {"marble": "app", "uvicorn": "server"}.get(record.name) or (
            "server" if parts[0] == "uvicorn" else parts[-1] if parts[0] in ("marble", "app") else parts[0])
        if not self.colour:
            return f"{record.asctime}  {level}  {name:<9}  {record.message}"
        tint = getattr(record, "tint", paint if record.levelno >= logging.WARNING else "")
        text = record.message
        if isinstance(record.args, tuple) and any(isinstance(a, Who) for a in record.args):
            again = copy.copy(record)
            again.args = tuple(f"{_RESET}{colour_of(a.name)}{a}{_RESET}{tint}" if isinstance(a, Who) else a
                               for a in record.args)
            text = again.getMessage()
        return (f"{_GREY}{record.asctime}{_RESET}  {paint}{level}{_RESET}  {_GREY}{name:<9}{_RESET}  "
                f"{tint}{text}{_RESET}")

    def usesTime(self) -> bool:
        return True


class _Stderr(logging.StreamHandler):
    """Writes to what `sys.stderr` is now, not to what it was when the log was set up."""

    def __init__(self):
        logging.Handler.__init__(self)

    @property
    def stream(self):
        return sys.stderr


def _ansi_works() -> bool:
    """Colour codes in this terminal. An old Windows console must be told to read them."""
    if os.name != "nt":
        return True
    import ctypes

    kernel = ctypes.windll.kernel32
    kernel.GetStdHandle.restype = ctypes.c_void_p
    handle, mode = ctypes.c_void_p(kernel.GetStdHandle(-12)), ctypes.c_uint32()
    return bool(kernel.GetConsoleMode(handle, ctypes.byref(mode))
                and kernel.SetConsoleMode(handle, mode.value | 4))  # ENABLE_VIRTUAL_TERMINAL_PROCESSING


# ------------------------------------------------------------------ what is left out


class _Quiet(logging.Filter):
    """The libraries' lines that say nothing; and the server's address becomes the one
    line that says the app is ready."""

    where = staticmethod(lambda: "")
    debug = False

    def filter(self, record: logging.LogRecord) -> bool:
        text = str(record.msg)
        if record.exc_info and getattr(record.exc_info[1], "_marble_told", False):
            return False
        if self.debug:
            return True
        if text.startswith("Uvicorn running on") and isinstance(record.args, tuple) and len(record.args) == 3:
            where = self.where()
            record.msg, record.tint = "ready at %s://%s:%d" + (f", {where}" if where else ""), _GREEN
            return True
        if record.name.startswith("uvicorn"):
            return record.levelno > logging.INFO or text == "Shutting down"
        if record.name.startswith("alembic"):
            return not text.startswith(("Context impl", "Will assume"))
        # (transformers' is harmless, see CLAUDE.md; the hub's asks for an account nobody needs)
        return not any(t in record.getMessage() for t in ("LOAD REPORT", "unauthenticated requests"))


def debug_on() -> bool:
    return os.environ.get("MARBLE_LOG", "").strip().lower() == "debug"


_handler: logging.Handler | None = None
_quiet = _Quiet()


def told(error: BaseException) -> None:
    """This error is in the log: the server, which gets it too, need not write it again."""
    error._marble_told = True


def setup(where=lambda: "") -> None:
    """Take over the process's log. `where` ends the line that says the server is ready.
    uvicorn sets its own log up before it imports the app, so this comes after it."""
    global _handler
    debug = debug_on()
    colour = bool(getattr(sys.stderr, "isatty", lambda: False)()) and not os.environ.get("NO_COLOR") and _ansi_works()
    _quiet.debug, _quiet.where = debug, where
    root = logging.getLogger()
    if _handler is not None:
        root.removeHandler(_handler)
    _handler = _Stderr()
    _handler.setFormatter(_Format(colour))
    root.addHandler(_handler)
    root.setLevel(logging.INFO if debug else logging.WARNING)
    for name in ("marble", "app"):
        logging.getLogger(name).setLevel(logging.DEBUG if debug else logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "alembic.runtime.migration"):
        logging.getLogger(name).setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # `Requests` below tells them
    for name in ("uvicorn.error", "alembic.runtime.migration", "transformers.utils.loading_report",
                 "transformers.modeling_utils", "huggingface_hub.utils._http"):
        logging.getLogger(name).addFilter(_quiet)  # (the same one twice is kept once)
    if not debug:  # read by the libraries when they are first imported
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        warnings.filterwarnings("ignore", category=FutureWarning)  # what a library will rename one day


# ------------------------------------------------------------------ the requests


class Requests:
    """One line for a request that was refused, failed or took long; the others only with
    `MARBLE_LOG=debug`. Never the part after the `?`."""

    log = logging.getLogger("marble.http")

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        status, start = 0, time.perf_counter()

        async def sending(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        await self.app(scope, receive, sending)  # (an unexpected error is `errors.py`'s to tell)
        self._tell(scope["method"], scope["path"], status, time.perf_counter() - start, scope.get("client"))

    def _tell(self, method: str, path: str, status: int, took: float, client) -> None:
        level, slow = logging.DEBUG, took > SLOW_S and (method, path) not in _WAITS
        if status >= 500:
            level = logging.ERROR
        elif slow or status >= 400:
            level = logging.WARNING
        if status == 401 and path == "/api/auth/me" or status in (401, 409) and path.startswith("/api/workers/"):
            level = logging.DEBUG  # not signed in yet; a worker's refusal has its own words
        self.log.log(level, "%s %s answered %d in %.1fs%s%s", method, clean(path, 200), status, took,
                     " (slow)" if slow else "", f" from {client[0]}" if client and status >= 400 else "")
