"""Freeze the reference renders: what the render path produces today.

The slab-edge work changes the render path. To know that a change did not alter
the output, the output from *before* the change has to be kept and compared
pixel by pixel (see `tests/test_reference.py`).

    cd backend
    .venv/Scripts/python scripts/freeze_reference.py           # write the references
    .venv/Scripts/python scripts/freeze_reference.py --check   # compare, write nothing
    .venv/Scripts/python scripts/freeze_reference.py --update  # re-freeze after a change

The references live in `tests/reference/` (in the repository, so the test runs
everywhere). They are rendered from the ray-cast scenes of `tests/synthetic.py`
with their ground-truth labels and points: no model, no GPU, the same every
time.

The four switches are cleared before rendering, so a reference always shows the
*default* behaviour (and the test compares the default behaviour with it).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from tests.render_cases import CASES, render_case  # noqa: E402

REFERENCE_DIR = BACKEND / "tests" / "reference"
MANIFEST = REFERENCE_DIR / "manifest.json"

# The switches the reference must not depend on (their defaults are today's
# behaviour; the reference shows that).
SWITCHES = ("MARBLE_SLAB_EDGE", "MARBLE_GLOSS", "MARBLE_SHADING_MODE", "MARBLE_MIP")


def _clear_switches() -> None:
    for name in SWITCHES:
        os.environ.pop(name, None)


def _png(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 9])
    if not ok:
        raise RuntimeError("could not encode the reference image")
    return buf.tobytes()


def _read_png(path: Path) -> np.ndarray | None:
    if not path.exists():
        return None
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    return img


def build() -> dict:
    """Render every case; returns {name: (png bytes, surfaces)}."""
    _clear_switches()
    out = {}
    for name in CASES:
        img, surfaces = render_case(name)
        out[name] = (_png(img), surfaces)
        print(f"rendered {name}: {img.shape[1]}x{img.shape[0]}, surfaces: {', '.join(surfaces)}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--update", action="store_true", help="write the references (the default)")
    ap.add_argument("--check", action="store_true", help="compare with the references, write nothing")
    args = ap.parse_args()

    rendered = build()
    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    manifest = {"cases": {}}
    changed = []
    for name, (data, surfaces) in rendered.items():
        path = REFERENCE_DIR / f"{name}.png"
        digest = hashlib.sha256(data).hexdigest()
        manifest["cases"][name] = {"sha256": digest, "surfaces": surfaces}
        if args.check:
            old = _read_png(path)
            if old is None:
                changed.append(f"{name}: no reference")
            else:
                new = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                if not np.array_equal(old, new):
                    diff = np.abs(old.astype(np.int16) - new.astype(np.int16))
                    changed.append(f"{name}: differs (max {diff.max()}, "
                                   f"{int((diff.max(axis=2) > 0).sum())} px)")
        elif args.update or not path.exists():
            path.write_bytes(data)
    if not args.check:
        MANIFEST.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    if args.check:
        if changed:
            print("DIFFERS:", "; ".join(changed))
            sys.exit(1)
        print("the references match")
        return
    total = sum(p.stat().st_size for p in REFERENCE_DIR.glob("*.png"))
    print(f"wrote {len(rendered)} reference(s) to {REFERENCE_DIR} ({total / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
