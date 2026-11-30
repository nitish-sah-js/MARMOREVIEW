"""The API's routes, written down for the browser's tests.

The browser's client (`frontend/src/api.ts`) names every route by hand, so nothing
stopped it from sending a PUT to a route that only answers to PATCH: the profile and
the admin's seller buttons answered 405 that way. `frontend/src/__fixtures__/routes.json`
is the list of routes the server really has; the browser's `apiContract.test.ts` checks
every call against it, and this test keeps the list true.

After adding, removing or changing a route, write the list again:

    FREEZE_ROUTES=1 .venv/Scripts/python -m pytest -q tests/test_routes_fixture.py
"""
from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path

import pytest

FIXTURE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "__fixtures__" / "routes.json"


def routes() -> list[str]:
    """Every `/api/*` route as "METHOD path", its path parameters written `{X}`."""
    from app.main import app

    out = set()
    for path, ops in app.openapi()["paths"].items():
        if not path.startswith("/api/"):
            continue
        for method in ops:
            if method != "parameters":
                out.add(f"{method.upper()} {re.sub(r'{[^}]+}', '{X}', path)}")
    return sorted(out)


def test_the_fixture_matches_the_routes():
    now = routes()
    assert len(now) >= 40, "the route list is nearly empty: the app's routes were not found"
    if os.environ.get("FREEZE_ROUTES"):
        with io.open(FIXTURE, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(now, indent=2) + "\n")
        pytest.skip(f"wrote {len(now)} routes to {FIXTURE.name}")
    assert FIXTURE.exists(), "frontend/src/__fixtures__/routes.json is missing: run with FREEZE_ROUTES=1"
    frozen = json.loads(io.open(FIXTURE, encoding="utf-8").read())
    assert frozen == now, (
        "the routes changed: run this test with FREEZE_ROUTES=1, then the browser's tests "
        f"(only in the code: {sorted(set(now) - set(frozen))}; only in the fixture: {sorted(set(frozen) - set(now))})"
    )
