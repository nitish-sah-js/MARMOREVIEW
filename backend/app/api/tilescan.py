"""The tile scan: where the tile is in a seller's photo, and what it looks like cut out.

A seller photographs a tile lying on a table, or picks such a photo on the computer.
`detect` says where the tile's four corners are; the seller corrects them if they are
off, and `preview` shows the tile cut out and straightened. Neither stores anything: the
tile is stored when the photo is uploaded with its corners (`api/catalogue.py`).

Both need a signed-in account. Neither takes an id, so there is no owner to check.
"""
from __future__ import annotations

import json

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from .. import auth, storage
from ..models import User
from ..pipeline import tilequad
from ..pipeline.segment import get_segmenter

router = APIRouter()


def read_corners(raw: str) -> np.ndarray:
    """The `corners` field of an upload: four points, checked. 400 with a sentence if not."""
    try:
        return tilequad.check_corners(json.loads(raw))
    except ValueError as e:      # a JSON error is a ValueError too
        raise HTTPException(400, f"corners: {e}")


def _photo(image: UploadFile, max_side: int) -> np.ndarray:
    try:
        return storage.decode_image(image.file.read(), max_side)
    except ValueError as e:
        raise HTTPException(400, str(e))


# Plain `def`, not `async def`: FastAPI runs them in its thread pool, so the segmenter
# does not hold up every other request while it works.


@router.post("/api/seller/tile-scan/detect")
def detect_tile(image: UploadFile = File(...), user: User = Depends(auth.require_user)):
    """Where the tile is in a seller's photo. Nothing is kept."""
    img = _photo(image, tilequad.MAX_DETECT_SIDE)
    found = tilequad.find_tile(img, get_segmenter())
    return {"corners": np.asarray(found.corners).tolist(), "found": found.found,
            "aspect": float(found.aspect), "blur_px": found.blur_px, "sharp": found.sharp}


@router.post("/api/seller/tile-scan/preview")
def preview_tile(image: UploadFile = File(...), corners: str = Form(...),
                 aspect: float = Form(..., gt=0.05, lt=20),
                 user: User = Depends(auth.require_user)):
    """The tile as it would be stored, small. Nothing is kept."""
    quad = read_corners(corners)
    flat = tilequad.rectify(_photo(image, tilequad.MAX_DETECT_SIDE), quad, aspect, tilequad.PREVIEW_SIDE)
    ok, buf = cv2.imencode(".jpg", flat, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise HTTPException(500, "the preview could not be made")
    return Response(buf.tobytes(), media_type="image/jpeg")
