"""Semantic labelling of a room photo (floor / wall / ceiling / countertop / object).

An ADE20K semantic model gives class probabilities per pixel; the 150 classes are
folded into the few codes the room scan needs (probabilities summed per code, then the
argmax over codes). Three models are supported (`MARBLE_LABEL_MODEL`,
by checkpoint id): OneFormer Swin-L (default), Mask2Former Swin-L and SegFormer-B5.
Optional: without a model the caller falls back to the classical path (`get_labeler()`
returns None); if the chosen model fails to load or run, SegFormer is tried instead -
unless the licence lock `MARBLE_LABEL_FALLBACK=off` is set (SegFormer is non-commercial):
then SegFormer is never loaded and a failed model means no labeller.
"""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass

import cv2
import numpy as np

from . import config

log = logging.getLogger(__name__)

OTHER, FLOOR, WALL, CEILING, COUNTERTOP, OBJECT = 0, 1, 2, 3, 4, 5

SEGFORMER_ID = "nvidia/segformer-b5-finetuned-ade-640-640"
MASK2FORMER_ID = "facebook/mask2former-swin-large-ade-semantic"
ONEFORMER_ID = "shi-labs/oneformer_ade20k_swin_large"
LABEL_MODEL_ID = os.environ.get("MARBLE_LABEL_MODEL", ONEFORMER_ID)
INPUT_SHORT_SIDE = 640
ROWS_PER_BAND = 64  # class scores are upsampled this many output rows at a time

_NAME_TO_CODE = {
    "floor": FLOOR,
    "wall": WALL,
    "ceiling": CEILING,
    "countertop": COUNTERTOP,
    "counter": COUNTERTOP,
    "kitchen island": COUNTERTOP,
    "sky": OTHER,
    "building": OTHER,
}
# What the model's classes say beyond the six codes (`class_hints`). The class
# identity is what tells a worktop the labeller called "shelf" or "cabinet" from
# a toilet's lid or a basin's rim at the same height: both are just "object" in
# the codes. Names match any of a class's synonyms (the ADE20K trash can is
# "ashcan, trash can, ...", its basin is "sink").
WORKTOP_LIKE_NAMES = frozenset({
    "counter", "countertop", "kitchen island", "shelf", "cabinet", "buffet", "sideboard",
    "chest of drawers", "chest", "bureau", "dresser",
})
FIXTURE_NAMES = frozenset({
    "sink", "basin", "washbasin", "toilet", "can", "commode", "bathtub", "tub", "bathing tub",
    "shower", "stove", "kitchen stove", "range", "cooking stove", "oven", "microwave",
    "microwave oven", "dishwasher", "dish washer", "washer", "washing machine", "automatic washer",
    "refrigerator", "icebox", "trash can", "ashcan", "garbage can", "wastebin", "dustbin",
    "bucket", "pail", "hood", "exhaust hood", "person", "individual", "plant", "flora",
    "flowerpot", "vase", "bottle", "towel", "television receiver", "television", "screen",
    "monitor", "computer", "lamp", "fan", "radiator", "bidet", "urinal",
})
_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
_STD = np.array([0.229, 0.224, 0.225], np.float32)


def class_lut(id2label: dict[int, str]) -> np.ndarray:
    """uint8 lookup table: model class id -> label code."""
    lut = np.full(max(id2label) + 1, OBJECT, np.uint8)
    for i, name in id2label.items():
        first = name.replace(",", ";").split(";")[0].strip().lower()
        lut[int(i)] = _NAME_TO_CODE.get(first, OBJECT)
    return lut


def class_synonyms(name: str) -> list[str]:
    """All the names of a model class ("ashcan, trash can, garbage can": three)."""
    return [n.strip().lower() for n in name.replace(";", ",").split(",") if n.strip()]


def class_ids(id2label: dict[int, str], names: frozenset) -> np.ndarray:
    """The model class ids any of whose synonyms is in `names`."""
    return np.array(sorted(int(i) for i, n in id2label.items()
                           if any(s in names for s in class_synonyms(n))), np.int64)


@dataclass
class ClassHints:
    """What the label model said about the objects, per pixel (`class_hints`):
    `classes` the model's class id, `worktop_like` the classes a worktop the
    labeller did not name is called (shelf, cabinet...), `fixtures` the ones that
    are never a worktop (sink, toilet, stove...)."""

    classes: np.ndarray  # uint8 (h, w): the model's class id per pixel
    worktop_like: np.ndarray  # bool (h, w)
    fixtures: np.ndarray  # bool (h, w)


def class_hints(classes: np.ndarray, id2label: dict[int, str]) -> ClassHints:
    """The worktop-like and fixture pixels of a class map."""
    lut_w = np.zeros(256, bool)
    lut_f = np.zeros(256, bool)
    lut_w[class_ids(id2label, WORKTOP_LIKE_NAMES)] = True
    lut_f[class_ids(id2label, FIXTURE_NAMES)] = True
    return ClassHints(classes, lut_w[classes], lut_f[classes])


def semantic_scores(class_logits, mask_logits):
    """Per-class scores (B, C, h, w) of a mask-classification model (Mask2Former,
    OneFormer): the sum over queries of P(class | query) x P(pixel in the query's mask),
    without the "no object" class, in float32 (the sum over queries loses precision in
    half). `class_logits` (B, Q, C + 1), `mask_logits` (B, Q, h, w)."""
    import torch

    p_cls = class_logits.float().softmax(-1)[..., :-1]
    return torch.einsum("bqc,bqhw->bchw", p_cls, mask_logits.float().sigmoid())


def folding_rule() -> str:
    """How the model's classes become the app's six codes ("sum" or "top1").

    "sum"  - every class votes for its code and the classes of a code are added up.
    "top1" - every query votes for the code of its best class, with that class's
              probability; the classes the query hedges with are dropped. This is
              the default: with "sum" the object bucket (a hundred class
              probabilities added up) always wins, and a kitchen counter - which
              the model calls "cabinet" and "counter" at the same time - is never
              recognised as one. Set MARBLE_LABEL_FOLDING=sum to go back.
    """
    return "top1" if os.environ.get("MARBLE_LABEL_FOLDING", "top1").strip().lower() in ("top1", "best", "one") else "sum"


def query_code_scores(class_logits, mask_logits, lut, rule: str = "sum"):
    """The six code scores of a mask-classification model (Mask2Former, OneFormer).

    "sum"  - every class votes for its code (the classes of a code are added up:
              an object split between "box" and "cabinet" still beats a slightly
              stronger "wall").
    "top1" - every QUERY votes for the code of its best class, with that class's
              probability; the classes the query hedges with are dropped. Without
              this a kitchen counter is never recognised as one: the model calls
              the unit "cabinet" (0.88) and "counter" (0.85) at the same time, and
              the object bucket - which sums a hundred class probabilities - always
              wins. A query whose best class is an object class still votes with
              its whole object mass, so "box + cabinet" keeps beating a wall.
    """
    import torch

    p_cls = class_logits.float().softmax(-1)[..., :-1]  # (B, Q, C)
    p_mask = mask_logits.float().sigmoid()                # (B, Q, h, w)
    if rule != "top1":
        return code_scores(semantic_scores(class_logits, mask_logits), lut)

    b, q, _ = p_cls.shape
    lut_t = torch.as_tensor(np.asarray(lut), device=p_cls.device)
    best = p_cls.argmax(-1)                                        # (B, Q)
    weight = p_cls.gather(-1, best[..., None])[..., 0]              # (B, Q)
    codes = lut_t[best].long()                                     # (B, Q)
    is_obj = codes == OBJECT
    if bool(is_obj.any()):
        # a query whose best class is an object class votes with its whole object mass
        obj_mass = (p_cls * (lut_t == OBJECT)).sum(-1)
        weight = torch.where(is_obj, obj_mass, weight)
    contrib = (weight[:, :, None, None] * p_mask).reshape(b, q, -1)  # (B, Q, h*w)
    idx = codes[:, :, None].expand(b, q, contrib.shape[-1])
    out = torch.zeros((b, OBJECT + 1, contrib.shape[-1]), device=p_mask.device, dtype=torch.float32)
    out.scatter_add_(1, idx, contrib)
    return out.view(b, OBJECT + 1, *p_mask.shape[-2:])


def code_scores(probs, lut: np.ndarray, rule: str = "sum"):
    """(B, 6, h, w) score per label code: the class probabilities `probs` (B, C, h, w)
    summed over the classes `lut` folds into each code. An object split between
    "box" and "cabinet" thus still beats a slightly stronger single "wall".

    With "top1" (a per-pixel model like SegFormer) the best class decides instead:
    the code it maps to gets its probability, the others get nothing.
    """
    import torch

    if rule == "top1":
        best = probs.argmax(1)                                             # (B, h, w)
        val = probs.gather(1, best.unsqueeze(1)).squeeze(1)                # (B, h, w)
        code = torch.as_tensor(np.asarray(lut), device=probs.device).long()[best]  # (B, h, w)
        out = torch.zeros((probs.shape[0], OBJECT + 1) + tuple(probs.shape[-2:]),
                          device=probs.device, dtype=torch.float32)
        return out.scatter_(1, code.unsqueeze(1), val.unsqueeze(1))

    idx = torch.from_numpy(lut[: probs.shape[1]].astype(np.int64)).to(probs.device)
    out = torch.zeros((probs.shape[0], OBJECT + 1, *probs.shape[2:]), dtype=probs.dtype, device=probs.device)
    return out.index_add_(1, idx, probs)


def upsampled_argmax(logits, h: int, w: int, rows: int = ROWS_PER_BAND) -> np.ndarray:
    """Class per pixel of `logits` (1, C, hi, wi) bilinearly upsampled to (h, w) (as
    `interpolate(..., align_corners=False)`; upsampling scores, not the argmax, gives
    smooth boundaries). Done `rows` output rows at a time in float32, so at most
    C x rows x w values exist at full width; int64 numpy array (h, w)."""
    import torch

    _, _, hi, wi = logits.shape
    dev = logits.device
    out = torch.empty((h, w), dtype=torch.long, device=dev)
    scale = hi / h
    for y0 in range(0, h, rows):
        y1 = min(y0 + rows, h)
        sy = ((torch.arange(y0, y1, device=dev, dtype=torch.float32) + 0.5) * scale - 0.5).clamp(min=0)
        lo = sy.floor().long().clamp(max=hi - 1)
        up = (lo + 1).clamp(max=hi - 1)
        wy = (sy - lo).view(1, 1, -1, 1)
        band = logits[:, :, lo].float() * (1 - wy) + logits[:, :, up].float() * wy  # rows at input width
        band = torch.nn.functional.interpolate(band, size=(y1 - y0, w), mode="bilinear", align_corners=False)
        out[y0:y1] = band.argmax(1)[0]
    return out.cpu().numpy()


class _Labeler:
    """Loading, CUDA OOM fallback and pre/post-processing shared by the models;
    subclasses load the model (`_load`) and turn the input into class scores (`_scores`)."""

    name = "?"
    rule = "top1"  # how the classes become the six codes (the class default; the
    # instance sets it from MARBLE_LABEL_FOLDING)

    def __init__(self, model_id: str):
        import torch

        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.dtype = torch.float16 if self.device == "cuda" else torch.float32
        model = self._load(model_id, self.dtype).eval()
        try:
            self.model = model.to(self.device)
        except torch.cuda.OutOfMemoryError:
            log.warning("CUDA out of memory loading the label model; using CPU")
            torch.cuda.empty_cache()
            self.device, self.dtype, self.model = "cpu", torch.float32, model.float()
        self._on = self.device  # where the model is now (the CPU during a fallback)
        self.lut = class_lut({int(k): v for k, v in model.config.id2label.items()})
        self.rule = folding_rule()
        self._lock = threading.Lock()
        log.info("Label model loaded (%s) on %s, folding: %s", model_id, self.device, self.rule)

    def _load(self, model_id: str, dtype):
        raise NotImplementedError

    def _scores(self, x):
        """(1, C, hi, wi) class probabilities of the normalised image `x` (1, 3, H, W)."""
        raise NotImplementedError

    def _code_scores(self, x):
        """(1, 6, hi, wi) score per label code. The default folds the class scores."""
        return code_scores(self._scores(x), self.lut, self.rule)

    def _class_and_code_scores(self, x):
        """The class scores and the code scores of one forward pass."""
        probs = self._scores(x)
        return probs, code_scores(probs, self.lut, self.rule)

    @property
    def id2label(self) -> dict[int, str]:
        """The model's class names (read when asked: test stubs have no model config)."""
        cfg = getattr(getattr(self, "model", None), "config", None)
        names = getattr(cfg, "id2label", None) or {}
        return {int(k): v for k, v in names.items()}

    def _move(self, device, dtype) -> None:
        if self._on != device:
            self.model.to(device, dtype)
            self._on = device

    def _classes(self, x, h: int, w: int, device, dtype, with_classes: bool = False):
        self._move(device, dtype)
        with self.torch.inference_mode():
            if not with_classes:
                codes = self._code_scores(x.to(device, dtype)).float()
                return upsampled_argmax(codes, h, w)
            probs, codes = self._class_and_code_scores(x.to(device, dtype))
            codes, probs = codes.float(), probs.float()
            code_map = upsampled_argmax(codes, h, w)
            # The class of each pixel: the best class among those of its code (so a
            # pixel's class agrees with its code), at the model's resolution.
            low = codes.argmax(1)  # (1, hi, wi)
            lut = self.torch.as_tensor(np.asarray(self.lut[: probs.shape[1]]).astype(np.int64),
                                       device=probs.device)
            allowed = lut[None, :, None, None] == low[:, None]
            best = self.torch.where(allowed, probs, self.torch.full_like(probs, -1.0)).argmax(1)[0]
            cls = cv2.resize(best.cpu().numpy().astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
            return code_map, cls

    def _classes_with_fallback(self, x, h: int, w: int, with_classes: bool = False):
        """On the GPU, retried once after a CUDA OOM; after a second one this photo is
        labelled on the CPU and the model goes back to the GPU for the next."""
        torch = self.torch
        if self.device == "cpu":
            return self._classes(x, h, w, "cpu", torch.float32, with_classes)
        for attempt in (1, 2):
            try:
                return self._classes(x, h, w, self.device, self.dtype, with_classes)
            except torch.cuda.OutOfMemoryError:
                log.warning("CUDA out of memory while labelling (attempt %d)", attempt)
                torch.cuda.empty_cache()
        log.warning("labelling this photo on the CPU")
        try:
            return self._classes(x, h, w, "cpu", torch.float32, with_classes)
        finally:
            try:
                self._move(self.device, self.dtype)
            except torch.cuda.OutOfMemoryError:  # still full: the next photo tries again
                log.warning("CUDA out of memory moving the label model back; it stays on the CPU for now")
                torch.cuda.empty_cache()

    def _input(self, image_bgr: np.ndarray):
        h, w = image_bgr.shape[:2]
        s = INPUT_SHORT_SIDE / min(h, w)
        nh, nw = max(32, round(h * s / 32) * 32), max(32, round(w * s / 32) * 32)
        rgb = cv2.cvtColor(cv2.resize(image_bgr, (nw, nh), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
        arr = (rgb.astype(np.float32) / 255 - _MEAN) / _STD
        return self.torch.from_numpy(arr).permute(2, 0, 1)[None]

    def label(self, image_bgr: np.ndarray) -> np.ndarray:
        """uint8 label map (OTHER..OBJECT) at the image's size."""
        h, w = image_bgr.shape[:2]
        x = self._input(image_bgr)
        with self._lock:
            return self._classes_with_fallback(x, h, w).astype(np.uint8)

    def label_full(self, image_bgr: np.ndarray):
        """The label map (as `label`) and what the model said about each pixel's
        class (`ClassHints`), from one forward pass."""
        h, w = image_bgr.shape[:2]
        x = self._input(image_bgr)
        with self._lock:
            codes, classes = self._classes_with_fallback(x, h, w, with_classes=True)
        return codes.astype(np.uint8), class_hints(classes, self.id2label)


class SegformerLabeler(_Labeler):
    """SegFormer-B5: per-pixel class logits at 1/4 of the input size."""

    name = "segformer"

    def _load(self, model_id: str, dtype):
        from transformers import SegformerForSemanticSegmentation

        return SegformerForSemanticSegmentation.from_pretrained(model_id, dtype=dtype)

    def _scores(self, x):
        return self.model(pixel_values=x).logits.float().softmax(1)


class Mask2FormerLabeler(_Labeler):
    """Mask2Former: class x mask probabilities of its queries, at 1/4 of the input size."""

    name = "mask2former"

    def _load(self, model_id: str, dtype):
        from transformers import Mask2FormerForUniversalSegmentation

        return Mask2FormerForUniversalSegmentation.from_pretrained(model_id, dtype=dtype)

    def _scores(self, x):
        out = self.model(pixel_values=x)
        return semantic_scores(out.class_queries_logits, out.masks_queries_logits)

    def _code_scores(self, x):
        out = self.model(pixel_values=x)
        return query_code_scores(out.class_queries_logits, out.masks_queries_logits, self.lut, self.rule)

    def _class_and_code_scores(self, x):
        out = self.model(pixel_values=x)
        return (semantic_scores(out.class_queries_logits, out.masks_queries_logits),
                query_code_scores(out.class_queries_logits, out.masks_queries_logits, self.lut, self.rule))


class OneFormerLabeler(_Labeler):
    """OneFormer, run with the "semantic" task token; scores as Mask2Former's."""

    name = "oneformer"

    def _load(self, model_id: str, dtype):
        from transformers import AutoTokenizer, OneFormerForUniversalSegmentation

        model = OneFormerForUniversalSegmentation.from_pretrained(model_id, dtype=dtype)
        # As OneFormerProcessor does: the task text tokenised, padding zeroed by the mask.
        tok = AutoTokenizer.from_pretrained(model_id)(
            ["the task is semantic"], padding="max_length", max_length=model.config.task_seq_len, truncation=True)
        self.task_inputs = self.torch.tensor(tok["input_ids"]) * self.torch.tensor(tok["attention_mask"])
        return model

    def _scores(self, x):
        out = self.model(pixel_values=x, task_inputs=self.task_inputs.to(x.device))
        return semantic_scores(out.class_queries_logits, out.masks_queries_logits)

    def _code_scores(self, x):
        out = self.model(pixel_values=x, task_inputs=self.task_inputs.to(x.device))
        return query_code_scores(out.class_queries_logits, out.masks_queries_logits, self.lut, self.rule)

    def _class_and_code_scores(self, x):
        out = self.model(pixel_values=x, task_inputs=self.task_inputs.to(x.device))
        return (semantic_scores(out.class_queries_logits, out.masks_queries_logits),
                query_code_scores(out.class_queries_logits, out.masks_queries_logits, self.lut, self.rule))


def labeler_class(model_id: str) -> type[_Labeler]:
    """Labeller class for a checkpoint id (anything not Mask2Former or OneFormer is
    taken as a SegFormer ADE20K checkpoint)."""
    key = model_id.lower()
    if "mask2former" in key:
        return Mask2FormerLabeler
    if "oneformer" in key:
        return OneFormerLabeler
    return SegformerLabeler


_labeler = None
_failed = False
_lock = threading.Lock()


def _working(lab: _Labeler) -> _Labeler:
    """`lab` after labelling a small blank photo, so a model that loads but cannot run
    (e.g. a transformers version it does not fit) fails here, not on the first room."""
    lab.label(np.zeros((64, 64, 3), np.uint8))
    return lab


def _load_labeler(model_id: str) -> _Labeler | None:
    """The model of `model_id`; if it fails to load or run, SegFormer-B5; None if
    neither works. With the licence lock (`MARBLE_LABEL_FALLBACK=off`) SegFormer, the
    non-commercial model, is never loaded: not as the fallback, and not when the chosen
    id is one (any id that is not Mask2Former or OneFormer is taken as SegFormer)."""
    cls = labeler_class(model_id)
    locked = not config.label_fallback_enabled()
    if locked and cls is SegformerLabeler:
        log.warning("Label model %s is SegFormer (non-commercial) and MARBLE_LABEL_FALLBACK=off; "
                    "no labeller", model_id)
        return None
    try:
        return _working(cls(model_id))
    except Exception as e:  # missing package, no network for weights, ...
        if cls is SegformerLabeler:
            log.warning("Semantic labeller unavailable (%s)", e)
            return None
        if locked:
            log.warning("Label model %s unavailable (%s); MARBLE_LABEL_FALLBACK=off, so no "
                        "SegFormer fallback and no labeller", model_id, e)
            return None
        log.warning("Label model %s unavailable (%s); falling back to SegFormer", model_id, e)
    try:
        return _working(SegformerLabeler(SEGFORMER_ID))
    except Exception as e:
        log.warning("Semantic labeller unavailable (%s)", e)
        return None


def get_labeler() -> _Labeler | None:
    """The label model if available (MARBLE_LABELER=off disables it), else None."""
    global _labeler, _failed
    with _lock:
        if _labeler is None and not _failed:
            if os.environ.get("MARBLE_LABELER", "auto") == "off":
                _failed = True
            else:
                _labeler = _load_labeler(LABEL_MODEL_ID)
                _failed = _labeler is None
        return _labeler
