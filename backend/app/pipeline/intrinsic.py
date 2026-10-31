"""Lighting of a room photo without its surfaces' pattern: intrinsic decomposition (optional).

Careaga & Aksoy, "Intrinsic Image Decomposition via Ordinal Shading" (2023) and its
"Colorful Diffuse" pipeline (2024), package `intrinsic` (github.com/compphoto/Intrinsic,
weights v2.1). The photo splits into albedo (the old tiles, grout, wood grain...) and
diffuse shading (shadows, darker corners, window light); the renderer lights the new
tile with the shading alone. It runs once per room at upload; the result is cached next
to the room scan. Without the package `get_decomposer()` returns None and the renderer
falls back to the blurred luminance of the old surface.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import contextmanager

import cv2
import numpy as np

from .. import storage

log = logging.getLogger(__name__)

WEIGHTS = os.environ.get("MARBLE_INTRINSIC_WEIGHTS", "v2.1")  # a release name of load_models
PROCESS_SIDE = 1024  # long side of the photo as the networks see it


@contextmanager
def _offline_backbones():
    """Build the networks' backbones without torch.hub.

    `altered_midas` builds its encoders with `torch.hub.load` (GitHub code download, an
    API call that is rate-limited, ImageNet weights that the pipeline's own weights then
    overwrite). The same architectures come from torchvision (ResNeXt-101 32x8d, as
    facebookresearch/WSL-Images) and timm (tf_efficientnet_lite3, as
    rwightman/gen-efficientnet-pytorch), with identical parameter names."""
    from altered_midas import blocks
    import timm
    import torch
    import torchvision

    def resnext101_wsl(use_pretrained, in_chan=3, group_width=8, aa=False):
        resnet = torchvision.models.resnet.ResNet(
            torchvision.models.resnet.Bottleneck, [3, 4, 23, 3], groups=32, width_per_group=group_width)
        if in_chan != 3:
            resnet.conv1 = torch.nn.Conv2d(in_chan, 64, 7, 2, 3, bias=False)
        return blocks._make_resnet_backbone(resnet)

    def efficientnet_lite3(use_pretrained, exportable=False, in_chan=3):
        net = timm.create_model("tf_efficientnet_lite3", pretrained=False, exportable=exportable)
        if in_chan != 3:
            net.conv_stem = blocks.Conv2dSame(in_chan, 32, kernel_size=(3, 3), stride=(2, 2), bias=False)
        out = torch.nn.Module()
        # timm folds gen-efficientnet's act1 into bn1: an Identity keeps the indices (and keys).
        out.layer1 = torch.nn.Sequential(net.conv_stem, net.bn1, torch.nn.Identity(), *net.blocks[0:2])
        out.layer2 = torch.nn.Sequential(*net.blocks[2:3])
        out.layer3 = torch.nn.Sequential(*net.blocks[3:5])
        out.layer4 = torch.nn.Sequential(*net.blocks[5:9])
        return out

    saved = blocks._make_pretrained_resnext101_wsl, blocks._make_pretrained_efficientnet_lite3
    blocks._make_pretrained_resnext101_wsl, blocks._make_pretrained_efficientnet_lite3 = resnext101_wsl, efficientnet_lite3
    try:
        yield
    finally:
        blocks._make_pretrained_resnext101_wsl, blocks._make_pretrained_efficientnet_lite3 = saved


def _cast_module():
    import torch

    class Cast(torch.nn.Module):
        """Runs a network in `dtype` (fp16 on CUDA) for a pipeline that feeds it float32."""

        def __init__(self, net, dtype):
            super().__init__()
            self.net, self.dtype = net, dtype

        def forward(self, x):
            return self.net(x.to(self.dtype)).float()

    return Cast


class IntrinsicDecomposer:
    name = "intrinsic-v2"

    def __init__(self):
        import torch
        from intrinsic.pipeline import load_models

        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.dtype = torch.float16 if self.device == "cuda" else torch.float32
        with _offline_backbones():
            nets = load_models(WEIGHTS, stage=4, device="cpu")
        Cast = _cast_module()
        self.models = {k: Cast(net.to(self.dtype), self.dtype) for k, net in nets.items()}
        self._on = "cpu"
        try:
            self._move(self.device, self.dtype)
        except torch.cuda.OutOfMemoryError:
            log.warning("CUDA out of memory loading the intrinsic model; using CPU")
            torch.cuda.empty_cache()
            self.device, self.dtype = "cpu", torch.float32
            self._move("cpu", torch.float32)
        self._lock = threading.Lock()
        log.info("Intrinsic decomposition loaded (%s) on %s", WEIGHTS, self.device)

    def _move(self, device, dtype) -> None:
        if self._on == device:
            return
        self._on = None  # until every network has moved: a failed move must not short-circuit the next
        for m in self.models.values():
            m.net.to(device, dtype)
            m.dtype = dtype
        self._on = device

    def _run(self, rgb: np.ndarray, device, dtype) -> np.ndarray:
        from intrinsic.pipeline import run_pipeline

        self._move(device, dtype)
        side = min(PROCESS_SIDE, max(rgb.shape[:2]))
        with self.torch.inference_mode():
            return run_pipeline(self.models, rgb, stage=4, resize_conf=side, device=device)["dif_shd"]

    def _run_with_fallback(self, rgb: np.ndarray) -> np.ndarray:
        """On the GPU, retried once after a CUDA OOM; after a second one this photo is
        decomposed on the CPU and the networks go back to the GPU for the next."""
        torch = self.torch
        if self.device == "cpu":
            return self._run(rgb, "cpu", torch.float32)
        for attempt in (1, 2):
            try:
                return self._run(rgb, self.device, self.dtype)
            except torch.cuda.OutOfMemoryError:
                log.warning("CUDA out of memory in the intrinsic decomposition (attempt %d)", attempt)
                torch.cuda.empty_cache()
        log.warning("decomposing this photo on the CPU")
        try:
            return self._run(rgb, "cpu", torch.float32)
        finally:
            try:
                self._move(self.device, self.dtype)
            except torch.cuda.OutOfMemoryError:  # still full: the next photo tries again
                log.warning("CUDA out of memory moving the intrinsic model back; it stays on the CPU for now")
                torch.cuda.empty_cache()

    def shading(self, image_bgr: np.ndarray) -> np.ndarray:
        """Linear diffuse shading, float32 (h, w), ~1 on the photo's typical lit surface."""
        h, w = image_bgr.shape[:2]
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255
        t = time.perf_counter()
        with self._lock:
            try:
                shd = self._run_with_fallback(rgb)
            finally:
                if self.device == "cuda":
                    self.torch.cuda.empty_cache()  # release the transient peak for the other models
        lum = np.asarray(shd, np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
        lum = cv2.resize(lum, (w, h), interpolation=cv2.INTER_LINEAR)
        lum = np.maximum(lum, 1e-4)
        log.info("intrinsic shading in %.2fs", time.perf_counter() - t)
        return (lum / np.median(lum)).astype(np.float32)


# ---------------------------------------------------------------- cache


def shading_path(room_id: str):
    return storage.root() / "scans" / room_id / "shading.npy"


def save_shading(room_id: str, shading: np.ndarray) -> None:
    p = shading_path(room_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"shading.{os.getpid()}.{threading.get_ident()}.tmp.npy")
    np.save(tmp, shading.astype(np.float16))
    os.replace(tmp, p)


def shading_key(room_id: str):
    """Identifies the room's current shading map (for render's cache), None without one."""
    try:
        return room_id, shading_path(room_id).stat().st_mtime_ns
    except OSError:
        return None


def load_shading(room_id: str) -> np.ndarray | None:
    """The room's cached shading map (float32), or None (no model at upload, older room)."""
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


def get_decomposer() -> IntrinsicDecomposer | None:
    """The intrinsic model if available (MARBLE_INTRINSIC=off disables it), else None."""
    global _decomposer, _failed
    with _lock:
        if _decomposer is None and not _failed:
            if os.environ.get("MARBLE_INTRINSIC", "auto") == "off":
                _failed = True
            else:
                try:
                    _decomposer = IntrinsicDecomposer()
                except Exception as e:  # missing package, no network for weights, ...
                    log.warning("Intrinsic decomposition unavailable (%s); shading from blurred luminance", e)
                    _failed = True
        return _decomposer
