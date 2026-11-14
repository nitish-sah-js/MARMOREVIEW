"""Compare the two ways the model's classes become the app's six codes.

The labeller folds ADE20K's 150 classes into six codes (floor / wall / ceiling /
countertop / object / other). The way it does that decides whether a kitchen
counter is a tileable surface or an object:

  "sum"  - every class votes for its code and a code's classes are added up. The
            object bucket collects ~130 classes, so it always wins: a kitchen
            counter (the model calls it "cabinet" 0.88 *and* "counter" 0.85) comes
            out as an object, and no countertop is ever found.
  "top1" - every query votes for the code of its best class; the classes it hedges
            with are dropped.

This script labels photos with both and prints what each finds, so the change can
be judged on real rooms before it becomes the default.

    cd backend
    .venv/Scripts/python scripts/compare_foldings.py                       # the sample rooms
    .venv/Scripts/python scripts/compare_foldings.py --storage ../backend/storage
    .venv/Scripts/python scripts/compare_foldings.py --limit 20
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.pipeline import labels as L  # noqa: E402

NAMES = {L.OTHER: "other", L.FLOOR: "floor", L.WALL: "wall",
         L.CEILING: "ceiling", L.COUNTERTOP: "countertop", L.OBJECT: "object"}


def code_maps(model, image_bgr, lut):
    """The six-code map of one photo under both folding rules."""
    import torch

    h, w = image_bgr.shape[:2]
    s = L.INPUT_SHORT_SIDE / min(h, w)
    nh, nw = max(32, round(h * s / 32) * 32), max(32, round(w * s / 32) * 32)
    rgb = model_input(image_bgr, nh, nw)
    x = torch.from_numpy(rgb).permute(2, 0, 1)[None].to(model.device, model.dtype)
    with torch.inference_mode():
        out = model.model(pixel_values=x, task_inputs=model.task_inputs.to(x.device))
    cls, masks = out.class_queries_logits, out.masks_queries_logits
    maps = {}
    for rule in ("sum", "top1"):
        codes = L.query_code_scores(cls, masks, lut, rule).float()
        maps[rule] = L.upsampled_argmax(codes, h, w)
    return maps


def model_input(image_bgr, nh, nw):
    import cv2

    rgb = cv2.cvtColor(cv2.resize(image_bgr, (nw, nh), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
    arr = (rgb.astype(np.float32) / 255 - L._MEAN) / L._STD
    return arr


def counts(codes):
    return {NAMES[c]: int((codes == c).sum()) for c in range(6)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--storage", type=Path, default=None, help="the storage folder (its rooms/ are used)")
    ap.add_argument("--samples", type=Path, default=BACKEND.parent / "samples" / "rooms")
    ap.add_argument("--limit", type=int, default=12, help="how many photos to label")
    args = ap.parse_args()

    import cv2

    photos = sorted(args.samples.glob("*.jpg"))
    if args.storage:
        # the newest rooms first: those are the ones being looked at
        photos += sorted((args.storage / "rooms").glob("*.jpg"), key=lambda p: -p.stat().st_mtime)
    photos = photos[: args.limit]
    if not photos:
        print("no photos found")
        return

    model = L.get_labeler()
    if model is None:
        print("no label model available")
        return
    print(f"model: {model.name}  photos: {len(photos)}\n")
    header = f"{'photo':22} " + " ".join(f"{n:>11}" for n in ("countertop", "object", "floor", "wall", "ceiling"))
    print(f"{'':22} {'--- sum (today) ---':^60}")
    print(header)
    totals = {"sum": np.zeros(6), "top1": np.zeros(6)}
    for p in photos:
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        maps = code_maps(model, img, model.lut)
        line = f"{p.name[:22]:22} "
        for rule in ("sum", "top1"):
            c = counts(maps[rule])
            for k, n in NAMES.items():
                totals[rule][k] += c[n]
            if rule == "sum":
                line += " ".join(f"{c[n]:>11}" for n in ("countertop", "object", "floor", "wall", "ceiling"))
        c = counts(maps["top1"])
        print(line + "   -> top1: " + " ".join(f"{c[n]:>8}" for n in ("countertop", "object")))
    print("\ntotals over the photos:")
    for rule in ("sum", "top1"):
        parts = [f"{NAMES[c]}={int(totals[rule][c]):>9}" for c in (L.COUNTERTOP, L.OBJECT, L.FLOOR, L.WALL, L.CEILING)]
        print(f"  {rule:5} " + " ".join(parts))
    print("\nA big jump in 'countertop' and a small change in floor/wall/ceiling is what we want.")


if __name__ == "__main__":
    main()
