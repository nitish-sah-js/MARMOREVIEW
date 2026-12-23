"""The one answer to an error nobody planned for.

An endpoint that means to refuse a request raises an `HTTPException` with the status
and the sentence the browser shows; a value FastAPI refuses is a 422 with the fields
it refused. Neither is touched here. What is left is the exception nobody raised on
purpose (a file that is not there, a model that fell over): without a handler it left
the server as plain text, which the browser cannot read a `detail` out of. Here it is
logged with its traceback and answered in the API's own shape.
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import logs

log = logging.getLogger("marble")

UNEXPECTED = "Something went wrong on the server."


def install(app: FastAPI) -> None:
    """Answer every unexpected exception with a logged 500 `{"detail": ...}`."""

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        # the reason goes to the log, not to the caller: it may name a path or a row
        log.error("%s %s failed", request.method, request.url.path, exc_info=exc)
        logs.told(exc)  # Starlette raises it again, and uvicorn would write it a second time
        return JSONResponse(status_code=500, content={"detail": UNEXPECTED})
