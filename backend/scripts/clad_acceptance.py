"""A clad object on a real room: its faces, their sizes and angles, and the render.

Runs the save path's own split (`cladding.clad_faces`) and its own bookkeeping
(`cladding.save_clad`, on a copy of the scan in memory - nothing is written) on a stored
selection mask, then lays one product on every wall and on the object, as the compose
does: the object as one flat surface (what the customer got before) and as its faces,
each on its own plane and lit against the wall behind it (what "tile every side"
saves). The numbers go to stdout and the images to `--out`, for a person to judge
against the reference picture (the numbers cannot judge the look).

    cd backend
    .venv/Scripts/python scripts/clad_acceptance.py --room 112a7c73c4c84b23 \\
        --mask eb305c2503ff4f1d --marble <id> --out ../fall_image/clad
"""
from __future__ import annotations

import argparse
import copy
import sys
import time
from pathlib import Path

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import logging  # noqa: E402

# The app's own log lines (the timings, which model ran): the server sets this in app/main.py,
# and a script that does not import the server has to say it itself.
logging.basicConfig(level=logging.INFO)

from app import models, storage  # noqa: E402
from app.schemas import ScanSurfaceIn  # noqa: E402
from app.services import cladding  # noqa: E402
from app.services import drawing  # noqa: E402
from app.services.geometry_cache import load_geometry, room_down  # noqa: E402
from app.products import product_texture  # noqa: E402
from app.pipeline import geometry, intrinsic, layout, scan, straighten  # noqa: E402
from app.pipeline.render import render_surface  # noqa: E402


def _label(img: np.ndarray, text: str) -> np.ndarray:
    out = img.copy()
    cv2.rectangle(out, (0, 0), (out.shape[1], 34), (25, 25, 25), -1)
    cv2.putText(out, text, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (240, 240, 240), 2, cv2.LINE_AA)
    return out


def lay_walls(img, room, room_scan, texture, finish, shading) -> np.ndarray:
    """Every wall of the scan (the plain ones and a clad object's faces) laid as the compose lays them."""
    lines = drawing.photo_lines(room.image)
    covered = drawing.covered(room_scan.labels, img.shape[:2])
    light = cladding.group_light(room_scan, covered, shading)
    out = img
    for surf in sorted((s for s in room_scan.surfaces if s.kind == "wall"), key=drawing.render_key):
        if surf.group:
            ref, gain = light[surf.group]
            out = render_surface(out, surf.alpha, surf.plane, texture, finish, 0.0, surf.offset_mm,
                                 shading=shading, light_ref=ref, shading_gain=gain, reflect=False)
        else:
            alpha = straighten.straighten_alpha(surf.alpha, img, lines, drawing.not_this_surface(room_scan.labels, "wall"))
            out = render_surface(out, alpha, surf.plane, texture, finish, 0.0, surf.offset_mm,
                                 shading=shading, covered=covered)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--room", required=True)
    ap.add_argument("--mask", required=True, help="a stored selection mask id (storage/masks/<id>.png)")
    ap.add_argument("--marble", required=True, help="the product to lay")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    with models.session() as s:
        room = s.get(models.Room, a.room)
    if room is None:
        print(f"no room {a.room}")
        return 2
    img = storage.load_image("rooms", room.image)
    mask = storage.load_image("masks", f"{a.mask}.png", cv2.IMREAD_GRAYSCALE) > 127
    geo = load_geometry(room.id)
    if geo is None:
        print("this room has no depth points: a clad save gives one surface")
        return 1
    t = time.perf_counter()
    clad = cladding.clad_faces(room, img, mask, geo)
    took = time.perf_counter() - t
    if clad is None:
        print(f"one plane: a clad save gives one surface ({took:.2f} s)")
        return 1
    down, _ = room_down(room.id, geo)
    print(f"{len(clad.faces)} faces in {took:.2f} s (gravity {'from the floor' if down is not None else 'unknown'})")
    for face, plane, offset in clad.faces:
        pts = geometry.sample_points(geo.points, geo.valid, geo.stride, face.alpha >= 0.5, erode=False)
        w_mm, h_mm = layout._worktop_size(pts.astype(np.float64), face.normal)
        tilt = (np.degrees(np.arccos(min(1.0, abs(float(face.normal @ down))))) if down is not None else float("nan"))
        print(f"  {face.role:6s} {int((face.alpha >= 0.5).sum()):7d} px  {w_mm:6.0f} x {h_mm:5.0f} mm  "
              f"{tilt:4.0f} deg to gravity  plane at {face.distance:5.0f} mm  "
              f"grid origin ({offset[0]:.0f}, {offset[1]:.0f}) mm")
    for i, (fi, _, _) in enumerate(clad.faces):
        for j in sorted(fi.convex_with):
            if j > i:
                fj = clad.faces[j][0]
                ang = np.degrees(np.arccos(min(1.0, abs(float(fi.normal @ fj.normal)))))
                print(f"  {fi.role} / {fj.role}: {ang:.0f} deg, a convex edge")
    total = np.sum([f.alpha for f, _, _ in clad.faces], axis=0)
    print(f"  the faces add up to the selection within {float(np.abs(total - clad.sel).max()):.3f}")

    texture, finish = product_texture(a.marble, "straight", 2.0, "#d8d4cc")
    shading = intrinsic.load_shading(room.id)
    stored = scan.load_scan(room.id) or scan.RoomScan("ok", [])
    old_face = next((s.id for s in stored.surfaces if s.group), None)

    # as one flat surface: the object's selection on its largest face's plane
    flat_scan = copy.deepcopy(stored)
    flat_scan.surfaces = [s for s in flat_scan.surfaces if not s.group]
    for s in flat_scan.surfaces:
        if s.kind == "wall":
            s.alpha = (s.alpha * (1.0 - clad.sel)).astype(np.float32)
    flat_scan.surfaces.append(scan.ScanSurface("wall-flat", "wall", "flat", clad.faces[0][1], clad.faces[0][2],
                                               clad.sel, source="hand"))
    flat = lay_walls(img, room, flat_scan, texture, finish, shading)

    # as its faces, through the save path's own bookkeeping (in memory)
    faced_scan = copy.deepcopy(stored)
    body = ScanSurfaceIn(kind="wall", mask_id=a.mask, quad=[(0, 0), (1, 0), (1, 1), (0, 1)], quad_width_mm=100,
                         replaces=old_face, clad=True)
    group, _ = cladding.save_clad(faced_scan, body, clad)
    faced = lay_walls(img, room, faced_scan, texture, finish, shading)
    if shading is not None:
        ref_px, gain = cladding.group_light(faced_scan, drawing.covered(faced_scan.labels, img.shape[:2]), shading)[group]
        ref = float(np.median(shading[ref_px]))
        print(f"  the object against the wall behind it: drawn {gain:.2f} x")
        for s in faced_scan.surfaces:
            if s.group == group:
                print(f"  {s.label}: light {float(np.median(shading[s.alpha >= 0.5])) / ref:.2f} of its largest face's")

    ys, xs = np.nonzero(clad.sel > 0)
    pad = 90
    y0, y1 = max(0, ys.min() - pad), min(img.shape[0], ys.max() + pad)
    x0, x1 = max(0, xs.min() - pad), min(img.shape[1], xs.max() + pad)
    crop = lambda im: im[y0:y1, x0:x1]  # noqa: E731
    gap = np.full((y1 - y0, 8, 3), 30, np.uint8)
    side = np.hstack([_label(crop(img), "photo"), gap, _label(crop(flat), "one surface"), gap,
                      _label(crop(faced), "every side")])
    cv2.imwrite(str(out_dir / f"{room.id}-clad.png"), side)
    cv2.imwrite(str(out_dir / f"{room.id}-every-side.jpg"), faced)
    print(f"images in {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
