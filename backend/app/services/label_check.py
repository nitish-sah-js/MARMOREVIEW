"""The model check (the admin's): what the label model called floor, wall and countertop, against
what the scan finally tiles as each, as the room view draws it.

The model's side is its own output, before the scan relabels anything: `classes.png` (its class
per pixel, kept since scan version 3) folded to the six codes with `labels.class_lut`. A scan
without it falls back to `labels.png`, the scan's labels after its own relabelling, and says so.
Our side is every surface laid (`drawing.seen_places`, the hover's map at full size); a
countertop's front face is countertop, a clad box's faces are wall.
"""
from __future__ import annotations

import base64
import logging
from functools import lru_cache

import cv2
import numpy as np

from ..pipeline import labels
from . import drawing

log = logging.getLogger("marble")

KINDS = {"floor": labels.FLOOR, "wall": labels.WALL, "countertop": labels.COUNTERTOP}
# a surface's kind -> the kind it is counted as
SURFACE_KIND = {"floor": "floor", "wall": "wall", "countertop": "countertop", "counter_edge": "countertop"}
CODE_NAMES = {labels.OTHER: "other", labels.FLOOR: "floor", labels.WALL: "wall", labels.CEILING: "ceiling",
              labels.COUNTERTOP: "countertop", labels.OBJECT: "object"}
# the browser's picture of the classes: the hover's size
MAP_LONG_SIDE = drawing.MAP_LONG_SIDE


@lru_cache(maxsize=4)
def _names(model_id: str) -> tuple[str, ...]:
    from transformers import AutoConfig

    cfg = AutoConfig.from_pretrained(model_id, local_files_only=True)
    id2label = {int(k): v for k, v in cfg.id2label.items()}
    return tuple(id2label.get(i, f"class {i}") for i in range(max(id2label) + 1))


def class_names() -> list[str] | None:
    """The label model's class names, by id (its `config.json` in the local cache: no weights
    are loaded); None when they cannot be read."""
    try:
        return list(_names(labels.LABEL_MODEL_ID))
    except Exception as e:  # no transformers, the model not on this disk
        log.warning("model check: the label model's class names cannot be read (%s)", e)
        return None


def model_codes(room_scan, names: list[str] | None) -> tuple[np.ndarray, np.ndarray | None, str]:
    """(the model's code per pixel, its class per pixel or None, where they came from:
    "model" or "scan-labels")."""
    if room_scan.classes is not None and names:
        lut = labels.class_lut(dict(enumerate(names)))
        full = np.full(256, labels.OBJECT, np.uint8)
        full[: len(lut)] = lut
        return full[room_scan.classes], room_scan.classes, "model"
    if room_scan.labels is None:
        raise ValueError("the scan kept neither the model's classes nor its labels")
    return room_scan.labels, None, "scan-labels"


def our_kinds(room_scan, places: np.ndarray) -> dict[str, np.ndarray]:
    """Per kind the pixels our surfaces tile (`places`: `drawing.seen_places` at full size)."""
    kind_of = np.zeros(256, np.uint8)  # place -> 0 none, 1 floor, 2 wall, 3 countertop
    order = list(KINDS)
    for i, s in enumerate(room_scan.surfaces):
        kind = SURFACE_KIND.get(s.kind)
        if kind and i + 1 < 256:
            kind_of[i + 1] = order.index(kind) + 1
    seen = kind_of[places]
    return {k: seen == j + 1 for j, k in enumerate(order)}


def stats(codes: np.ndarray, ours: dict[str, np.ndarray]) -> dict[str, dict]:
    """Per kind: pixel counts and shares of the photo (model, ours, both, model only, ours
    only), how much of the model's area we tile (`kept`), how much of ours the model called
    that kind (`agreed`) and the IoU. None where it divides by nothing."""
    n = codes.size
    out = {}
    for kind, code in KINDS.items():
        model, mine = codes == code, ours[kind]
        both = int(np.count_nonzero(model & mine))
        m, o = int(np.count_nonzero(model)), int(np.count_nonzero(mine))
        union = m + o - both
        out[kind] = {
            "model_px": m, "ours_px": o, "both_px": both, "model_only_px": m - both, "ours_only_px": o - both,
            "model_pct": 100 * m / n, "ours_pct": 100 * o / n, "both_pct": 100 * both / n,
            "model_only_pct": 100 * (m - both) / n, "ours_only_pct": 100 * (o - both) / n,
            "kept": both / m if m else None, "agreed": both / o if o else None,
            "iou": both / union if union else None,
        }
    return out


def _png(a: np.ndarray) -> str:
    return "data:image/png;base64," + base64.b64encode(cv2.imencode(".png", a)[1].tobytes()).decode()


def check(room_scan, photo: np.ndarray, lines: np.ndarray | None, wall_planes: dict, geo) -> dict:
    """The model check of one room: the numbers at the photo's full size, and for the browser
    the model's codes and ours as small grey PNGs (`codes_png`: the code per pixel;
    `ours_png`: 0 none, 1 floor, 2 wall, 3 countertop; `classes_png`: the model's class id,
    when kept) at `MAP_LONG_SIDE`."""
    names = class_names()
    codes, classes, source = model_codes(room_scan, names)
    places = drawing.seen_places(room_scan, photo, lines, wall_planes, geo)
    if codes.shape != places.shape:  # a scan of another size than the photo: compare at the photo's
        codes = cv2.resize(codes, places.shape[::-1], interpolation=cv2.INTER_NEAREST)
        classes = None if classes is None else cv2.resize(classes, places.shape[::-1],
                                                          interpolation=cv2.INTER_NEAREST)
    ours = our_kinds(room_scan, places)
    h, w = codes.shape
    k = min(1.0, MAP_LONG_SIDE / max(h, w))
    size = (max(1, round(w * k)), max(1, round(h * k)))

    def small(a):
        return cv2.resize(a, size, interpolation=cv2.INTER_NEAREST) if k < 1 else a

    ours_map = np.zeros(codes.shape, np.uint8)
    for j, kind in enumerate(KINDS):
        ours_map[ours[kind]] = j + 1
    return {
        "source": source,
        "scan_version": room_scan.version,
        "width": size[0], "height": size[1],
        "photo_px": int(codes.size),
        "kinds": stats(codes, ours),
        "codes_png": _png(small(codes)),
        "ours_png": _png(small(ours_map)),
        "classes_png": _png(small(classes)) if classes is not None else None,
        "class_names": names if classes is not None else None,
        "code_names": {str(c): name for c, name in CODE_NAMES.items()},
    }
