"""Write the frontend's parity fixtures from the backend's own maths.

The browser re-implements two things the backend does (homography.ts mirrors
geometry.py, partition.ts mirrors partition.py). Those twins used to be kept in
step by hand, so they could drift apart silently: the live grid preview would
stop matching the render while every test still passed.

This script writes vectors the browser can check itself against. It does not
re-implement anything: every expectation is computed by the backend's own
functions (or read out of the texture the backend builds).

    cd backend
    .venv/Scripts/python scripts/make_parity.py            # -> frontend/src/__fixtures__/parity.json
    .venv/Scripts/python scripts/make_parity.py --out X.json

The seed is fixed, so the file is reproducible: rerun it after changing any
backend maths, and the frontend test will point at what moved.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.pipeline import geometry, partition, slab_edge  # noqa: E402
from app.pipeline.texture import build_texture  # noqa: E402

SEED = 20261112
DEFAULT_OUT = BACKEND.parent / "frontend" / "src" / "__fixtures__" / "parity.json"

# The tile layouts whose joints the browser draws.
LAYOUTS = ("straight", "staggered")


# ---------------------------------------------------------------- quads


def _corner_quad(angle_deg: float, w: float = 400.0, h: float = 300.0) -> list[list[float]]:
    """A parallelogram whose tl and br corners are `angle_deg` wide.

    Used to bracket `quad_is_valid`'s corner threshold: a quad at 12 degrees is
    a legitimate worktop seen nearly edge-on, so it must be valid, and a quad a
    degree or two from straight is the degenerate one that must be refused.
    """
    t = np.radians(angle_deg)
    a = np.array([0.0, 0.0])
    b = np.array([w, 0.0])
    d = np.array([-h * np.cos(t), h * np.sin(t)])  # the bl corner, clockwise
    return np.array([a, b, b + d, d]).round(4).tolist()


def _quad(rng: np.random.Generator, kind: str) -> list[list[float]]:
    """A quad (tl, tr, br, bl). `kind`: "valid", "invalid", "any"."""
    w = rng.uniform(200.0, 900.0)
    h = rng.uniform(150.0, 700.0)
    x0 = rng.uniform(-50.0, 500.0)
    y0 = rng.uniform(-50.0, 400.0)
    pts = np.array([[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]], float)
    if kind == "invalid":
        # mirrored (tl, tr, bl, br): the corners cross, so the homography folds
        return pts[[0, 1, 3, 2]].round(4).tolist()
    q = pts + rng.normal(0.0, 0.05, (4, 2)) * np.array([w, h])
    for _ in range(30):  # shrink the jitter until the quad is usable
        if geometry.quad_is_valid(q):
            break
        q = pts + (q - pts) * 0.85
    return q.round(4).tolist()


# ---------------------------------------------------------------- grid joints


def _runs(idx: np.ndarray) -> list[tuple[int, int]]:
    """The (start, end) of each run of consecutive indices."""
    if not len(idx):
        return []
    out, start = [], int(idx[0])
    for a, b in zip(idx, idx[1:]):
        if b != a + 1:
            out.append((start, int(a)))
            start = int(b)
    out.append((start, int(idx[-1])))
    return out


def _centres(flags: list[bool], step: float, period_mm: float) -> list[float]:
    """The centres (mm) of the contiguous True runs, merging one that wraps.

    A joint sits at the period's edge, so the grout run is cut in two by the
    texture's wrap; the two halves are one joint, centred on the edge.
    """
    runs, i, n = [], 0, len(flags)
    while i < n:
        if flags[i]:
            j = i
            while j + 1 < n and flags[j + 1]:
                j += 1
            runs.append((i, j))
            i = j + 1
        else:
            i += 1
    if len(runs) > 1 and runs[0][0] == 0 and runs[-1][1] == n - 1:
        runs = [(runs[-1][0] - n, runs[0][1])] + runs[1:-1]
    out = []
    for a, b in runs:
        mid = (a + b) / 2 + 0.5
        out.append(0.0 if mid < 0 else round((mid * step) % period_mm, 3))
    return sorted(set(out))


def _joints_in_texture(slab_w_mm: float, slab_h_mm: float, layout: str) -> dict:
    """The joint positions the backend's texture actually has, in mm.

    Asked of the texture `build_texture` builds, by sampling it the way the
    renderer does: a joint is where the texture's pixel is grout. Nothing here
    re-implements the layout rule - it is measured from the artefact.
    """
    side = 512  # big enough that an 8 mm joint is several pixels wide
    slab = np.full((side, side, 3), 210, np.uint8)
    tex = build_texture(slab, slab_w_mm, slab_h_mm, layout, grout_mm=8.0, grout_color=(0, 0, 0))
    img = tex.image
    px_per_mm = tex.px_per_mm
    h, w = img.shape[:2]
    step = 0.25  # mm

    def joint_at(u_mm: float, v_mm: float) -> bool:
        tx = int((u_mm * px_per_mm) % w)
        ty = int((v_mm * px_per_mm) % h)
        return int(img[ty, tx].max()) < 120

    n_u = int(slab_w_mm / step)
    n_v = int(slab_h_mm / step)
    # Sample away from the joints of the other axis: a horizontal joint row
    # would make every pixel of it look like a joint.
    # A vertical joint's position depends on the row it is in (the staggered
    # rows are shifted by half a tile), so both rows are asked separately:
    # the middle of the first texture row, and the middle of the second (the
    # shifted one).
    row0 = slab_h_mm / 2
    row1 = slab_h_mm + slab_h_mm / 2
    vert0 = _centres([joint_at(i * step, row0) for i in range(n_u)], step, slab_w_mm)
    vert1 = _centres([joint_at(i * step, row1) for i in range(n_u)], step, slab_w_mm)
    # The horizontal joints: a column a quarter of a tile in, where no vertical
    # joint ever falls.
    col = slab_w_mm / 4
    horiz = _centres([joint_at(col, i * step) for i in range(n_v)], step, slab_h_mm)
    return {
        "px_per_mm": px_per_mm,
        "vertical_row0_mm": vert0,
        "vertical_row1_mm": vert1,
        "horizontal_mm": horiz,
    }


# ---------------------------------------------------------------- main


def build() -> dict:
    rng = np.random.default_rng(SEED)

    validity = []
    for _ in range(40):
        kind = "invalid" if rng.random() < 0.35 else "valid"
        q = _quad(rng, kind)
        validity.append({"quad": q, "expected": bool(geometry.quad_is_valid(np.array(q)))})
    # The random quads above all have wide corners, so they pass whatever angle
    # the browser's twin uses. These bracket the threshold quad_is_valid really
    # applies: 2 and 3 degrees are folded, 5 and up are a surface seen edge-on.
    # The 12 degree case is the one a stricter browser constant (the old 15)
    # gets wrong: the server renders it.
    for angle in (2.0, 3.0, 5.0, 8.0, 12.0, 30.0):
        q = _corner_quad(angle)
        validity.append({"quad": q, "expected": bool(geometry.quad_is_valid(np.array(q)))})

    aspect = []
    for _ in range(40):
        q = _quad(rng, "any")
        f = float(rng.uniform(400.0, 2000.0))
        w = int(rng.choice([800, 1200, 1600, 2000]))
        h = int(rng.choice([600, 900, 1200]))
        aspect.append({
            "quad": q, "focal_px": f, "width": w, "height": h,
            "expected": float(geometry.rectangle_aspect(np.array(q), f, w, h)),
        })

    homography = []
    for _ in range(30):
        q = _quad(rng, "any")
        w_mm = float(rng.choice([600.0, 800.0, 1200.0, 3000.0]))
        h_mm = float(rng.choice([300.0, 600.0, 900.0, 2500.0]))
        H = geometry.quad_homography(np.array(q), w_mm, h_mm)
        homography.append({"quad": q, "width_mm": w_mm, "height_mm": h_mm,
                           "expected": H.round(9).tolist()})

    keys = []
    for _ in range(40):
        n_lines = int(rng.integers(1, 5))
        lines = []
        for _ in range(n_lines):
            x1, y1 = rng.uniform(-100, 900), rng.uniform(-100, 700)
            ang = rng.uniform(0, 2 * np.pi)
            length = rng.uniform(50, 900)
            lines.append([round(float(x1), 3), round(float(y1), 3),
                          round(float(x1 + length * np.cos(ang)), 3),
                          round(float(y1 + length * np.sin(ang)), 3)])
        x, y = rng.uniform(-50, 900), rng.uniform(-50, 700)
        keys.append({"lines": lines, "x": round(float(x), 3), "y": round(float(y), 3),
                     "expected": partition.key_at(lines, float(x), float(y))})

    parts = []
    for _ in range(20):
        n_lines = int(rng.integers(1, 4))
        lines = []
        for _ in range(n_lines):
            x1, y1 = rng.uniform(-50, 300), rng.uniform(-50, 250)
            ang = rng.uniform(0, 2 * np.pi)
            length = rng.uniform(80, 500)
            lines.append([round(float(x1), 3), round(float(y1), 3),
                          round(float(x1 + length * np.cos(ang)), 3),
                          round(float(y1 + length * np.sin(ang)), 3)])
        mask = np.zeros((300, 300), np.float32)
        yy, xx = np.mgrid[0:300, 0:300]
        mask[(xx > 20) & (xx < 280) & (yy > 20) & (yy < 280)] = 1.0
        alphas = partition.part_alphas(mask, lines)
        parts.append({"lines": lines, "expected": sorted(alphas.keys())})

    grid = []
    for layout in LAYOUTS:
        for slab_w, slab_h in ((600.0, 600.0), (300.0, 600.0), (800.0, 800.0)):
            j = _joints_in_texture(slab_w, slab_h, layout)
            grid.append({"layout": layout, "tile_w_mm": slab_w, "tile_h_mm": slab_h, **j})

    # the slab's edge profiles: the cross-sections the render draws, which the
    # browser's preview draws too (edgeProfiles.ts)
    profiles = []
    for profile in slab_edge.PROFILES:
        for t in (12.0, 20.0, 30.0, 40.0, 60.0, 100.0):
            top, size, bottom = slab_edge.profile_shape(profile, t)
            profiles.append({"profile": profile, "thickness_mm": t, "top": top,
                             "size": float(size), "bottom": float(bottom)})

    return {
        "_comment": "Generated by backend/scripts/make_parity.py - do not edit by hand.",
        "seed": SEED,
        "constants": {
            "MIN_QUAD_EDGE_PX": geometry.MIN_QUAD_EDGE_PX,
            # the corner threshold quad_is_valid actually applies (not a stricter one)
            "MIN_QUAD_CORNER_SIN": geometry.MIN_QUAD_CORNER_SIN_SHALLOW,
        },
        "quadIsValid": validity,
        "rectangleAspect": aspect,
        "rectToQuad": homography,
        "keyAt": keys,
        "partKeys": parts,
        "gridJoints": grid,
        "edgeProfiles": profiles,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = ap.parse_args()
    data = build()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"wrote {a.out}  "
          f"(validity {len(data['quadIsValid'])}, aspect {len(data['rectangleAspect'])}, "
          f"homography {len(data['rectToQuad'])}, keyAt {len(data['keyAt'])}, "
          f"partKeys {len(data['partKeys'])}, gridJoints {len(data['gridJoints'])})")


if __name__ == "__main__":
    main()
