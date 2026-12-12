"""MoGe-2's weights are loaded from a fixed commit, never from a repo's moving `main`.

On 2026-12-11 the author emptied `Ruicheng/moge-2-vitl-normal` (the weights moved
to `microsoft/moge-2-vitl-normal`, under a non-commercial licence). Loaded from
`main`, the download answered 404, MoGe-2 was "unavailable" and every room lost
its depth points and its scan. The pinned commit is the MIT release, byte for byte
the file the app was built on.
"""
from __future__ import annotations

import re

import pytest

from app.pipeline import depth

moge_v2 = pytest.importorskip("moge.model.v2")


class _Loaded:
    def eval(self):
        return self

    def to(self, device):
        return self


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def from_pretrained(name, **kw):
        seen.append((name, kw))
        return _Loaded()

    monkeypatch.setattr(moge_v2.MoGeModel, "from_pretrained", staticmethod(from_pretrained))
    monkeypatch.setenv("MARBLE_MOGE_PARK", "on")
    monkeypatch.delenv("MARBLE_MOGE_REVISION", raising=False)
    return seen


def test_the_default_weights_come_from_a_fixed_commit(calls):
    depth.MogeEstimator()
    (name, kw), = calls
    assert name == "Ruicheng/moge-2-vitl-normal"
    assert re.fullmatch(r"[0-9a-f]{40}", kw.get("revision") or "")  # a commit, not "main"


def test_a_revision_can_be_set(calls, monkeypatch):
    monkeypatch.setenv("MARBLE_MOGE_REVISION", "abc")
    depth.MogeEstimator()
    assert calls[0][1]["revision"] == "abc"


def test_another_model_is_not_given_the_default_models_commit(calls, monkeypatch):
    monkeypatch.setattr(depth, "MOGE_MODEL_ID", "microsoft/moge-2-vitl-normal")
    depth.MogeEstimator()
    assert calls[0][1].get("revision") is None
