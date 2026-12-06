"""Export the training-data log (app/training.py) as a fine-tuning dataset.

One sample per "Fix a surface" record:

    <out>/<sample>/
        image.jpg         the room photo
        mask.png          the user's selection (255 = the surface), the target
        before.png        the scan's alpha of the surface the user replaced (0-255);
                          missing when the user added a surface the scan had missed
        labels_auto.png   the labeller's codes as scanned (0 OTHER 1 FLOOR 2 WALL
                          3 CEILING 4 COUNTERTOP 5 OBJECT)
        labels_fixed.png  labels_auto corrected by the fix, for fine-tuning the labeller:
                          mask -> the surface's code; pixels the scan gave the replaced
                          surface but the user left out, and mask pixels the scan called
                          OBJECT, -> 255 (ignore: we can't tell what they really are),
                          except pixels the user circled in with "add" (-> the surface's
                          code: they said so); pixels they cut out with "cut" that the scan
                          gave this surface's code -> 255
        start.png, edits.json, added.png, cut.png
                          how the user got there (see app/training.py), when recorded:
                          the scan outline they started from, their loops, and the pixels
                          their add / cut loops changed (prompts for a future SAM fine-tune)
        meta.json         the fix's meta plus the sample's source paths
    <out>/manifest.jsonl  one line per sample

Records without a finished automatic scan still export image, mask and meta (no
labels / before). The hand mask comes from click segmentation, so its edges are good
but not perfect: touch up a sample of masks by hand before training edge models.

    cd backend
    .venv/Scripts/python scripts/export_training.py                      # -> storage/datasets/<time>/
    .venv/Scripts/python scripts/export_training.py --kind wall --since 2026-11-01 --out D:/data/walls
    .venv/Scripts/python scripts/export_training.py --exclude-rooms scripts/benchmark_holdout.json

`--exclude-rooms` leaves out every fix of the rooms a file names: the benchmark's holdout
(`scripts/benchmark_holdout.json`, its `holdout` list) or a JSON list of room ids. A model
trained on a room the benchmark judges it with would be judged on what it learned.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from pathlib import Path

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
# Mirrors app/pipeline/labels.py (kept local so the script needs no models or app config).
CODES = {"floor": 1, "wall": 2, "countertop": 4}
OBJECT = 5
IGNORE = 255
EDIT_FILES = ("start.png", "edits.json", "added.png", "cut.png")  # copied as recorded


def _read_gray(p: Path) -> np.ndarray | None:
    if not p.exists():
        return None
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)


def _write_png(p: Path, img: np.ndarray) -> None:
    p.write_bytes(cv2.imencode(".png", img)[1].tobytes())


def fixed_labels(auto: np.ndarray, mask: np.ndarray, before: np.ndarray | None, kind: str,
                 added: np.ndarray | None = None, cut: np.ndarray | None = None) -> np.ndarray:
    """The scan's labels with one fix applied (see the module doc)."""
    code = CODES[kind]
    out = auto.copy()
    if before is not None:
        out[(before >= 128) & ~mask] = IGNORE
    if cut is not None:
        out[cut & ~mask & (auto == code)] = IGNORE
    out[mask] = code
    out[mask & (auto == OBJECT)] = IGNORE
    if added is not None:
        out[added & mask] = code
    return out


def excluded_rooms(path: Path) -> set[str]:
    """The room ids a file names: a holdout file (`{"holdout": [...]}`) or a JSON list."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    ids = data["holdout"] if isinstance(data, dict) else data
    if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
        raise SystemExit(f"{path}: expected a list of room ids (or a holdout file)")
    return set(ids)


def export(storage: Path, out: Path, kind: str | None = None, since: str | None = None,
           exclude: set[str] | None = None) -> list[dict]:
    """Write the dataset to `out`, without the fixes of the rooms in `exclude`; returns the
    manifest rows."""
    rows, skipped, left_out = [], 0, 0
    out.mkdir(parents=True, exist_ok=True)
    for fix in sorted((storage / "training").glob("*/fixes/*")):
        meta_p = fix / "meta.json"
        if not meta_p.exists():  # unfinished record
            skipped += 1
            continue
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        if (kind and meta["kind"] != kind) or (since and meta["time"][:10] < since):
            continue
        if exclude and meta["room_id"] in exclude:
            left_out += 1
            continue
        image_p = storage / "rooms" / meta["room_image"]
        mask = _read_gray(fix / "mask.png")
        if mask is None or not image_p.exists():
            skipped += 1
            continue
        mask = mask >= 128
        auto_dir = storage / "training" / meta["room_id"] / "auto"
        has_auto = (auto_dir / "scan.json").exists()
        auto = _read_gray(auto_dir / "labels.png") if has_auto else None
        before = _read_gray(auto_dir / f"{meta['replaced']}.png") if has_auto and meta["replaced"] else None
        if auto is not None and auto.shape != mask.shape:
            auto = before = None  # not this photo's scan
        if before is not None and before.shape != mask.shape:
            before = None

        added, cut = (_read_gray(fix / f"{n}.png") for n in ("added", "cut"))
        added = added >= 128 if added is not None and added.shape == mask.shape else None
        cut = cut >= 128 if cut is not None and cut.shape == mask.shape else None

        d = out / fix.name
        d.mkdir(exist_ok=True)
        shutil.copyfile(image_p, d / "image.jpg")
        _write_png(d / "mask.png", mask.astype(np.uint8) * 255)
        if before is not None:
            _write_png(d / "before.png", before)
        if auto is not None:
            _write_png(d / "labels_auto.png", auto)
            _write_png(d / "labels_fixed.png", fixed_labels(auto, mask, before, meta["kind"], added, cut))
        for name in EDIT_FILES:
            if (fix / name).exists():
                shutil.copyfile(fix / name, d / name)
        row = {**meta, "sample": fix.name, "has_before": before is not None, "has_labels": auto is not None,
               "has_edits": (fix / "edits.json").exists(), "source_fix": str(fix), "source_image": str(image_p)}
        (d / "meta.json").write_text(json.dumps(row, indent=1), encoding="utf-8")
        rows.append(row)

    with open(out / "manifest.jsonl", "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    if skipped:
        print(f"skipped {skipped} incomplete record(s)")
    if exclude is not None:
        print(f"left out {left_out} fix(es) of the {len(exclude)} excluded room(s)")
    return rows


def main(argv: list[str] | None = None) -> None:
    default_storage = Path(os.environ.get("MARBLE_STORAGE", BACKEND / "storage"))
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--storage", type=Path, default=default_storage, help="the server's storage folder")
    ap.add_argument("--out", type=Path, help="output folder (default <storage>/datasets/<time>)")
    ap.add_argument("--kind", choices=sorted(CODES), help="only fixes of this surface kind")
    ap.add_argument("--since", help="only fixes on or after this date (YYYY-MM-DD)")
    ap.add_argument("--exclude-rooms", type=Path, metavar="FILE",
                    help="leave out these rooms' fixes: a holdout file (scripts/benchmark_holdout.json) "
                         "or a JSON list of room ids")
    a = ap.parse_args(argv)
    out = a.out or a.storage / "datasets" / time.strftime("%Y%m%d-%H%M%S")
    rows = export(a.storage, out, a.kind, a.since, excluded_rooms(a.exclude_rooms) if a.exclude_rooms else None)
    by_kind = {k: sum(r["kind"] == k for r in rows) for k in CODES}
    print(f"{len(rows)} sample(s) -> {out}  ({', '.join(f'{k} {n}' for k, n in by_kind.items())}; "
          f"{sum(r['action'] == 'replaced' for r in rows)} replaced, {sum(r['action'] == 'added' for r in rows)} added)")


if __name__ == "__main__":
    main()
