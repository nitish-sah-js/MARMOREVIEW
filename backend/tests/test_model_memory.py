"""The models share one small GPU: each keeps off it what it does not need.

On a 6 GB card the scan's models (MoGe, the label model, SAM) and Marigold did not
fit together; the driver paged GPU memory into system RAM and Marigold's 2.5 s took
16-55 s per photo. Marigold's text encoder now leaves the GPU once the (fixed,
empty) prompt is embedded, MoGe waits on the CPU between photos, and the models
are loaded when the server starts.
"""
from __future__ import annotations

import threading

import numpy as np
import pytest
import torch

from app import main
from app.pipeline import depth, intrinsic


class _Encoder:
    def __init__(self):
        self.moved_to = []

    def __call__(self, ids):
        return [torch.ones(1, 2, 4)]

    def to(self, device):
        self.moved_to.append(device)
        return self


class _Tokens:
    model_max_length = 77

    def __call__(self, prompt, **kw):
        assert prompt == ""

        class Out:
            input_ids = torch.zeros(1, 2, dtype=torch.long)
        return Out()


class _Pipe:
    target_properties = {"target_names": ["albedo", "shading", "residual"]}

    def __init__(self):
        self.tokenizer, self.text_encoder, self.empty_text_embedding = _Tokens(), _Encoder(), None


def test_marigold_embeds_the_empty_prompt_and_drops_its_text_encoder():
    pipe = _Pipe()
    dec = intrinsic.MarigoldDecomposer(pipe=pipe)
    dec.device = "cpu"
    dec._text_encoder_off_gpu(pipe)
    # the pipeline only calls its text encoder while this is None
    assert pipe.empty_text_embedding is not None and tuple(pipe.empty_text_embedding.shape) == (1, 2, 4)
    assert pipe.text_encoder.moved_to == ["cpu"]


class _Moge:
    def __init__(self, fail=False):
        self.events, self.fail = [], fail

    def to(self, device):
        self.events.append(f"to {device}")
        return self

    def infer(self, x, fov_x=None):
        self.events.append("infer")
        if self.fail:
            raise RuntimeError("boom")
        h, w = x.shape[1:]
        return {"points": torch.ones(h, w, 3), "mask": torch.ones(h, w, dtype=torch.bool),
                "intrinsics": torch.tensor([[0.8, 0, 0.5], [0, 0.8, 0.5], [0, 0, 1]])}


def _estimator(model, device="cpu"):
    est = depth.MogeEstimator.__new__(depth.MogeEstimator)
    est.torch, est.device, est.model, est.park = torch, device, model, True
    est._lock = threading.Lock()
    return est


def test_moge_is_on_the_gpu_only_while_it_runs():
    model = _Moge()
    geo = _estimator(model, "cuda" if torch.cuda.is_available() else "cpu").estimate(
        np.zeros((40, 60, 3), np.uint8))
    assert geo.points.shape[-1] == 3
    assert model.events[1] == "infer" and model.events[-1] == "to cpu"


def test_moge_goes_back_to_the_cpu_when_it_fails():
    model = _Moge(fail=True)
    with pytest.raises(RuntimeError):
        _estimator(model).estimate(np.zeros((40, 60, 3), np.uint8))
    assert model.events[-1] == "to cpu"


def test_the_models_are_loaded_when_the_server_starts(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_MODELS", tuple((n, (lambda n=n: calls.append(n))) for n in
                                                ("geometry", "labels", "segmenter", "lighting")))
    monkeypatch.setenv("MARBLE_PRELOAD", "on")
    thread = main._preload_models()
    thread.join(10)
    assert calls == ["geometry", "labels", "segmenter", "lighting"]  # an upload's order


def test_no_preload_when_it_is_off(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_MODELS", (("geometry", lambda: calls.append(1)),))
    monkeypatch.setenv("MARBLE_PRELOAD", "off")
    assert main._preload_models() is None and not calls


def test_one_failing_model_does_not_stop_the_others(monkeypatch):
    calls = []

    def broken():
        raise RuntimeError("no weights")
    monkeypatch.setattr(main, "_MODELS", (("geometry", broken), ("labels", lambda: calls.append(1))))
    monkeypatch.setenv("MARBLE_PRELOAD", "on")
    main._preload_models().join(10)
    assert calls == [1]
