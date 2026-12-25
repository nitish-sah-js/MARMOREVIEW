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
    .venv/Scripts/python scripts/export_training.py --finished \\
        --exclude-rooms scripts/benchmark_holdout.json --exclude-rooms scripts/countertop_holdout.json

`--finished` is the one to train on: one sample per room a person finished ("This room is
correct", `storage/benchmark/rooms/`), with every correction of the room in one label map.
One sample per fix teaches a kitchen's missed countertop as "object" in each of its wall
fixes. Such a sample has `labels_fixed.png` (`room_labels`), `labels_auto.png` when the
training log still has the room, `preview.jpg` (floor green, wall blue, countertop orange,
ignored red: to look at before training) and `meta.json`. It holds no path of this PC and no
depth points (they are the depth model's output), so the folder can go to another machine. A
room fixed again after it was saved is left out and named.

`--exclude-rooms` (may be given more than once) leaves out the rooms a file names: a holdout
file (`scripts/benchmark_holdout.json`, its `holdout` list) or a JSON list of room ids. A model
trained on a room the benchmark judges it with would be judged on what it learned.
"""
from __future__ import annotations

import argparse
import hashlib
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
PREVIEW_BGR = {1: (80, 200, 80), 2: (230, 140, 60), 4: (0, 140, 255), IGNORE: (40, 40, 220)}
PREVIEW_SIDE = 1200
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


# ------------------------------------------------------------------ finished rooms

def room_labels(auto: np.ndarray | None, truth: dict[str, np.ndarray]) -> np.ndarray:
    """A finished room's one label map: the person's floor, walls and countertop (a later one
    lies over an earlier one). A pixel the scan gave a surface and the person did not is
    ignored; the rest keeps the scan's label (object, ceiling, other), or is ignored when the
    scan's labels are gone (`auto` None)."""
    if auto is None:
        out = np.full(truth["floor"].shape, IGNORE, np.uint8)
    else:
        out = auto.copy()
        out[np.isin(auto, list(CODES.values()))] = IGNORE
    for kind, code in CODES.items():
        out[truth[kind]] = code
    return out


def _preview(photo: np.ndarray, codes: np.ndarray) -> np.ndarray:
    paint = photo.copy()
    for code, bgr in PREVIEW_BGR.items():
        paint[codes == code] = bgr
    out = cv2.addWeighted(photo, 0.55, paint, 0.45, 0)
    k = min(1.0, PREVIEW_SIDE / max(out.shape[:2]))
    return cv2.resize(out, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else out


def changed_since(storage: Path, meta: dict) -> bool:
    """The room was fixed again after it was saved (`app/benchmark.py`'s `changed_since`; a
    room with no fingerprint, or deleted since, has only its saved copy: that one counts)."""
    p = storage / "scans" / meta["room_id"] / "scan.json"
    saved = meta.get("scan_fingerprint")
    return bool(saved) and p.exists() and hashlib.sha1(p.read_bytes()).hexdigest() != saved


def export_finished(storage: Path, out: Path, exclude: set[str] | None = None) -> list[dict]:
    """One sample per finished room (see the module doc); returns the manifest rows."""
    rows, changed, broken, left_out = [], [], [], 0
    out.mkdir(parents=True, exist_ok=True)
    for meta_p in sorted((storage / "benchmark" / "rooms").glob("*/meta.json")):
        room = meta_p.parent
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        rid = meta["room_id"]
        again = changed_since(storage, meta)
        if again:
            changed.append(rid)
        if exclude and rid in exclude:
            left_out += 1
            continue
        if again:
            continue
        photo = cv2.imdecode(np.fromfile(room / "image.jpg", np.uint8), cv2.IMREAD_COLOR) \
            if (room / "image.jpg").exists() else None
        masks = {k: _read_gray(room / f"gt_{k}.png") for k in CODES}
        if photo is None or any(m is None or m.shape != photo.shape[:2] for m in masks.values()):
            broken.append(rid)
            continue
        truth = {k: m >= 128 for k, m in masks.items()}
        auto = _read_gray(storage / "training" / rid / "auto" / "labels.png")
        if auto is not None and auto.shape != photo.shape[:2]:
            auto = None  # not this photo's scan
        codes = room_labels(auto, truth)

        d = out / rid
        d.mkdir(exist_ok=True)
        shutil.copyfile(room / "image.jpg", d / "image.jpg")
        _write_png(d / "labels_fixed.png", codes)
        if auto is not None:
            _write_png(d / "labels_auto.png", auto)
        (d / "preview.jpg").write_bytes(cv2.imencode(".jpg", _preview(photo, codes))[1].tobytes())
        row = {"sample": rid, "room_id": rid, "kind": "room", "has_labels": True, "has_auto": auto is not None,
               "truth_px": {k: int(m.sum()) for k, m in truth.items()}, "source": "finished"}
        (d / "meta.json").write_text(json.dumps(row, indent=1), encoding="utf-8")
        rows.append(row)

    (out / "manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    if changed:
        print(f"{len(changed)} room(s) fixed again after they were saved, not in the dataset: open each, check it and "
              f"press \"Save again\": {', '.join(changed)}")
    if broken:
        print(f"left out {len(broken)} room(s) whose saved photo or masks cannot be read: {', '.join(broken)}")
    if exclude is not None:
        print(f"left out {left_out} of the {len(exclude)} excluded room(s)")
    return rows


def main(argv: list[str] | None = None) -> None:
    default_storage = Path(os.environ.get("MARBLE_STORAGE", BACKEND / "storage"))
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--storage", type=Path, default=default_storage, help="the server's storage folder")
    ap.add_argument("--out", type=Path, help="output folder (default <storage>/datasets/<time>)")
    ap.add_argument("--kind", choices=sorted(CODES), help="only fixes of this surface kind")
    ap.add_argument("--since", help="only fixes on or after this date (YYYY-MM-DD)")
    ap.add_argument("--finished", action="store_true",
                    help="one sample per room saved with \"This room is correct\" (what to train on)")
    ap.add_argument("--exclude-rooms", type=Path, metavar="FILE", action="append",
                    help="leave out these rooms: a holdout file (scripts/benchmark_holdout.json) "
                         "or a JSON list of room ids; may be given more than once")
    a = ap.parse_args(argv)
    if a.finished and (a.kind or a.since):
        ap.error("--finished takes whole rooms: not with --kind or --since")
    out = a.out or a.storage / "datasets" / time.strftime("%Y%m%d-%H%M%S")
    exclude = set().union(*map(excluded_rooms, a.exclude_rooms)) if a.exclude_rooms else None
    if a.finished:
        rows = export_finished(a.storage, out, exclude)
        print(f"{len(rows)} finished room(s) -> {out}  "
              f"({sum(r['truth_px']['countertop'] > 0 for r in rows)} with a countertop, "
              f"{sum(not r['has_auto'] for r in rows)} without the scan's own labels)")
        return
    rows = export(a.storage, out, a.kind, a.since, exclude)
    by_kind = {k: sum(r["kind"] == k for r in rows) for k in CODES}
    print(f"{len(rows)} sample(s) -> {out}  ({', '.join(f'{k} {n}' for k, n in by_kind.items())}; "
          f"{sum(r['action'] == 'replaced' for r in rows)} replaced, {sum(r['action'] == 'added' for r in rows)} added)")


if __name__ == "__main__":
    main()
