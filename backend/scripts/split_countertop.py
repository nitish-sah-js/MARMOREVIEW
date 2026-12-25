"""Draw the test kitchens: the finished kitchens a new label model is judged on and never
trained on.

Run it once, when every kitchen photo is in and finished ("This room is correct"), before the
first training on them. It writes `scripts/countertop_holdout.json`, which the export
(`export_training.py --exclude-rooms`), the fine-tune (`finetune_labeler.py`) and the
benchmark (`benchmark.py --run --split countertop`) read. It never draws a second time: a
test set chosen again after a training is no test.

The candidates are the finished rooms with a countertop that are not among the benchmark's
first 36 (`benchmark_holdout.json`: those have a split of their own). The draw is random with
a fixed seed, in proportion between the kitchens whose countertop the scan missed and the ones
it found. Photos of one kitchen go to one side together: name them in a file of room ids,
`[["id1", "id2"], ["id3", "id4", "id5"]]`, and give it with --same-kitchen.
A new photo of one of the first 36 rooms goes where that room already is: to the training, or
to the test.

    cd backend
    .venv/Scripts/python scripts/split_countertop.py --size 20 --same-kitchen groups.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_training import changed_since  # noqa: E402  (one meaning of "fixed again after saving")

BACKEND = Path(__file__).resolve().parents[1]
BENCHMARK_HOLDOUT = BACKEND / "scripts" / "benchmark_holdout.json"
OUT = BACKEND / "scripts" / "countertop_holdout.json"
COUNTERTOP = 4  # app/pipeline/labels.py
FOUND_IOU = 0.6  # the benchmark's line between a found and a missed countertop
SEED = 20261225


def missed(auto: np.ndarray | None, countertop: np.ndarray) -> bool:
    """Whether the scan's first labels missed the countertop the person drew."""
    if auto is None or auto.shape != countertop.shape:
        return True
    said = auto == COUNTERTOP
    return float((said & countertop).sum() / max((said | countertop).sum(), 1)) < FOUND_IOU


def choose(kitchens: dict[str, bool], groups: list[list[str]], size: int, seed: int) -> list[str]:
    """The test rooms of `kitchens` (room id -> its countertop was missed): `size` of them, or
    a few less when a group does not fit. A group is one kitchen (missed if any photo of it is)."""
    grouped = {r for g in groups for r in g}
    units = [sorted(g) for g in groups] + [[r] for r in sorted(kitchens) if r not in grouped]
    strata = [[u for u in sorted(units) if any(kitchens[r] for r in u) is m] for m in (True, False)]
    n_missed = round(size * sum(map(len, strata[0])) / max(len(kitchens), 1))
    rng = np.random.default_rng(seed)
    out: list[str] = []
    for stratum, n in zip(strata, (n_missed, size - n_missed)):
        took = 0
        for i in rng.permutation(len(stratum)):
            if took + len(stratum[i]) <= n:
                out += stratum[i]
                took += len(stratum[i])
    return sorted(out)


def _gray(p: Path) -> np.ndarray | None:
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE) if p.exists() else None


def new_kitchens(storage: Path, old_rooms: set[str]) -> dict[str, bool]:
    """The finished rooms with a countertop, outside `old_rooms`: id -> missed by the scan.
    Refuses while one was fixed again after it was saved: the draw is made once, and a test
    kitchen's saved outline is what every model is judged against."""
    out, changed = {}, []
    for meta_p in sorted((storage / "benchmark" / "rooms").glob("*/meta.json")):
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        rid = meta["room_id"]
        truth = _gray(meta_p.parent / "gt_countertop.png")
        if rid in old_rooms or truth is None or not (truth >= 128).any():
            continue
        if changed_since(storage, meta):
            changed.append(rid)
        out[rid] = missed(_gray(storage / "training" / rid / "auto" / "labels.png"), truth >= 128)
    if changed:
        raise SystemExit(f"{len(changed)} kitchen(s) fixed again after they were saved: open each, check it and press "
                         f"\"Save again\", then draw: {', '.join(changed)}")
    return out


def beside_old_rooms(groups: list[list[str]], old: dict) -> tuple[set[str], set[str]]:
    """The new photos of a kitchen that is already among the benchmark's first rooms, as
    (to the test, to the training): a kitchen the model is trained on is no test of it, and
    one it is judged on is never trained on."""
    test, train = set(), set()
    for g in groups:
        before = set(g) & set(old["rooms"])
        if before:
            (test if before <= set(old["holdout"]) else train).update(set(g) - before)
    return test, train


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--storage", type=Path, default=Path(os.environ.get("MARBLE_STORAGE", BACKEND / "storage")))
    ap.add_argument("--size", type=int, default=20, help="how many rooms to keep for the test")
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--same-kitchen", type=Path, metavar="FILE",
                    help="JSON list of lists: the room ids of photos that show one kitchen")
    ap.add_argument("--benchmark-holdout", type=Path, default=BENCHMARK_HOLDOUT)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)

    if a.out.exists():
        raise SystemExit(f"already drawn: {a.out}. The test kitchens are chosen once and never again")
    old = json.loads(a.benchmark_holdout.read_text(encoding="utf-8"))
    kitchens = new_kitchens(a.storage, set(old["rooms"]))
    groups = json.loads(a.same_kitchen.read_text(encoding="utf-8")) if a.same_kitchen else []
    named = [r for g in groups for r in g]
    unknown = sorted(set(named) - set(kitchens) - set(old["rooms"]))
    if unknown:
        raise SystemExit(f"--same-kitchen names rooms that are not finished kitchens: {', '.join(unknown)}")
    if len(named) != len(set(named)):
        raise SystemExit("--same-kitchen names a room twice: put all photos of one kitchen in one list")
    if a.size < 1 or 3 * a.size > len(kitchens):
        raise SystemExit(f"--size {a.size} of {len(kitchens)} new kitchen(s): keep at least 1 and at most a third "
                         "for the test")
    to_test, to_train = beside_old_rooms(groups, old)
    free = {r: m for r, m in kitchens.items() if r not in to_test | to_train}
    held = sorted(to_test) + choose(free, [g for g in groups if set(g) <= set(free)],
                                    max(a.size - len(to_test), 0), a.seed)
    a.out.write_text(json.dumps({
        "rule": "Finished kitchens a label model is judged on and never trained on, drawn once by "
                "scripts/split_countertop.py: at random with the seed, in proportion between the kitchens the "
                f"scan missed (countertop IoU below {FOUND_IOU}) and found; photos of one kitchen together.",
        "created": time.strftime("%Y-%m-%d"), "seed": a.seed, "size": a.size, "holdout": sorted(held),
        "rooms": sorted(kitchens), "missed_kitchens": sorted(r for r, m in kitchens.items() if m),
        "groups": groups}, indent=1), encoding="utf-8")
    print(f"{len(held)} test kitchens of {len(kitchens)} ({sum(kitchens[r] for r in held)} of them missed by the "
          f"scan) -> {a.out}")


if __name__ == "__main__":
    main()
