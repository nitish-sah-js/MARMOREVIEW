"""Metric 3D geometry of a room photo with MoGe-2 (optional).

One forward pass per room gives a metric point per pixel (camera frame) and the
camera focal length. Surfaces are then fitted as real planes, so tile size,
perspective and roll come from measurement instead of assumptions. Without the
package the app falls back to vanishing-point geometry.
"""
from __future__ import annotations

import logging
import math
import os
import threading
from dataclasses import dataclass

import cv2
import numpy as np

log = logging.getLogger(__name__)

DEFAULT_MOGE_MODEL = "Ruicheng/moge-2-vitl-normal"
MOGE_MODEL_ID = os.environ.get("MARBLE_MOGE_MODEL", DEFAULT_MOGE_MODEL)
# The default model's weights come from this commit, never from its moving `main`: on
# 2026-12-11 the author emptied that repo (the weights moved to
# microsoft/moge-2-vitl-normal under CC BY-NC-SA 4.0) and `main` answered 404. This
# commit is the MIT release, the same file (sha256 280741fd...) the app was built on.
DEFAULT_MOGE_REVISION = "cb0e8bbd6b1e243589717c78e750b1ba4c093acf"


def moge_revision() -> str | None:
    """`MARBLE_MOGE_REVISION`, else the pinned commit for the default model (none for another)."""
    rev = os.environ.get("MARBLE_MOGE_REVISION")
    if rev:
        return rev
    return DEFAULT_MOGE_REVISION if MOGE_MODEL_ID == DEFAULT_MOGE_MODEL else None
# Points are stored on a grid with at most this many samples per side (plane fitting needs few).
STORE_SIDE = 400


@dataclass
class RoomGeometry:
    points: np.ndarray  # (h', w', 3) float32, mm, camera frame (x right, y down, z forward)
    valid: np.ndarray  # (h', w') bool
    stride: int  # points[i, j] belongs to pixel (j * stride, i * stride)
    focal_px: float

    def save(self, path) -> None:
        np.savez_compressed(path, points=self.points, valid=self.valid,
                            stride=self.stride, focal_px=self.focal_px)

    @classmethod
    def load(cls, path) -> RoomGeometry:
        d = np.load(path)
        return cls(d["points"], d["valid"], int(d["stride"]), float(d["focal_px"]))


class MogeEstimator:
    name = "moge2"

    def __init__(self):
        import torch
        from moge.model.v2 import MoGeModel

        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        # Parked on the CPU between photos (`MARBLE_MOGE_PARK`, on by default): on a
        # 6 GB GPU the scan's models and Marigold do not all fit, the driver pages
        # GPU memory into system RAM and Marigold ran 6-20x slower. Moving MoGe
        # there and back costs about 1 s per photo.
        self.park = self.device == "cuda" and os.environ.get("MARBLE_MOGE_PARK", "on").lower() not in (
            "off", "0", "false", "no")
        model = MoGeModel.from_pretrained(MOGE_MODEL_ID, revision=moge_revision()).eval()
        self.model = model if self.park else model.to(self.device)
        self._lock = threading.Lock()
        log.info("MoGe-2 loaded (%s) on %s%s", MOGE_MODEL_ID, self.device,
                 " (parked on the CPU between photos)" if self.park else "")

    def estimate(self, image_bgr: np.ndarray, focal_px: float | None = None) -> RoomGeometry:
        """`focal_px` (from EXIF) pins the camera; otherwise MoGe estimates it."""
        h, w = image_bgr.shape[:2]
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        x = self.torch.tensor(rgb, dtype=self.torch.float32, device=self.device).permute(2, 0, 1) / 255
        fov_x = math.degrees(2 * math.atan(w / 2 / focal_px)) if focal_px else None
        with self._lock, self.torch.inference_mode():
            if self.park:
                self.model.to(self.device)
            try:
                out = self.model.infer(x, fov_x=fov_x)
                points = out["points"].float().cpu().numpy() * 1000.0  # m -> mm
                valid = out["mask"].cpu().numpy().astype(bool) & np.isfinite(points).all(-1)
                # Intrinsics are normalized by image width / height.
                f = float(out["intrinsics"][0, 0].item()) * w
            finally:
                if self.park:
                    self.model.to("cpu")
        if self.park:
            del out, x  # the run's tensors, so the cache below really frees the card
            self.torch.cuda.empty_cache()
        stride = max(1, math.ceil(max(h, w) / STORE_SIDE))
        return RoomGeometry(
            points[::stride, ::stride].astype(np.float32), valid[::stride, ::stride], stride, f
        )


DA3_METRIC_ID = "depth-anything/DA3METRIC-LARGE"  # Apache-2.0 (Large/Giant/Nested are CC BY-NC)
DA3_FOCAL_ID = "depth-anything/DA3-BASE"  # Apache-2.0; estimates the camera when EXIF has none


def da3_points(out: np.ndarray, focal_px: float, width: int, height: int,
               stride: int) -> tuple[np.ndarray, np.ndarray]:
    """DA3-Metric's raw output `out` (h', w', at the network's resolution) as the room's
    points in mm on the photo's grid (`RoomGeometry`'s `points` / `valid`). Its metric
    depth is focal * out / 300 with the focal in pixels of the image the network saw:
    with the photo's focal a real room came out 3.2x too deep."""
    ph, pw = out.shape
    depth_m = (focal_px * pw / width) * out.astype(np.float64) / 300.0
    u, v = np.meshgrid(np.arange(0, width, stride), np.arange(0, height, stride))
    mx = ((u + 0.5) * pw / width - 0.5).astype(np.float32)
    my = ((v + 0.5) * ph / height - 0.5).astype(np.float32)
    z = cv2.remap(depth_m.astype(np.float32), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    pts = np.stack([(u - (width - 1) / 2) * z / focal_px, (v - (height - 1) / 2) * z / focal_px, z], -1) * 1000.0
    valid = np.isfinite(pts).all(-1) & (z > 0)
    return pts.astype(np.float32), valid


def _da3_api():
    """depth_anything_3's model class. Its `api` module imports the exporters (video,
    point clouds) at load, which need packages the app does not install and never uses:
    a stub stands in for them."""
    import sys
    import types

    name = "depth_anything_3.utils.export"
    if name not in sys.modules:
        stub = types.ModuleType(name)

        def export(*_a, **_k):
            raise RuntimeError("Depth Anything 3's exporters are not installed")

        stub.export = export
        sys.modules[name] = stub
    from depth_anything_3.api import DepthAnything3

    return DepthAnything3


class Da3Estimator:
    """Depth Anything 3 (`MARBLE_GEOMETRY=da3`, a candidate to replace MoGe-2, whose weights
    went non-commercial on 2026-12-11): DA3-Metric's depth, unprojected with the EXIF focal
    or, without one, DA3-Base's. Same contract as `MogeEstimator`; parked on the CPU
    between photos like it. Measured against MoGe in docs/depth-model-alternatives-2026-12-11.md."""

    name = "da3"

    def __init__(self):
        import torch

        cls = _da3_api()
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.park = self.device == "cuda" and os.environ.get("MARBLE_MOGE_PARK", "on").lower() not in (
            "off", "0", "false", "no")
        self.metric = cls.from_pretrained(DA3_METRIC_ID).eval()
        self.base = cls.from_pretrained(DA3_FOCAL_ID).eval()
        if not self.park:
            self.metric.to(self.device)
            self.base.to(self.device)
        self.res = int(os.environ.get("MARBLE_DA3_RES", "504"))
        self._lock = threading.Lock()
        log.info("Depth Anything 3 loaded (%s, focal from %s) on %s", DA3_METRIC_ID, DA3_FOCAL_ID, self.device)

    def _run(self, model, rgb):
        if self.park:
            model.to(self.device)
        try:
            return model.inference([rgb], process_res=self.res)
        finally:
            if self.park:
                model.to("cpu")

    def estimate(self, image_bgr: np.ndarray, focal_px: float | None = None) -> RoomGeometry:
        h, w = image_bgr.shape[:2]
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        with self._lock, self.torch.inference_mode():
            out = self._run(self.metric, rgb).depth[0]
            if not focal_px:
                p = self._run(self.base, rgb)
                k = p.intrinsics[0]
                focal_px = float((k[0, 0] + k[1, 1]) / 2) * w / p.depth.shape[-1]
        if self.park:
            self.torch.cuda.empty_cache()
        stride = max(1, math.ceil(max(h, w) / STORE_SIDE))
        points, valid = da3_points(np.asarray(out), focal_px, w, h, stride)
        return RoomGeometry(points, valid, stride, float(focal_px))


_estimator = None
_failed = False
_est_lock = threading.Lock()


def get_estimator() -> MogeEstimator | Da3Estimator | None:
    """MoGe-2 if installed (`MARBLE_GEOMETRY=da3`: Depth Anything 3; `classic`: none), else None."""
    global _estimator, _failed
    with _est_lock:
        if _estimator is None and not _failed:
            choice = os.environ.get("MARBLE_GEOMETRY", "auto")
            if choice == "classic":
                _failed = True
            else:
                cls, label = (Da3Estimator, "Depth Anything 3") if choice == "da3" else (MogeEstimator, "MoGe-2")
                try:
                    _estimator = cls()
                except Exception as e:  # missing package, no network for weights, ...
                    log.warning("%s unavailable (%s); using vanishing-point geometry", label, e)
                    _failed = True
        return _estimator
