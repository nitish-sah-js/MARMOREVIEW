"""The README must tell the truth about the API and the settings.

The README is the reference a new person reads first, so a route that exists
but is not documented (or a documented route that is gone) is a real defect.
This test keeps the two in step.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pytest

README = Path(__file__).resolve().parents[2] / "README.md"
BACKEND = Path(__file__).resolve().parents[1]


def _readme() -> str:
    return io.open(README, encoding="utf-8").read()


def _routes() -> set[tuple[str, str]]:
    from app.main import app

    out = set()
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if method != "parameters":
                out.add((method.upper(), path))
    return out


def _documented() -> set[tuple[str, str]]:
    """The routes the README's API table lists."""
    out = set()
    for line in _readme().splitlines():
        m = re.match(r"\|\s*(GET|POST|PUT|DELETE|PATCH)\s*\|\s*`([^`]+)`", line)
        if m:
            out.add((m.group(1), m.group(2)))
    return out


def _normalise(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{X}", path)


def test_every_route_is_documented():
    code = {(_normalise(p), m) for m, p in _routes()}
    doc = {(_normalise(p), m) for m, p in _documented()}
    assert code - doc == set(), "routes the code has and the README does not"


def test_the_readme_does_not_invent_routes():
    code = {(_normalise(p), m) for m, p in _routes()}
    doc = {(_normalise(p), m) for m, p in _documented()}
    assert doc - code == set(), "routes the README lists and the code does not"


def test_every_setting_is_mentioned():
    """A `MARBLE_*` the code reads but the README never names is a secret waiting
    to be discovered."""
    names = set()
    for path in list((BACKEND / "app").rglob("*.py")) + list((BACKEND / "scripts").rglob("*.py")):
        source = io.open(path, encoding="utf-8").read()
        # a setting, not the tail of a constant (`MAX_MARBLE_SIDE`)
        names |= set(re.findall(r'(?<![A-Z_])MARBLE_[A-Z_]+', source))
    readme = _readme()
    missing = sorted(n for n in names if n not in readme)
    assert missing == [], f"settings the README does not mention: {missing}"


@pytest.mark.parametrize("doc", ["README.md", "CLAUDE.md", "AGENTS.md"])
def test_the_documents_have_no_stale_shop_key(doc):
    """The shared shop key is gone; no document may still point at it.

    A document may *say* that it is gone - that is the point - but it may not
    send the reader to an endpoint or a page that no longer exists.
    """
    path = Path(__file__).resolve().parents[2] / doc
    text = io.open(path, encoding="utf-8").read()
    assert "/api/shop/" not in text, f"{doc} still mentions the old shop endpoints"
    assert "#shop" not in text, f"{doc} still points at the old #shop page"
    for line in text.splitlines():
        if "X-Shop-Key" in line:
            assert ("no longer" in line or "gone" in line), \
                f"{doc} still tells the reader to use the X-Shop-Key header: {line}"
