"""What the API says when something goes wrong that nobody planned for.

An exception no endpoint raised on purpose used to leave the server as a bare
"Internal Server Error" in plain text: the browser could not read a `detail` in it and
showed "500 Internal Server Error". `errors.install` answers it in the API's own shape
and logs it with its traceback. Every answer an endpoint gives on purpose (an
HTTPException, a refused value) is exactly as it was.
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app import errors


class _Size(BaseModel):
    width_mm: float = Field(gt=0)


def _app() -> FastAPI:
    app = FastAPI()
    errors.install(app)

    @app.get("/boom")
    def boom():
        raise RuntimeError("the disk is full")

    @app.get("/missing")
    def missing():
        raise HTTPException(404, "no such room")

    @app.post("/size")
    def size(body: _Size):
        return {"ok": True}

    return app


def _client() -> TestClient:
    # the server passes the error on after answering (so it reaches its own log too)
    return TestClient(_app(), raise_server_exceptions=False)


def test_an_unexpected_error_is_logged_and_answers_500(caplog):
    with caplog.at_level(logging.ERROR, logger="marble"):
        r = _client().get("/boom")
    assert r.status_code == 500
    assert r.json() == {"detail": "Something went wrong on the server."}
    # the reason is in the log, with where it happened, and not in the answer
    assert "the disk is full" in caplog.text
    assert "GET /boom" in caplog.text
    assert "the disk is full" not in r.text


def test_an_answer_given_on_purpose_is_as_it_was():
    r = _client().get("/missing")
    assert r.status_code == 404
    assert r.json() == {"detail": "no such room"}


def test_a_refused_value_is_as_it_was():
    r = _client().post("/size", json={"width_mm": 0})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert isinstance(detail, list) and detail[0]["loc"] == ["body", "width_mm"]


def test_the_app_has_the_handler():
    """The real app answers an unexpected error in the API's shape."""
    from app.main import app

    assert Exception in app.exception_handlers
