"""Lighting of a room photo without its surfaces' pattern: intrinsic decomposition.

The photo splits into albedo (the old tiles, grout, wood grain...) and diffuse shading
(shadows, darker corners, window light); the renderer lights the new tile with the
shading alone. It runs once per room at upload; the result is cached next to the room
scan. Without the model `get_decomposer()` returns None and the renderer falls back to
the blurred luminance of the old surface.

The model is Marigold IID Lighting v1.1 (prs-eth, through diffusers; CreativeML Open
RAIL++-M - commercial use allowed under its use restrictions). The cached shading
records which model made it (`shading.json`), and a map another model made is ignored:
the rooms lit by an earlier model get the fallback until `scripts/relight_rooms.py`
decomposes them again.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time

import cv2
import numpy as np

from .. import logs, storage

log = logging.getLogger(__name__)

MODEL = "marigold"  # what the cached shading records; a map from another model is ignored


def enabled() -> bool:
    """Whether the room's lighting comes from the decomposition model (on by default).

    ``off`` turns it off: cached model shading is ignored as well, and the renderer
    uses the blurred-photo fallback for every room.
    """
    value = os.environ.get("MARBLE_INTRINSIC", "auto").strip().lower()
    return value not in ("off", "0", "false", "no")


class MarigoldDecomposer:
    """Marigold-IID-Lighting v1.1 (prs-eth, CreativeML Open RAIL++-M).

    It predicts albedo, diffuse shading and a non-diffuse residual, all linear;
    the shading is only known up to scale, so it is median-normalised.
    """

    name = MODEL
    CHECKPOINT = "prs-eth/marigold-iid-lighting-v1-1"

    def __init__(self, pipe=None):
        import torch

        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        if pipe is None:
            from diffusers import MarigoldIntrinsicsPipeline
            from diffusers.utils import logging as diffusers_log

            if not logs.debug_on():
                diffusers_log.disable_progress_bar()
            dtype = torch.float16 if self.device == "cuda" else torch.float32
            kwargs = {"variant": "fp16"} if dtype == torch.float16 else {}
            pipe = MarigoldIntrinsicsPipeline.from_pretrained(self.CHECKPOINT, torch_dtype=dtype, **kwargs)
            try:
                pipe = pipe.to(self.device)
            except torch.cuda.OutOfMemoryError:
                log.warning("CUDA out of memory loading Marigold; using CPU")
                torch.cuda.empty_cache()
                self.device = "cpu"
                pipe = pipe.to("cpu", torch.float32)
            if self.device == "cuda":
                self._text_encoder_off_gpu(pipe)
            pipe.set_progress_bar_config(disable=True)  # the bars looked like a model loading
        self.pipe = pipe
        names = pipe.target_properties["target_names"]
        self._shading_index = names.index("shading")
        self._targets = len(names)
        self._lock = threading.Lock()
        log.info("Marigold intrinsic decomposition loaded on %s", self.device)

    def _text_encoder_off_gpu(self, pipe) -> None:
        """Marigold conditions on one fixed prompt: the empty one. The pipeline embeds
        it on its first call and keeps the embedding, so the text encoder (0.7 GB)
        is never used again: it is embedded here and the encoder goes to the CPU.

        On a 6 GB GPU with the scan's models loaded (MoGe, the label model, SAM) the
        encoder was what pushed Marigold over the card's memory: the driver then
        pages GPU memory into system RAM and a 2.5 s decomposition took 16-55 s.
        The output is identical (the same embedding)."""
        torch = self.torch
        with torch.inference_mode():
            ids = pipe.tokenizer("", padding="do_not_pad", max_length=pipe.tokenizer.model_max_length,
                                 truncation=True, return_tensors="pt").input_ids.to(self.device)
            pipe.empty_text_embedding = pipe.text_encoder(ids)[0]
        pipe.text_encoder.to("cpu")
        torch.cuda.empty_cache()

    def _run(self, rgb: np.ndarray) -> np.ndarray:
        generator = self.torch.Generator(device="cpu").manual_seed(0)  # the same photo, the same light
        with self.torch.inference_mode():
            out = self.pipe(rgb, generator=generator, output_type="np")
        pred = np.asarray(out.prediction, np.float32)  # (targets, h, w, 3) for one image
        return pred.reshape(-1, self._targets, *pred.shape[1:])[0, self._shading_index]

    def shading(self, image_bgr: np.ndarray) -> np.ndarray:
        """Linear diffuse shading, float32 (h, w), ~1 on the photo's typical lit surface."""
        h, w = image_bgr.shape[:2]
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255
        t = time.perf_counter()
        with self._lock:
            try:
                shd = self._run(rgb)
            finally:
                if self.device == "cuda":
                    self.torch.cuda.empty_cache()
        lum = shd @ np.array([0.299, 0.587, 0.114], np.float32)
        lum = cv2.resize(lum, (w, h), interpolation=cv2.INTER_LINEAR)
        lum = np.maximum(lum, 1e-4)
        log.debug("marigold shading in %.2fs", time.perf_counter() - t)
        return (lum / np.median(lum)).astype(np.float32)


# ---------------------------------------------------------------- cache


def shading_path(room_id: str):
    return storage.root() / "scans" / room_id / "shading.npy"


def _meta_path(room_id: str):
    return storage.root() / "scans" / room_id / "shading.json"


def save_shading(room_id: str, shading: np.ndarray) -> None:
    """Cache the room's shading, recording which model made it. The record is written
    first: a reader that sees the new map sees its model."""
    p = shading_path(room_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tag = f"{os.getpid()}.{threading.get_ident()}"
    meta = _meta_path(room_id)
    tmp_meta = meta.with_name(f"shading.{tag}.tmp.json")
    tmp_meta.write_text(json.dumps({"model": MODEL}), encoding="utf-8")
    os.replace(tmp_meta, meta)
    tmp = p.with_name(f"shading.{tag}.tmp.npy")
    np.save(tmp, shading.astype(np.float16))
    os.replace(tmp, p)


def cached_model(room_id: str) -> str | None:
    """The model that made the room's cached shading; None when it is not recorded (a
    map from before the record existed, made by an earlier model)."""
    try:
        return json.loads(_meta_path(room_id).read_text(encoding="utf-8")).get("model")
    except (OSError, ValueError):
        return None


def _usable(room_id: str) -> bool:
    """Whether the cached shading may be used now: enabled, and made by today's model."""
    return enabled() and cached_model(room_id) == MODEL


def shading_key(room_id: str):
    """Identifies the room's current shading map (for render's cache), None without one."""
    if not _usable(room_id):
        return None
    try:
        return room_id, shading_path(room_id).stat().st_mtime_ns
    except OSError:
        return None


def load_shading(room_id: str) -> np.ndarray | None:
    """The room's cached model shading, or None when the model is disabled.

    Disabling the model is authoritative: an old ``shading.npy`` is ignored so
    every room, including one scanned while the model was enabled, uses the
    blurred-photo fallback. So is the model: a map another model made is ignored
    (the room then has the fallback until it is decomposed again, see
    ``scripts/relight_rooms.py``).
    """
    if not _usable(room_id):
        return None
    p = shading_path(room_id)
    if not p.exists():
        return None
    try:
        return np.load(p).astype(np.float32)
    except (OSError, ValueError):
        log.warning("unreadable shading map %s", p)
        return None


# ---------------------------------------------------------------- singleton

_decomposer = None
_failed = False
_lock = threading.Lock()


def get_decomposer() -> MarigoldDecomposer | None:
    """The decomposition model if enabled and available, else None.

    Latched: a failed load is not retried in this process."""
    global _decomposer, _failed
    with _lock:
        if _decomposer is None and not _failed:
            if not enabled():
                _failed = True
            else:
                try:
                    _decomposer = MarigoldDecomposer()
                except Exception as e:  # missing package, no network for weights, ...
                    log.warning("Intrinsic decomposition unavailable (%s); shading from blurred luminance", e)
                    _failed = True
        return _decomposer
