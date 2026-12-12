"""The countertop on real rooms: before and after the fixes, and the slab's settings.

For each room: the stored scan (made by the old code) and the room scanned again
in memory by today's code (from the photo, with the label model's classes -
nothing is written to the storage), both rendered with the same product through
the same slab renderer. Then the slab's settings on the new scan: thickness,
overhang and the edge profiles. Images and numbers go to `--out`, for a person to
judge (the numbers cannot judge the look).

    cd backend
    .venv/Scripts/python scripts/countertop_acceptance.py --marble 7f0a593966174ef3 \\
        --rooms 2338309024494f37 3db6ad3c365d40de 080dd2f62da3409a e634ed92f84343e5 \\
        --out ../fall_image/countertop
"""
from __future__ import annotations

import argparse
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
from app.services import drawing  # noqa: E402
from app.services.geometry_cache import load_geometry  # noqa: E402
from app.pipeline import countertop, labels, render, scan, slab_edge, straighten  # noqa: E402
from app.pipeline.labels import COUNTERTOP  # noqa: E402
from app.pipeline.texture import build_texture  # noqa: E402

SETTINGS = [
    ("20 mm square (default)", dict(thickness_mm=20.0, overhang_mm=20.0, profile="square")),
    ("40 mm", dict(thickness_mm=40.0, overhang_mm=20.0, profile="square")),
    ("60 mm", dict(thickness_mm=60.0, overhang_mm=20.0, profile="square")),
    ("overhang 40 mm", dict(thickness_mm=40.0, overhang_mm=40.0, profile="square")),
    ("bevel 40 mm", dict(thickness_mm=40.0, overhang_mm=20.0, profile="bevel")),
    ("half bullnose 40 mm", dict(thickness_mm=40.0, overhang_mm=20.0, profile="half_bullnose")),
    ("full bullnose 40 mm", dict(thickness_mm=40.0, overhang_mm=20.0, profile="full_bullnose")),
]


def _label(img: np.ndarray, text: str) -> np.ndarray:
    out = img.copy()
    scale = max(0.6, out.shape[1] / 1400)
    th = max(1, round(scale * 2))
    (tw, tht), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, th)
    cv2.rectangle(out, (0, 0), (out.shape[1], tht + base + 16), (25, 25, 25), -1)
    cv2.putText(out, text, (8, tht + 8), cv2.FONT_HERSHEY_SIMPLEX, scale, (240, 240, 240), th, cv2.LINE_AA)
    return out


def _row(images: list[np.ndarray], texts: list[str], height: int = 520) -> np.ndarray:
    tiles = []
    for im, t in zip(images, texts):
        s = height / im.shape[0]
        tiles.append(_label(cv2.resize(im, (round(im.shape[1] * s), height), interpolation=cv2.INTER_AREA), t))
    gap = np.full((height, 10, 3), 30, np.uint8)
    out = tiles[0]
    for t in tiles[1:]:
        out = np.hstack([out, gap, t])
    return out


def render_counters(photo, room_scan, geo, texture, spec: countertop.SlabSpec) -> np.ndarray:
    """The photo with every countertop of the scan laid, as the compose lays it."""
    lines = straighten.photo_lines(photo)
    covered = drawing.covered(room_scan.labels, photo.shape[:2])
    tiled = np.zeros(photo.shape[:2], bool)
    out = photo.copy()

    def draw(img, surf, alpha, gain, cov):
        return render.render_surface(img, alpha, surf.plane, texture, "polished", 0.0, surf.offset_mm,
                                     shading=None, grout_mm=0.0, covered=cov, shading_gain=gain,
                                     object_is_surface=surf.kind != "counter_edge")

    for top in (s for s in room_scan.surfaces if s.kind == "countertop"):
        faces = [s for s in room_scan.surfaces if s.kind == "counter_edge" and countertop.top_id_of(s.id) == top.id]
        out = countertop.render_worktop(out, photo, top, faces, spec, draw, label_map=room_scan.labels,
                                        geo=geo, lines=lines, tiled=tiled, covered=covered,
                                        not_this=lambda k: drawing.not_this_surface(room_scan.labels, k))
    return out


def _band_heights(room_scan, photo, geo) -> list[str]:
    """Each face's median band height (px) for 20 / 40 / 60 / 100 mm."""
    out = []
    for face in (s for s in room_scan.surfaces if s.kind == "counter_edge"):
        cols = slab_edge.columns_from_ranges((face.edge or {}).get("col_ranges") or [])
        if not len(cols):
            continue
        sample = cols[:: max(len(cols) // 40, 1)]
        hs = []
        for t in (20.0, 40.0, 60.0, 100.0):
            slab = countertop.build_slab(face, countertop.SlabSpec(t, 20.0, "square"), photo, geo, room_scan.labels)
            hs.append(np.median([slab["band"][:, c].sum() for c in sample]) if slab else 0.0)
        out.append(f"{face.id}: " + " / ".join(f"{h:.1f}" for h in hs) + " px")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rooms", nargs="+", required=True)
    ap.add_argument("--marble", required=True, help="a countertop product's id")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    with models.session() as session:
        marble = session.get(models.Marble, args.marble)
    if marble is None:
        raise SystemExit(f"no product {args.marble}")
    slab_img = storage.load_image("marbles", marble.image)
    texture = build_texture(slab_img, marble.width_mm, marble.height_mm, "continuous", 0.0, (200, 200, 200))
    labeler = labels.get_labeler()
    if labeler is None:
        raise SystemExit("the label model is not available")

    report = ["# Countertop acceptance", "",
              f"Product: {marble.name} ({marble.id}). Each room is scanned again in memory by today's",
              "code (from the photo, with the label model's classes); nothing is written to the storage.", ""]
    for rid in args.rooms:
        with models.session() as session:
            room = session.get(models.Room, rid)
        photo = storage.load_image("rooms", room.image)
        geo = load_geometry(rid)
        old = scan.load_scan(rid)
        t0 = time.perf_counter()
        codes, hints = labeler.label_full(photo)
        new = scan.scan_room(photo, codes, geo, geo.focal_px, refiner=None, hints=hints)
        scan_s = time.perf_counter() - t0
        base = countertop.SlabSpec()
        before = render_counters(photo, old, geo, texture, base) if old is not None else photo
        after = render_counters(photo, new, geo, texture, base)
        d = args.out / rid
        d.mkdir(exist_ok=True)
        cv2.imwrite(str(d / "1_before_after.jpg"),
                    _row([photo, before, after], ["photo", "BEFORE (the stored scan)", "AFTER (scanned again today)"]),
                    [cv2.IMWRITE_JPEG_QUALITY, 92])
        tops = [s for s in new.surfaces if s.kind == "countertop"]
        if tops:
            imgs = [render_counters(photo, new, geo, texture, countertop.SlabSpec(**kw)) for _, kw in SETTINGS]
            # the worktop's neighbourhood, so the edge can be seen
            m = np.zeros(photo.shape[:2], bool)
            for s in new.surfaces:
                if s.kind in ("countertop", "counter_edge"):
                    m |= s.alpha >= 0.5
            ys, xs = np.nonzero(m)
            pad = 40
            y0, y1 = max(ys.min() - pad, 0), min(ys.max() + pad, photo.shape[0])
            x0, x1 = max(xs.min() - pad, 0), min(xs.max() + pad, photo.shape[1])
            crops = [im[y0:y1, x0:x1] for im in imgs]
            names = [n for n, _ in SETTINGS]
            cv2.imwrite(str(d / "2_thickness_overhang.jpg"), _row(crops[:4], names[:4], 420),
                        [cv2.IMWRITE_JPEG_QUALITY, 92])
            cv2.imwrite(str(d / "3_profiles.jpg"), _row([crops[1]] + crops[4:], ["square 40 mm"] + names[4:], 420),
                        [cv2.IMWRITE_JPEG_QUALITY, 92])
            for (name, _), im in zip(SETTINGS, imgs):
                cv2.imwrite(str(d / f"full_{name.replace(' ', '_').replace('(', '').replace(')', '')}.jpg"), im,
                            [cv2.IMWRITE_JPEG_QUALITY, 92])

        def counters(sc):
            return [s.id for s in sc.surfaces if s.kind in ("countertop", "counter_edge")] if sc else []

        fixtures = int(((new.labels == COUNTERTOP) & hints.fixtures).sum())
        report += [f"## Room `{rid}`", "",
                   f"- before: {', '.join(counters(old)) or 'no countertop'}",
                   f"- after: {', '.join(counters(new)) or 'no countertop'} (scan {scan_s:.1f} s)",
                   f"- basin / toilet / stove pixels labelled countertop after: {fixtures}"]
        heights = _band_heights(new, photo, geo)
        if heights:
            report.append("- face height for a 20 / 40 / 60 / 100 mm slab: " + "; ".join(heights))
        report.append("")
        print(f"{rid}: before {counters(old)} | after {counters(new)}")
    (args.out / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("written to", args.out)


if __name__ == "__main__":
    main()
