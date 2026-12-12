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

The variants are `tests/render_cases.VARIANTS`:

- `default`: the ordinary render, with the slab edge on and a new product's
  slab (square, 20 mm, the photo's own overhang);
- `edge-eased`, `edge-half-bullnose`: the same render with that profile;
- `edge-thick-overhang`: a 40 mm slab with a 40 mm overhang (its front moved out);
- `edge-off`: the explicit rollback render, with the slab-edge lighting off.

The edge variants exist only for the scenes with a countertop's front face.
A variant that is no longer listed is not deleted: remove its folder by hand.

The four switches are cleared before rendering, so the default reference always
shows the code's default behaviour rather than a developer's environment.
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

from tests.render_cases import CASES, VARIANTS, has_front_face, render_case  # noqa: E402

REFERENCE_DIR = BACKEND / "tests" / "reference"
MANIFEST = REFERENCE_DIR / "manifest.json"

# The switches the reference must not depend on (their defaults are today's
# behaviour; the reference shows that).
SWITCHES = ("MARBLE_SLAB_EDGE", "MARBLE_GLOSS", "MARBLE_SHADING_MODE", "MARBLE_MIP", "MARBLE_FLOOR_RECLAIM",
            "MARBLE_WALL_MERGE_GUARD", "MARBLE_SKIRTING", "MARBLE_BENT_WALL_MERGE", "MARBLE_WALL_TOPS",
            "MARBLE_SEAM_ENDS")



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
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def _path(variant: str, name: str) -> Path:
    if variant == "default":
        return REFERENCE_DIR / f"{name}.png"
    return REFERENCE_DIR / variant / f"{name}.png"


def build() -> dict[str, dict[str, tuple[bytes, list[str]]]]:
    """Render every case in every variant."""
    _clear_switches()
    out: dict[str, dict[str, tuple[bytes, list[str]]]] = {}
    for variant, (kwargs, slab_edge) in VARIANTS.items():
        os.environ["MARBLE_SLAB_EDGE"] = "on" if slab_edge else "off"
        cases: dict[str, tuple[bytes, list[str]]] = {}
        for name in CASES:
            img, surfaces = render_case(name, **kwargs)
            cases[name] = (_png(img), surfaces)
            print(f"{variant}: rendered {name}: {img.shape[1]}x{img.shape[0]}, "
                  f"surfaces: {', '.join(surfaces)}")
        out[variant] = cases
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--update", action="store_true", help="write the references (the default)")
    ap.add_argument("--check", action="store_true", help="compare with the references, write nothing")
    args = ap.parse_args()

    rendered = build()
    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    manifest = {"variants": {}}
    changed = []
    for variant, cases in rendered.items():
        manifest["variants"][variant] = {}
        for name, (data, surfaces) in cases.items():
            # The edge variants only matter for scenes with a countertop edge; the
            # other images would be byte-for-byte copies of the default reference.
            if variant != "default" and not has_front_face(surfaces):
                continue
            path = _path(variant, name)
            digest = hashlib.sha256(data).hexdigest()
            manifest["variants"][variant][name] = {"sha256": digest, "surfaces": surfaces}
            if args.check:
                old = _read_png(path)
                if old is None:
                    changed.append(f"{variant}/{name}: no reference")
                else:
                    new = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                    if not np.array_equal(old, new):
                        diff = np.abs(old.astype(np.int16) - new.astype(np.int16))
                        changed.append(f"{variant}/{name}: differs (max {diff.max()}, "
                                       f"{int((diff.max(axis=2) > 0).sum())} px)")
            elif args.update or not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
    # Keep the old top-level "cases" entry for tools that read the first version.
    manifest["cases"] = manifest["variants"].get("default", {})
    if not args.check:
        MANIFEST.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    if args.check:
        if changed:
            print("DIFFERS:", "; ".join(changed))
            sys.exit(1)
        print("the references match")
        return
    total = sum(p.stat().st_size for p in REFERENCE_DIR.rglob("*.png"))
    print(f"wrote {len(list(REFERENCE_DIR.rglob('*.png')))} reference(s) to {REFERENCE_DIR} "
          f"({total / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
