"""What the terminal shows (`app/logs.py`): one format, colour in a terminal only, and
nothing that nobody needs."""
from __future__ import annotations

import io
import logging

import pytest

from app import logs


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture()
def shown(monkeypatch):
    """`shown(terminal=..)`: the log set up as in the app; gives what was written."""
    monkeypatch.delenv("MARBLE_LOG", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(logs, "_ansi_works", lambda: True)

    def start(terminal=False, **kw):
        out = Terminal() if terminal else io.StringIO()
        monkeypatch.setattr("sys.stderr", out)
        logs.setup(**kw)
        return out

    yield start
    monkeypatch.undo()
    logs.setup()


def test_a_line_has_its_time_its_level_and_a_short_name(shown):
    out = shown()
    logging.getLogger("marble.workers").warning("%s went", "pc1")
    logging.getLogger("app.pipeline.depth").info("loaded")
    logging.getLogger("marble").error("no")
    a, b, c = out.getvalue().splitlines()
    assert a[:2] == "20" and a[19:] == "  WARN   workers    pc1 went"  # (a file: the date too, no colour)
    assert b[19:] == "  INFO   depth      loaded" and c[19:] == "  ERROR  app        no"


def test_a_terminal_gets_colour_and_a_file_does_not(shown, monkeypatch):
    who = logs.Who("office-pc", "RTX 4060")
    say = lambda: logging.getLogger("marble.workers").info("+ %s joined", who, extra=logs.GOOD)  # noqa: E731
    out = shown(terminal=True)
    say()
    assert "\x1b[" in out.getvalue() and "office-pc (RTX 4060)" in out.getvalue()
    assert out.getvalue()[out.getvalue().index("m") + 1:][2] == ":"  # the hour, no date
    out = shown()
    say()
    assert "\x1b" not in out.getvalue() and "+ office-pc (RTX 4060) joined" in out.getvalue()
    monkeypatch.setenv("NO_COLOR", "1")
    out = shown(terminal=True)
    say()
    assert "\x1b" not in out.getvalue()


def test_each_worker_keeps_a_colour_of_its_own():
    a, b = logs.colour_of("one-pc"), logs.colour_of("two-pc")
    assert a != b and logs.colour_of("one-pc") == a


def test_what_a_worker_calls_itself_cannot_write_a_line_of_its_own():
    assert logs.clean("pc\n\x1b[31mERROR", 64) == "pc??[31mERROR"
    assert logs.clean("x" * 99, 64) == "x" * 64


def test_the_inner_steps_and_the_libraries_are_quiet_unless_asked(shown, monkeypatch):
    def say():
        logging.getLogger("marble").debug("gate snap")
        logging.getLogger("httpx").info("chatter")
        logging.getLogger("alembic.runtime.migration").info("Context impl %s.", "PostgresqlImpl")
        logging.getLogger("uvicorn.error").info("Waiting for application startup.")
        logging.getLogger("alembic.runtime.migration").info("Running upgrade 1 -> 2")
        logging.getLogger("httpx").warning("a warning")

    out = shown()
    say()
    assert [line.split("  ")[-1].strip() for line in out.getvalue().splitlines()] == ["Running upgrade 1 -> 2", "a warning"]
    monkeypatch.setenv("MARBLE_LOG", "debug")
    out = shown()
    say()
    assert len(out.getvalue().splitlines()) == 6


def test_the_server_says_once_that_it_is_ready(shown):
    out = shown(where=lambda: "scans run on the GPU workers")
    logging.getLogger("uvicorn.error").info("Uvicorn running on %s://%s:%d (Press CTRL+C to quit)", "http", "127.0.0.1", 8000)
    assert "ready at http://127.0.0.1:8000, scans run on the GPU workers" in out.getvalue()


# ------------------------------------------------------------------ the requests


@pytest.fixture()
def site():
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from app import errors

    app = FastAPI()
    errors.install(app)

    @app.get("/api/answer/{code}")
    def answer(code: int):
        if code >= 400:
            raise HTTPException(code)

    @app.post("/api/workers/next")
    @app.post("/api/rooms")
    @app.get("/api/auth/me")
    def refused():
        raise HTTPException(401)

    @app.post("/api/workers/fine")
    def fine():
        return 1

    @app.get("/boom")
    def boom():
        raise RuntimeError("the disk is full")

    app.add_middleware(logs.Requests)
    return TestClient(app, raise_server_exceptions=False)


def test_only_the_requests_that_went_wrong_are_shown(site, shown):
    web, out = site, shown()
    web.get("/api/answer/200")
    web.get("/api/auth/me")  # everybody who is not signed in yet
    web.post("/api/workers/next")  # told in the workers' own words
    assert out.getvalue() == ""
    web.get("/api/answer/404?secret=1")
    web.get("/api/answer/503")
    a, b = out.getvalue().splitlines()
    assert "WARN " in a and "GET /api/answer/404 answered 404" in a and "secret" not in a
    assert "ERROR" in b and "answered 503" in b


def test_a_slow_request_is_shown_but_not_the_ones_that_wait_by_nature(site, shown, monkeypatch):
    web, out = site, shown()
    monkeypatch.setattr(logs, "SLOW_S", -1.0)
    web.post("/api/workers/fine")
    assert "slow" in out.getvalue() and "WARN" in out.getvalue()
    before = out.getvalue()
    web.post("/api/workers/next")
    assert out.getvalue() == before


def test_an_unexpected_error_is_told_once(site, shown):
    """The error's handler logs it and Starlette raises it again, for uvicorn to log too."""
    web, out = site, shown()
    web.get("/boom")
    assert out.getvalue().count("Traceback") == 1 and "answered" not in out.getvalue()
    e = RuntimeError("x")
    logs.told(e)
    logging.getLogger("uvicorn.error").error("Exception in ASGI application\n", exc_info=e)
    assert out.getvalue().count("Traceback") == 1
    logging.getLogger("uvicorn.error").error("Exception in ASGI application\n", exc_info=RuntimeError("y"))
    assert "RuntimeError: y" in out.getvalue()


def test_the_steps_of_a_piece_of_work_add_up(monkeypatch):
    clock = iter([10.0, 10.5, 11.5, 11.75])
    cpu = iter([1.0, 4.0])
    monkeypatch.setattr(logs.time, "perf_counter", lambda: next(clock))
    monkeypatch.setattr(logs.time, "process_time", lambda: next(cpu))
    steps = logs.Steps()
    for name in ("load", "walls", "load"):
        steps.done(name)
    assert str(steps) == "1.75s, 3.00s of CPU time (load 0.75s, walls 1.00s)"
