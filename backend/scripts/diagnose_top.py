"""Diagnose the countertop: how straight is its edge, how thick is its band, and
how sharp is the tile on it?

The sharpness question has four possible answers - the gloss, the shading, the
source's own resolution and the mip choice - and one experiment tells them
apart: render the same room with each of them changed and measure.

The measurement is against the slab's *own* texture, resampled to the density
the surface is rendered at (see `pipeline/sharpness.py`): a soft marble is not
blamed for being soft, and a graphic tile is not credited for being sharp.

    cd backend
    .venv/Scripts/python scripts/diagnose_top.py --room <id> --marble <id>
    .venv/Scripts/python scripts/diagnose_top.py --room <id> --marble <id> --matrix
    .venv/Scripts/python scripts/diagnose_top.py --list-rooms

The room's scan and lighting are read from the storage (they were computed at
upload), so no model runs here. The images and the numbers go to
`storage/diag/<timestamp>/`.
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
from sqlmodel import select

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app import models, storage  # noqa: E402
from app.pipeline import depth, intrinsic, render, scan, sharpness, straighten  # noqa: E402
from app.pipeline.texture import build_texture  # noqa: E402

# The configurations of the experiment: the four candidates, one at a time, and
# the combinations that show what each is worth.
CONFIGS = {
    "base": {},
    "no_gloss": {"MARBLE_GLOSS": "off"},
    "flat_shading": {"MARBLE_SHADING_MODE": "flat"},
    "lowfreq_shading": {"MARBLE_SHADING_MODE": "lowfreq"},
    "aniso": {"MARBLE_MIP": "aniso"},
    "aniso_flat": {"MARBLE_MIP": "aniso", "MARBLE_SHADING_MODE": "flat"},
    "aniso_lowfreq": {"MARBLE_MIP": "aniso", "MARBLE_SHADING_MODE": "lowfreq"},
    "no_gloss_aniso": {"MARBLE_GLOSS": "off", "MARBLE_MIP": "aniso"},
}


# ---------------------------------------------------------------- the room


def list_rooms() -> list[dict]:
    """The rooms in the storage, with their surfaces."""
    with models.session() as s:
        rooms = s.exec(select(models.Room).order_by(models.Room.created_at.desc())).all()
    out = []
    for r in rooms:
        room_scan = scan.load_scan(r.id)
        if room_scan is None or room_scan.status != "ok":
            continue
        surfaces = [x.id for x in room_scan.surfaces]
        if not any(x.startswith("counter") for x in surfaces):
            continue
        out.append({"id": r.id, "created": str(r.created_at), "surfaces": surfaces})
    return out


def load_room(room_id: str):
    """The room's photo, scan and lighting (all cached: no model runs)."""
    with models.session() as s:
        room = s.get(models.Room, room_id)
    if room is None:
        raise SystemExit(f"no room {room_id}")
    photo = storage.load_image("rooms", room.image)
    room_scan = scan.load_scan(room_id)
    if room_scan is None or room_scan.status != "ok":
        raise SystemExit(f"the room {room_id} has no scan")
    shading = intrinsic.load_shading(room_id)
    return room, photo, room_scan, shading


def load_depth(room_id: str, shape: tuple[int, int]) -> np.ndarray | None:
    """The distance from the camera to every pixel (the room's own points).

    The sharpness is split by it: the near end of a worktop against its far end.
    """
    path = storage.path("geometry", f"{room_id}.npz")
    if not path.exists():
        return None
    geo = depth.RoomGeometry.load(path)
    h, w = shape
    dist = np.linalg.norm(geo.points.astype(np.float32), axis=2)
    iy = np.minimum(np.arange(h) // geo.stride, dist.shape[0] - 1)
    ix = np.minimum(np.arange(w) // geo.stride, dist.shape[1] - 1)
    return dist[np.ix_(iy, ix)]


def load_marble(marble_id: str):
    """The product's photo and its details."""
    with models.session() as s:
        m = s.get(models.Marble, marble_id)
    if m is None:
        raise SystemExit(f"no product {marble_id}")
    img = storage.load_image("marbles", m.image)
    return m, img


# ---------------------------------------------------------------- the render


def compose_countertops(photo, room_scan, surfaces, texture, finish: str, grout_mm: float,
                        shading, shading_key) -> np.ndarray:
    """The photo with the countertops (and their front edges) tiled, as the
    server's compose would."""
    from app.main import _covered, _not_this_surface

    out = photo.copy()
    lines = straighten.photo_lines(photo)
    covered = _covered(room_scan.labels, photo.shape[:2])
    for surf in surfaces:
        alpha = straighten.straighten_alpha(surf.alpha, photo, lines,
                                            _not_this_surface(room_scan.labels, surf.kind))
        out = render.render_surface(out, alpha, surf.plane, texture, finish, 0.0, surf.offset_mm,
                                    shading=shading, grout_mm=grout_mm, shading_key=shading_key,
                                    covered=covered)
    return out


# ---------------------------------------------------------------- the geometry


def _column_edges(mask: np.ndarray):
    """(columns, first row, last row) of a mask."""
    cols = np.nonzero(mask.any(axis=0))[0]
    if not len(cols):
        return cols, np.array([]), np.array([])
    sub = mask[:, cols]
    first = np.argmax(sub, axis=0)
    last = mask.shape[0] - 1 - np.argmax(sub[::-1], axis=0)
    return cols, first.astype(float), last.astype(float)


def _line_residual(xs: np.ndarray, ys: np.ndarray) -> float:
    """The RMS distance of the points to their best line (the total least squares fit)."""
    if len(xs) < 3:
        return 0.0
    c = np.array([xs.mean(), ys.mean()])
    pts = np.column_stack([xs - c[0], ys - c[1]])
    _, _, vt = np.linalg.svd(pts, full_matrices=False)
    d = vt[0]
    r = pts @ np.array([-d[1], d[0]])
    return float(np.sqrt((r ** 2).mean()))


def _mm_per_px(plane, x: float, y: float) -> float:
    """The local scale of the plane: millimetres per image pixel."""
    H = plane.homography()
    Hinv = np.linalg.inv(H)

    def uv(px, py):
        q = Hinv @ np.array([px, py, 1.0])
        return q[:2] / q[2]

    u0, v0 = uv(x, y)
    u1, v1 = uv(x + 1, y)
    u2, v2 = uv(x, y + 1)
    return float(np.hypot(u1 - u0, v1 - v0) + np.hypot(u2 - u0, v2 - v0)) / 2.0


def edge_metrics(room_scan) -> list[dict]:
    """What the scan found at each countertop's front edge.

    The band's top edge is the seam (where the top's plane meets the front
    face's) - it should be a straight line. The top's own boundary (where the
    scan's alpha ends) is where the picture's wobble would show.
    """
    out = []
    tops = [s for s in room_scan.surfaces if s.kind == "countertop"]
    for top in tops:
        for edge in [s for s in room_scan.surfaces if s.id.startswith(top.id + "-edge")]:
            band = edge.alpha >= 0.5
            cols, first, last = _column_edges(band)
            if not len(cols):
                continue
            # the top's own boundary over the same columns
            top_mask = top.alpha >= 0.5
            tcols, _, tlast = _column_edges(top_mask)
            top_rows = np.full(len(cols), np.nan)
            for i, c in enumerate(cols):
                hit = np.nonzero(tcols == c)[0]
                if len(hit):
                    top_rows[i] = tlast[hit[0]]
            have = np.isfinite(top_rows)
            height = last - first + 1
            mid_x = float(cols[len(cols) // 2])
            mid_y = float(first[len(first) // 2])
            mm_per_px = _mm_per_px(edge.plane, mid_x, mid_y)
            out.append({
                "top": top.id,
                "edge": edge.id,
                "columns": int(len(cols)),
                "band_top_residual_px": round(_line_residual(cols.astype(float), first), 3),
                "band_bottom_residual_px": round(_line_residual(cols.astype(float), last), 3),
                "top_boundary_residual_px": round(_line_residual(cols[have].astype(float), top_rows[have]), 3),
                "band_height_px": round(float(np.median(height)), 2),
                "mm_per_px": round(mm_per_px, 3),
                # the band's height in millimetres: the pixels times the local scale
                "implied_thickness_mm": round(float(np.median(height)) * mm_per_px, 1),
            })
    return out


def contrast_metrics(rendered, room_scan, surfaces) -> list[dict]:
    """How much the top and the band differ in tone (the band must read)."""
    out = []
    for surf in surfaces:
        if surf.kind != "counter_edge":
            continue
        band = surf.alpha >= 0.5
        if not band.any():
            continue
        top_id = surf.id.rsplit("-edge", 1)[0]
        top = next((x for x in room_scan.surfaces if x.id == top_id), None)
        if top is None:
            continue
        top_mask = top.alpha >= 0.5
        gray = cv2.cvtColor(rendered, cv2.COLOR_BGR2GRAY).astype(np.float32)
        t = float(np.median(gray[top_mask])) if top_mask.any() else 0.0
        b = float(np.median(gray[band])) if band.any() else 0.0
        out.append({"edge": surf.id, "top_luma": round(t, 1), "band_luma": round(b, 1),
                    "contrast": round(abs(t - b) / max(t, 1.0), 4)})
    return out


# ---------------------------------------------------------------- the experiment


def _apply(env: dict[str, str]) -> dict[str, str | None]:
    """Set the switches for a configuration; returns what was changed."""
    saved = {}
    for name, value in env.items():
        saved[name] = os.environ.get(name)
        os.environ[name] = value
    return saved


def _restore(saved: dict[str, str | None]) -> None:
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def run(room_id: str, marble_id: str, configs: list[str], out_dir: Path) -> dict:
    room, photo, room_scan, shading = load_room(room_id)
    marble, slab = load_marble(marble_id)
    shading_key = intrinsic.shading_key(room_id)
    depth_map = load_depth(room_id, photo.shape[:2])

    counters = [s for s in room_scan.surfaces if s.kind == "countertop"]
    if not counters:
        raise SystemExit(f"the room {room_id} has no countertop")
    surfaces = []
    for top in counters:
        surfaces.append(top)
        surfaces += [s for s in room_scan.surfaces if s.id.startswith(top.id + "-edge")]

    # The plain slab (no joints): the sharpness is measured on the pattern, not
    # on the grout.
    texture = build_texture(slab, marble.width_mm, marble.height_mm, "continuous", 0.0, (200, 200, 200))
    out_dir.mkdir(parents=True, exist_ok=True)

    report = {"room": room_id, "marble": marble_id, "marble_size": [marble.width_mm, marble.height_mm],
              "slab_px": [slab.shape[1], slab.shape[0]], "surface_px_per_mm": round(slab.shape[1] / marble.width_mm, 3),
              "configs": {}}
    for name in configs:
        saved = _apply(CONFIGS[name])
        try:
            rendered = compose_countertops(photo, room_scan, surfaces, texture, marble.finish, 0.0,
                                           shading, shading_key)
            top = counters[0]
            sharp = sharpness.measure(rendered, top.alpha, top.plane, texture, shading=shading,
                                       depth=depth_map)
            report["configs"][name] = {
                "sharpness": sharp,
                "edges": edge_metrics(room_scan),
                "contrast": contrast_metrics(rendered, room_scan, surfaces),
            }
            cv2.imwrite(str(out_dir / f"{name}.jpg"), rendered, [cv2.IMWRITE_JPEG_QUALITY, 92])
        finally:
            _restore(saved)
    return report


def _table(report: dict) -> str:
    lines = []
    head = (f"{'config':<18}{'near':>8}{'mid':>8}{'far':>8}{'sample':>8}{'density':>8}"
            f"{'aniso':>7}{'residue':>9}")
    lines.append(head)
    lines.append("-" * len(head))
    for name, data in report["configs"].items():
        regions = data["sharpness"].get("regions", {})
        g = lambda k, f="ratio": regions.get(k, {}).get(f, 0)
        row = [f"{name:<18}"]
        for key in ("near", "mid", "far"):
            row.append(f"{g(key):>8.3f}")
        row.append(f"{g('far', 'sampling_keep'):>8.3f}")
        row.append(f"{g('near', 'density'):>8.2f}")
        row.append(f"{g('near', 'anisotropy'):>7.1f}")
        row.append(f"{g('near', 'residue_share'):>9.3f}")
        lines.append("".join(row))
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--room", help="the room's id")
    ap.add_argument("--marble", help="the product's id")
    ap.add_argument("--matrix", action="store_true", help="run every configuration")
    ap.add_argument("--configs", nargs="*", default=None, help="the configurations to run")
    ap.add_argument("--list-rooms", action="store_true", help="the rooms with a countertop")
    ap.add_argument("--out", type=Path, default=None, help="where the images and the report go")
    args = ap.parse_args()

    if args.list_rooms:
        for r in list_rooms():
            print(f"{r['id']}  {r['created']}  {', '.join(r['surfaces'])}")
        return
    if not args.room or not args.marble:
        ap.error("--room and --marble are needed (or --list-rooms)")

    configs = args.configs or (list(CONFIGS) if args.matrix else ["base"])
    out_dir = args.out or (storage.root() / "diag" / time.strftime("%Y%m%d-%H%M%S"))
    report = run(args.room, args.marble, configs, out_dir)
    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(_table(report))
    for name, data in report["configs"].items():
        for edge in data["edges"]:
            print(f"  {name}/{edge['edge']}: seam residual {edge['band_top_residual_px']} px, "
                  f"top boundary {edge['top_boundary_residual_px']} px, band {edge['band_height_px']} px "
                  f"({edge['implied_thickness_mm']} mm)")
        for c in data["contrast"]:
            print(f"  {name}/{c['edge']}: top/band contrast {c['contrast'] * 100:.1f} %")
    print(f"report and images in {out_dir}")


if __name__ == "__main__":
    main()
