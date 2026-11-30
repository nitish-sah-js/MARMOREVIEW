"""The rim of old surface around objects, in the room view: off and on, on real rooms.

For each room the compose runs twice through `api.compose.compose` itself (the stored scan, shading
and geometry; no model is loaded), once with `MARBLE_BAND=off` and once with `MARBLE_BAND=on` (both set
explicitly: the band is off by default), with one
layer: the wall product on every wall of the scan (and the floor product on the floor, when
given). Each call saves a render under `storage/renders`; it is read, copied to `--out` and
that one file is deleted again, so the storage is as it was.

The number per room is **the old surface left in the ring** (`band.doubt_band`'s ring): the mean
over the ring of clip(|image - new| / max(|old - new|, 8), 0, 1), where `old` and `new` are the
local means of the photo and of the band-on render over the surely tiled pixels. 1 is the old
photo, 0 is the tile. It is printed for the off image and for the on image. The numbers only
guard regressions. The ring is rebuilt here from the stored surface alphas, so it differs from the
pass's own where `compose` moved an outline (the straightener, `level.join_walls`,
`level.corner_seams`). Run against a storage, it copies customers' room photos into `--out`.
The acceptance is a person looking at the crops (`<room>-<n>-off.png` beside
`<room>-<n>-on.png`: each object next to a laid surface, 4x).

    cd backend
    .venv/Scripts/python scripts/band_acceptance.py --marble <wall product id> \\
        [--floor-marble <floor product id>] \\
        --rooms d26d3ac523a645e6 5b7e4710efc6424c --out storage/diag/band
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("MARBLE_PRELOAD", "off")

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import logging  # noqa: E402

# The app's own log lines (the timings, which model ran): the server sets this in app/main.py,
# and a script that does not import the server has to say it itself.
logging.basicConfig(level=logging.INFO)

from starlette.requests import Request  # noqa: E402
from sqlmodel import select  # noqa: E402

from app import models, storage  # noqa: E402
from app.api import compose as room_view  # noqa: E402
from app import schemas  # noqa: E402
from app.pipeline import band, scan  # noqa: E402

MAX_CROPS = 8
MARGIN_PX = 30
ZOOM = 4


def _compose(room_id: str, layers: list, user, band_on: bool) -> np.ndarray:
    """The room as `main.compose` draws it, with the band on or off; its file is removed again."""
    old = os.environ.get("MARBLE_BAND")
    os.environ["MARBLE_BAND"] = "on" if band_on else "off"
    try:
        body = schemas.ComposeIn(layers=layers)
        res = room_view.compose(room_id, body, Request({"type": "http", "headers": []}), user)
    finally:
        if old is None:
            os.environ.pop("MARBLE_BAND", None)
        else:
            os.environ["MARBLE_BAND"] = old
    name = res["image_url"].rsplit("/", 1)[1]
    try:
        return storage.load_image("renders", name)
    finally:
        storage.path("renders", name).unlink(missing_ok=True)


def _tones(photo: np.ndarray, render: np.ndarray, sure: np.ndarray):
    """The local means of the photo and the render over the surely tiled pixels, with the pass's reaches (its ring is rebuilt from the stored alphas, not compose's)."""
    old, n = band._local(photo, sure, band.SIGMA_PX)
    new, _ = band._local(render, sure, band.SIGMA_PX)
    ow, nw = band._local(photo, sure, band.SIGMA_WIDE_PX)
    nwr, _ = band._local(render, sure, band.SIGMA_WIDE_PX)
    thin = n < band.MIN_SHARE
    old[thin], new[thin] = ow[thin], nwr[thin]
    known = (n >= band.MIN_SHARE) | (nw >= band.MIN_SHARE_WIDE)
    return old, new, known


def old_surface_left(photo, render_off, render_on, ring, sure) -> tuple[float, float, int]:
    """The old surface left in the ring, for the off and the on render (1 = the photo, 0 = the tile)."""
    p, off, on = (x.astype(np.float32) for x in (photo, render_off, render_on))
    old, new, known = _tones(p, on, sure)
    r = ring & known
    if not r.any():
        return float("nan"), float("nan"), 0
    span = np.maximum(np.linalg.norm(old - new, axis=2), 8.0)

    def left(img):
        return float(np.clip(np.linalg.norm(img - new, axis=2) / span, 0, 1)[r].mean())

    return left(off), left(on), int(r.sum())


def _crops(ring: np.ndarray, shape: tuple[int, int]) -> list[tuple[int, int, int, int]]:
    """Boxes (x0, y0, x1, y1) of the connected pieces of the ring, biggest first."""
    near = cv2.dilate(ring.astype(np.uint8), np.ones((9, 9), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(near, connectivity=8)
    order = sorted(range(1, n), key=lambda i: -stats[i, cv2.CC_STAT_AREA])[:MAX_CROPS]
    h, w = shape
    boxes = []
    for i in order:
        x, y, bw, bh = (int(stats[i, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP,
                                                    cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        boxes.append((max(x - MARGIN_PX, 0), max(y - MARGIN_PX, 0),
                      min(x + bw + MARGIN_PX, w), min(y + bh + MARGIN_PX, h)))
    return boxes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rooms", nargs="+", required=True)
    ap.add_argument("--marble", required=True, help="a wall product's id")
    ap.add_argument("--floor-marble", help="a floor product's id (the floor is laid too)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    with models.session() as session:
        admin = session.exec(select(models.User).where(models.User.role == "admin")).first()
        if admin is None:
            raise SystemExit("no admin account")
        for pid in filter(None, [args.marble, args.floor_marble]):
            m = session.get(models.Marble, pid)
            if m is None:
                raise SystemExit(f"no product {pid}")
            print(f"product {pid}: {m.name} ({m.surfaces})")
        session.expunge(admin)

    print(f"{'room':18s} {'ring px':>8s} {'off':>6s} {'on':>6s}  crops")
    for room_id in args.rooms:
        with models.session() as session:
            room = session.get(models.Room, room_id)
        if room is None:
            print(f"{room_id}: no such room")
            continue
        room_scan = scan.load_scan(room_id)
        if room_scan is None or room_scan.status != "ok" or room_scan.labels is None:
            print(f"{room_id}: no scan")
            continue
        walls = [s.id for s in room_scan.surfaces if s.kind == "wall" and not s.group]
        floors = [s.id for s in room_scan.surfaces if s.kind == "floor"]
        layers = [schemas.ComposeLayer(marble_id=args.marble, surface_ids=walls)] if walls else []
        laid = [s for s in room_scan.surfaces if s.id in walls]
        if args.floor_marble and floors:
            layers.append(schemas.ComposeLayer(marble_id=args.floor_marble, surface_ids=floors))
            laid += [s for s in room_scan.surfaces if s.id in floors]
        if not layers:
            print(f"{room_id}: nothing to lay")
            continue

        photo = storage.load_image("rooms", room.image)
        off = _compose(room_id, layers, admin, False)
        on = _compose(room_id, layers, admin, True)
        cv2.imwrite(str(args.out / f"{room_id}-off.jpg"), off)
        cv2.imwrite(str(args.out / f"{room_id}-on.jpg"), on)

        tiled = np.zeros(photo.shape[:2], bool)
        for s in laid:
            tiled |= s.alpha >= 0.5
        codes = {band.KIND_CODE[s.kind] for s in laid}
        ring, _, sure = band.doubt_band(room_scan.labels, tiled, codes)
        left_off, left_on, n = old_surface_left(photo, off, on, ring, sure)

        boxes = _crops(ring, photo.shape[:2]) if ring.any() else []
        for k, (x0, y0, x1, y1) in enumerate(boxes, 1):
            for tag, img in (("off", off), ("on", on)):
                crop = img[y0:y1, x0:x1]
                crop = cv2.resize(crop, None, fx=ZOOM, fy=ZOOM, interpolation=cv2.INTER_CUBIC)
                cv2.imwrite(str(args.out / f"{room_id}-{k}-{tag}.png"), crop)
        where = "; ".join(f"{k}: x{x0}-{x1} y{y0}-{y1}" for k, (x0, y0, x1, y1) in enumerate(boxes, 1))
        print(f"{room_id:18s} {n:8d} {left_off:6.3f} {left_on:6.3f}  {where}")


if __name__ == "__main__":
    main()
