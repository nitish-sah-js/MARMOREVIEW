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

import logging  # noqa: E402

# The app's own log lines (the timings, which model ran): the server sets this in app/main.py,
# and a script that does not import the server has to say it itself.
logging.basicConfig(level=logging.INFO)

from app import models, storage  # noqa: E402
from app.services.geometry_cache import room_geometry  # noqa: E402
from app.pipeline import countertop, depth, intrinsic, render, scan, sharpness, straighten  # noqa: E402
from app.pipeline.texture import build_texture  # noqa: E402

# The configurations of the experiment: the four candidates, one at a time, and
# the combinations that show what each is worth. Every run starts from the same
# explicit baseline, even though the application now enables the slab edge by
# default.
EXPERIMENT_BASE = {
    "MARBLE_SLAB_EDGE": "off",
    "MARBLE_GLOSS": "on",
    "MARBLE_SHADING_MODE": "full",
    "MARBLE_MIP": "aniso",
}
CONFIGS = {
    "base": {},
    "no_gloss": {"MARBLE_GLOSS": "off"},
    "flat_shading": {"MARBLE_SHADING_MODE": "flat"},
    "lowfreq_shading": {"MARBLE_SHADING_MODE": "lowfreq"},
    "aniso": {"MARBLE_MIP": "aniso"},
    "aniso_flat": {"MARBLE_MIP": "aniso", "MARBLE_SHADING_MODE": "flat"},
    "aniso_lowfreq": {"MARBLE_MIP": "aniso", "MARBLE_SHADING_MODE": "lowfreq"},
    "no_gloss_aniso": {"MARBLE_GLOSS": "off", "MARBLE_MIP": "aniso"},
    # the slab edge (the band's tone, the corner's light, the contact shadow)
    "slab_edge": {"MARBLE_SLAB_EDGE": "on"},
    "slab_edge_aniso": {"MARBLE_SLAB_EDGE": "on", "MARBLE_MIP": "aniso"},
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


def rescan(room_id: str, photo: np.ndarray) -> None:
    """Re-scan the room and save it (the cached scan is from the old code).

    The labels and the geometry are read from the cache (they do not change);
    the object outlines are redrawn with the model, as at upload.
    """
    from app.pipeline import objects

    geo = depth.RoomGeometry.load(storage.path("geometry", f"{room_id}.npz"))
    labels_path = storage.path("scans", room_id) / "labels.png"
    label_map = cv2.imdecode(np.fromfile(str(labels_path), np.uint8), cv2.IMREAD_GRAYSCALE)
    result = scan.scan_room(photo, label_map, geo, geo.focal_px, objects.get_refiner(room_id))
    scan.save_scan(room_id, result)
    print(f"re-scanned {room_id}: {', '.join(x.id for x in result.surfaces)}")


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
                        shading, shading_key, thickness_mm: float, overhang_mm: float,
                        edge_profile: str, geo=None):
    """The photo with the countertops (and their front edges) tiled, through the
    same slab renderer as the server's compose (`countertop.render_worktop`).
    Returns the image and the alphas it used."""
    from app.services import drawing

    out = photo.copy()
    lines = straighten.photo_lines(photo)
    covered = drawing.covered(room_scan.labels, photo.shape[:2])
    tiled = np.zeros(photo.shape[:2], bool)
    alphas = {}
    spec = countertop.SlabSpec(thickness_mm, overhang_mm, edge_profile)

    def draw(img, surf, alpha, gain, cov):
        alphas[surf.id] = alpha
        return render.render_surface(img, alpha, surf.plane, texture, finish, 0.0, surf.offset_mm,
                                     shading=shading, grout_mm=grout_mm, shading_key=shading_key,
                                     covered=cov, shading_gain=gain,
                                     object_is_surface=surf.kind != "counter_edge")

    ids = {s.id for s in surfaces}
    for surf in surfaces:
        if surf.kind != "countertop":
            continue
        faces = [x for x in room_scan.surfaces if x.kind == "counter_edge"
                 and countertop.top_id_of(x.id) == surf.id and x.id in ids]
        out = countertop.render_worktop(out, photo, surf, faces, spec, draw,
                                        label_map=room_scan.labels, geo=geo, lines=lines,
                                        tiled=tiled, covered=covered,
                                        not_this=lambda kind: drawing.not_this_surface(room_scan.labels, kind))
    return out, alphas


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


def _mm_per_px(plane) -> float:
    """The local scale of the plane: millimetres per image pixel.

    Measured at the quad's centre (in image pixels): the scale changes quickly
    towards the quad's edges (it is a projective map), and the quad covers only
    the middle of the surface.
    """
    H = plane.homography()
    Hinv = np.linalg.inv(H)
    cx, cy = plane.quad.mean(axis=0)

    def uv(px, py):
        q = Hinv @ np.array([px, py, 1.0])
        return q[:2] / q[2]

    u0, v0 = uv(cx, cy)
    u1, v1 = uv(cx + 1, cy)
    u2, v2 = uv(cx, cy + 1)
    return float(np.hypot(u1 - u0, v1 - v0) + np.hypot(u2 - u0, v2 - v0)) / 2.0


def _boundary_above(mask: np.ndarray, cols: np.ndarray, limit: np.ndarray) -> np.ndarray:
    """The mask's last row *above* the given row, per column.

    The top's own boundary must be looked for above the band: on an L-shaped
    worktop the top's lowest row in a column may belong to the other arm.
    """
    out = np.full(len(cols), np.nan)
    for i, c in enumerate(cols):
        rows = np.nonzero(mask[:, int(c)])[0]
        if not len(rows):
            continue
        above = rows[rows < limit[i]]
        if len(above):
            out[i] = above[-1]
    return out


def edge_metrics(room_scan, alphas: dict) -> list[dict]:
    """What the scan found at each countertop's front edge.

    The band's top edge is the seam (where the top's plane meets the front
    face's) - it should be a straight line. The top's own boundary (where the
    scan's alpha ends) is where the picture's wobble would show. The *gap*
    between the two is the strip of the old surface that shows through: it must
    be empty, or the front of the worktop is a ragged line.

    `alphas`: the alphas the render used (the band is the slab's thickness).
    """
    out = []
    tops = [s for s in room_scan.surfaces if s.kind == "countertop"]
    for top in tops:
        for edge in [s for s in room_scan.surfaces if s.id.startswith(top.id + "-edge")]:
            band = (alphas.get(edge.id, edge.alpha)) >= 0.5
            cols, first, last = _column_edges(band)
            if not len(cols):
                continue
            # the top's own boundary over the same columns (just above the band)
            top_mask = top.alpha >= 0.5
            top_rows = _boundary_above(top_mask, cols, first)
            have = np.isfinite(top_rows)
            # the gap: the band should start where the top ends
            gap = first - top_rows - 1
            gaps = gap[have]
            height = last - first + 1
            mm_per_px = _mm_per_px(edge.plane)
            out.append({
                "top": top.id,
                "edge": edge.id,
                "columns": int(len(cols)),
                "band_top_residual_px": round(_line_residual(cols.astype(float), first), 3),
                "band_bottom_residual_px": round(_line_residual(cols.astype(float), last), 3),
                "top_boundary_residual_px": round(_line_residual(cols[have].astype(float), top_rows[have]), 3),
                # a positive gap is the old surface showing through between the two
                "gap_px": round(float(np.median(gaps)), 2) if len(gaps) else 0.0,
                "gap_max_px": round(float(gaps.max()), 1) if len(gaps) else 0.0,
                "columns_with_a_gap": int((gaps > 1).sum()),
                "band_height_px": round(float(np.median(height)), 2),
                "mm_per_px": round(mm_per_px, 3),
                # the band's height in millimetres: the pixels times the local scale
                "implied_thickness_mm": round(float(np.median(height)) * mm_per_px, 1),
            })
    return out


def contrast_metrics(rendered, room_scan, surfaces, alphas: dict) -> list[dict]:
    """How much the top and the band differ in tone (the band must read)."""
    out = []
    for surf in surfaces:
        if surf.kind != "counter_edge":
            continue
        band = (alphas.get(surf.id, surf.alpha)) >= 0.5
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
    for name, value in {**EXPERIMENT_BASE, **env}.items():
        saved[name] = os.environ.get(name)
        os.environ[name] = value
    return saved


def _restore(saved: dict[str, str | None]) -> None:
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def run(room_id: str, marble_id: str, configs: list[str], out_dir: Path, do_rescan: bool = False) -> dict:
    room, photo, room_scan, shading = load_room(room_id)
    if do_rescan:
        rescan(room_id, photo)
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
        surfaces += [s for s in room_scan.surfaces if countertop.top_id_of(s.id) == top.id]

    # The plain slab (no joints): the sharpness is measured on the pattern, not
    # on the grout.
    texture = build_texture(slab, marble.width_mm, marble.height_mm, "continuous", 0.0, (200, 200, 200))
    out_dir.mkdir(parents=True, exist_ok=True)

    report = {"room": room_id, "marble": marble_id, "marble_size": [marble.width_mm, marble.height_mm],
              "slab_px": [slab.shape[1], slab.shape[0]], "surface_px_per_mm": round(slab.shape[1] / marble.width_mm, 3),
              "thickness_mm": marble.thickness_mm, "overhang_mm": marble.overhang_mm,
              "edge_profile": marble.edge_profile, "configs": {}}
    for name in configs:
        saved = _apply(CONFIGS[name])
        try:
            rendered, alphas = compose_countertops(photo, room_scan, surfaces, texture, marble.finish,
                                                   0.0, shading, shading_key, marble.thickness_mm,
                                                   marble.overhang_mm, marble.edge_profile,
                                                   geo=room_geometry(room_id))
            top = counters[0]
            sharp = sharpness.measure(rendered, top.alpha, top.plane, texture, shading=shading,
                                       depth=depth_map)
            report["configs"][name] = {
                "sharpness": sharp,
                "edges": edge_metrics(room_scan, alphas),
                "contrast": contrast_metrics(rendered, room_scan, surfaces, alphas),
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
    ap.add_argument("--rescan", action="store_true", help="re-scan the room first (the cached scan is old)")
    args = ap.parse_args()

    if args.list_rooms:
        for r in list_rooms():
            print(f"{r['id']}  {r['created']}  {', '.join(r['surfaces'])}")
        return
    if not args.room or not args.marble:
        ap.error("--room and --marble are needed (or --list-rooms)")

    configs = args.configs or (list(CONFIGS) if args.matrix else ["base"])
    out_dir = args.out or (storage.root() / "diag" / time.strftime("%Y%m%d-%H%M%S"))
    report = run(args.room, args.marble, configs, out_dir, args.rescan)
    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(_table(report))
    for name, data in report["configs"].items():
        for edge in data["edges"]:
            print(f"  {name}/{edge['edge']}: seam residual {edge['band_top_residual_px']} px, "
                  f"top boundary {edge['top_boundary_residual_px']} px, band {edge['band_height_px']} px "
                  f"({edge['implied_thickness_mm']} mm), gap {edge['gap_px']} px "
                  f"(max {edge['gap_max_px']}, {edge['columns_with_a_gap']} columns)")
        for c in data["contrast"]:
            print(f"  {name}/{c['edge']}: top/band contrast {c['contrast'] * 100:.1f} %")
    print(f"report and images in {out_dir}")


if __name__ == "__main__":
    main()
