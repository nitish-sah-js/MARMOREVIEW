"""Local file storage (swap for S3 later). Files are served under /files."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(os.environ.get("MARBLE_STORAGE", Path(__file__).resolve().parent.parent / "storage"))
MAX_ROOM_SIDE = 1600
MAX_MARBLE_SIDE = 2048


def root() -> Path:
    ROOT.mkdir(parents=True, exist_ok=True)
    return ROOT


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def path(kind: str, name: str) -> Path:
    d = root() / kind
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def url(kind: str, name: str) -> str:
    return f"/files/{kind}/{name}"


def decode_image(data: bytes, max_side: int) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not a supported image")
    h, w = img.shape[:2]
    scale = max_side / max(h, w)
    if scale < 1:
        img = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    return img


def save_image(kind: str, name: str, img: np.ndarray, quality: int = 92) -> Path:
    p = path(kind, name)
    params = [cv2.IMWRITE_JPEG_QUALITY, quality] if p.suffix == ".jpg" else []
    ok, buf = cv2.imencode(p.suffix, img, params)
    if not ok:
        raise RuntimeError(f"could not encode {name}")
    p.write_bytes(buf.tobytes())
    return p


def load_image(kind: str, name: str, flags=cv2.IMREAD_COLOR) -> np.ndarray:
    p = path(kind, name)
    img = cv2.imdecode(np.fromfile(p, np.uint8), flags)
    if img is None:
        raise FileNotFoundError(p)
    return img
