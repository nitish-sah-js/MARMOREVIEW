"""Click-to-segment a surface. Uses SAM 2 when installed, otherwise a classical
flood-fill/GrabCut fallback so the app still works without the AI packages."""
from __future__ import annotations

import contextlib
import logging
import os
import threading

import cv2
import numpy as np

log = logging.getLogger(__name__)

SAM_MODEL_ID = os.environ.get("MARBLE_SAM_MODEL", "facebook/sam2.1-hiera-small")
MIN_SURFACE_SCORE = 0.04
MAX_SURFACE_FRACTION = 0.8


def clean_mask(mask: np.ndarray, min_frac: float = 0.002) -> np.ndarray:
    """Close small holes and drop tiny islands."""
    mask = mask.astype(np.uint8)
    k = max(3, int(0.006 * max(mask.shape)) | 1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    min_area = min_frac * mask.size
    keep = np.zeros(n, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= min_area
    return keep[labels]


class ClassicSegmenter:
    name = "classic"

    def segment(self, room_id: str, image_bgr: np.ndarray, points, labels) -> np.ndarray:
        h, w = image_bgr.shape[:2]
        smooth = cv2.bilateralFilter(image_bgr, 9, 40, 9)
        lab = cv2.cvtColor(smooth, cv2.COLOR_BGR2LAB)
        seed = np.zeros((h, w), bool)
        for (x, y), lbl in zip(points, labels):
            if lbl != 1:
                continue
            ff = np.zeros((h + 2, w + 2), np.uint8)
            flags = 4 | cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE | (255 << 8)
            cv2.floodFill(lab.copy(), ff, (int(x), int(y)), 0, (14, 7, 7), (14, 7, 7), flags)
            seed |= ff[1:-1, 1:-1] > 0
        if not seed.any():
            return seed

        # GrabCut grows the flood-fill seed into a whole-surface estimate.
        gc = np.full((h, w), cv2.GC_PR_BGD, np.uint8)
        gc[seed] = cv2.GC_PR_FGD
        gc[cv2.erode(seed.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0] = cv2.GC_FGD
        for (x, y), lbl in zip(points, labels):
            cv2.circle(gc, (int(x), int(y)), 6, cv2.GC_FGD if lbl == 1 else cv2.GC_BGD, -1)
        try:
            bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
            cv2.grabCut(image_bgr, gc, None, bgd, fgd, 3, cv2.GC_INIT_WITH_MASK)
            mask = (gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD)
        except cv2.error:
            mask = seed
        # Keep only the components touching a positive click.
        n, lab_ids = cv2.connectedComponents(mask.astype(np.uint8))
        ids = {lab_ids[int(y), int(x)] for (x, y), l in zip(points, labels) if l == 1}
        ids.discard(0)
        return clean_mask(np.isin(lab_ids, list(ids)))


class SamSegmenter:
    name = "sam2"

    def __init__(self):
        import torch
        from sam2.sam2_image_predictor import SAM2ImagePredictor

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.torch = torch
        self.predictor = SAM2ImagePredictor.from_pretrained(SAM_MODEL_ID, device=self.device)
        self._room_id: str | None = None
        self._lock = threading.Lock()
        log.info("SAM 2 loaded (%s) on %s", SAM_MODEL_ID, self.device)

    def segment(self, room_id: str, image_bgr: np.ndarray, points, labels) -> np.ndarray:
        with self._lock, self.torch.inference_mode():
            ctx = (
                self.torch.autocast("cuda", dtype=self.torch.bfloat16)
                if self.device == "cuda"
                else contextlib.nullcontext()
            )
            with ctx:
                # The image embedding is the expensive part; reuse it across clicks.
                if self._room_id != room_id:
                    self.predictor.set_image(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB))
                    self._room_id = room_id
                masks, scores, _ = self.predictor.predict(
                    point_coords=np.asarray(points, np.float32),
                    point_labels=np.asarray(labels, np.int32),
                    multimask_output=True,
                )
        return clean_mask(pick_surface_mask(np.asarray(masks) > 0.5, np.asarray(scores)))

    def predict_boxes(self, room_id: str, image_bgr: np.ndarray, boxes: np.ndarray,
                      points: np.ndarray, point_labels: np.ndarray | None = None) -> list[np.ndarray] | None:
        """Candidate masks (bool, (3, h, w) each) for N box prompts (xyxy) with one
        positive point each (`points` (N, 2)), or with K points each (`points` (N, K, 2),
        `point_labels` (N, K): 1 object, 0 not), sharing the click path's image
        embedding. None if SAM fails (e.g. out of GPU memory); the caller then refines
        another way."""
        coords = np.asarray(points, np.float32)
        if coords.ndim == 2:
            coords = coords[:, None, :]
        if point_labels is None:
            point_labels = np.ones(coords.shape[:2], np.int32)
        try:
            with self._lock, self.torch.inference_mode():
                ctx = (
                    self.torch.autocast("cuda", dtype=self.torch.bfloat16)
                    if self.device == "cuda"
                    else contextlib.nullcontext()
                )
                with ctx:
                    if self._room_id != room_id:
                        self.predictor.set_image(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB))
                        self._room_id = room_id
                    masks, _, _ = self.predictor.predict(
                        point_coords=coords,
                        point_labels=np.asarray(point_labels, np.int32),
                        box=np.asarray(boxes, np.float32),
                        multimask_output=True,
                    )
        except Exception as e:  # incl. torch.cuda.OutOfMemoryError
            log.warning("SAM 2 box prompts failed (%s)", e)
            if self.device == "cuda":
                self.torch.cuda.empty_cache()
            return None
        masks = np.asarray(masks) > 0.0
        return list(masks.reshape((len(boxes),) + masks.shape[-3:]))

    def predict_points(self, room_id: str, image_bgr: np.ndarray,
                       points: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]] | None:
        """For each of N points (x, y), SAM's candidate masks (bool (3, h, w)) and their
        scores (3,), with no box: the whole thing under the point, wherever it reaches.
        None if SAM fails."""
        coords = np.asarray(points, np.float32).reshape(-1, 1, 2)
        try:
            with self._lock, self.torch.inference_mode():
                ctx = (
                    self.torch.autocast("cuda", dtype=self.torch.bfloat16)
                    if self.device == "cuda"
                    else contextlib.nullcontext()
                )
                with ctx:
                    if self._room_id != room_id:
                        self.predictor.set_image(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB))
                        self._room_id = room_id
                    masks, scores, _ = self.predictor.predict(
                        point_coords=coords,
                        point_labels=np.ones(coords.shape[:2], np.int32),
                        multimask_output=True,
                    )
        except Exception as e:  # incl. torch.cuda.OutOfMemoryError
            log.warning("SAM 2 point prompts failed (%s)", e)
            if self.device == "cuda":
                self.torch.cuda.empty_cache()
            return None
        masks = np.asarray(masks).reshape((len(coords), -1) + np.asarray(masks).shape[-2:]) > 0.0
        scores = np.asarray(scores, np.float32).reshape(len(coords), -1)
        return list(zip(masks, scores))


def pick_surface_mask(masks: np.ndarray, scores: np.ndarray) -> np.ndarray:
    """Choose among SAM's candidate masks (tile / part / whole surface).

    Users click a floor to mean the whole floor, not one tile of it. On tiled
    or patterned floors SAM is most confident about the single tile and gives
    the whole floor a low score, so prefer the largest candidate unless it is
    near-certainly wrong (tiny score, or it swallowed most of the photo).
    """
    if masks.ndim == 2:
        return masks
    areas = masks.reshape(len(masks), -1).sum(1)
    ok = (scores >= MIN_SURFACE_SCORE) & (areas <= MAX_SURFACE_FRACTION * masks[0].size)
    if not ok.any():
        return masks[int(np.argmax(scores))]
    return masks[int(np.argmax(np.where(ok, areas, -1)))]


_segmenter = None
_seg_lock = threading.Lock()


def get_segmenter():
    """SAM 2 if available (and not disabled via MARBLE_SEGMENTER=classic)."""
    global _segmenter
    with _seg_lock:
        if _segmenter is None:
            if os.environ.get("MARBLE_SEGMENTER", "auto") != "classic":
                try:
                    _segmenter = SamSegmenter()
                except Exception as e:  # missing package, no network for weights, ...
                    log.warning("SAM 2 unavailable (%s); using classic segmentation", e)
            if _segmenter is None:
                _segmenter = ClassicSegmenter()
        return _segmenter
