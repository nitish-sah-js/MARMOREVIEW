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

MOGE_MODEL_ID = os.environ.get("MARBLE_MOGE_MODEL", "Ruicheng/moge-2-vitl-normal")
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
        model = MoGeModel.from_pretrained(MOGE_MODEL_ID).eval()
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


_estimator = None
_failed = False
_est_lock = threading.Lock()


def get_estimator() -> MogeEstimator | None:
    """MoGe-2 if installed (and not disabled via MARBLE_GEOMETRY=classic), else None."""
    global _estimator, _failed
    with _est_lock:
        if _estimator is None and not _failed:
            if os.environ.get("MARBLE_GEOMETRY", "auto") == "classic":
                _failed = True
            else:
                try:
                    _estimator = MogeEstimator()
                except Exception as e:  # missing package, no network for weights, ...
                    log.warning("MoGe-2 unavailable (%s); using vanishing-point geometry", e)
                    _failed = True
        return _estimator
