"""Compare intrinsic-decomposition lighting with the license-safe fallback.

The two renders use the same room, cached scan, products, texture, and rendering
settings. The only difference is the lighting source:

- model: the Marigold IID Lighting diffuse-shading map;
- fallback: no shading map, so render.shading_map() derives lighting from the
  blurred luminance of the old surface.

    cd backend
    .venv/Scripts/python scripts/compare_intrinsic.py \
        --room fd9df8546213408d \
        --floor-marble a396c7fecb244849 \
        --wall-marble 206f0f65fce84d6c \
        --countertop-marble a0330ab1db644ed6 \
        --out storage/diag/intrinsic-ab-brick

The output directory contains the two full renders, a labelled side-by-side,
per-surface side-by-side crops, an amplified difference image, and a report.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import logging  # noqa: E402

# The app's own log lines (the timings, which model ran): the server sets this in app/main.py,
# and a script that does not import the server has to say it itself.
logging.basicConfig(level=logging.INFO)

from app import models, storage  # noqa: E402
from app.api import compose as room_view  # noqa: E402
from app import schemas  # noqa: E402
from app.pipeline import intrinsic, scan  # noqa: E402


def _products(args: argparse.Namespace) -> dict[str, str]:
    return {
        "floor": args.floor_marble,
        "wall": args.wall_marble,
        "countertop": args.countertop_marble,
    }


def _layers(room_scan: scan.RoomScan, products: dict[str, str]) -> list[schemas.ComposeLayer]:
    by_kind: dict[str, list[str]] = {}
    for surface in room_scan.surfaces:
        by_kind.setdefault(surface.kind, []).append(surface.id)
    layers: list[schemas.ComposeLayer] = []
    for kind, marble_id in products.items():
        surface_ids = by_kind.get(kind, [])
        if not surface_ids:
            continue
        if not marble_id:
            raise SystemExit(f"the room has {kind} surfaces, but no {kind} product was given")
        with models.session() as session:
            marble = session.get(models.Marble, marble_id)
        if marble is None:
            raise SystemExit(f"product {marble_id} does not exist")
        if kind not in marble.surfaces.split(","):
            raise SystemExit(f"product {marble.name!r} is not offered for {kind}")
        layers.append(schemas.ComposeLayer(
            surface_ids=surface_ids,
            marble_id=marble_id,
            layout="continuous" if kind == "countertop" else "straight",
        ))
    return layers


class _NoCookies:
    """A request without a customer session: the script composes as the admin."""
    cookies: dict = {}


def _admin():
    """The admin may use every seller's product (compose checks who is asking)."""
    from sqlmodel import select

    with models.session() as session:
        user = session.exec(select(models.User).where(models.User.role == "admin")).first()
    if user is None:
        raise SystemExit("no admin account: run scripts/create_admin.py first")
    return user


def _compose(room_id: str, layers: list[schemas.ComposeLayer], shading, shading_key) -> tuple[np.ndarray, float]:
    body = schemas.ComposeIn(layers=layers)
    started = time.perf_counter()
    with patch.object(intrinsic, "load_shading", return_value=shading), \
         patch.object(intrinsic, "shading_key", return_value=shading_key):
        result = room_view.compose(room_id, body, _NoCookies(), _admin())
    elapsed = time.perf_counter() - started
    name = Path(result["image_url"]).name
    return storage.load_image("renders", name), elapsed


def _write(path: Path, image: np.ndarray) -> None:
    params = [cv2.IMWRITE_JPEG_QUALITY, 95] if path.suffix.lower() == ".jpg" else []
    if not cv2.imwrite(str(path), image, params):
        raise RuntimeError(f"could not write {path}")


def _label(image: np.ndarray, text: str) -> np.ndarray:
    out = image.copy()
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.65, out.shape[1] / 1800)
    thickness = max(2, round(scale * 2))
    (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
    pad = max(10, round(scale * 14))
    cv2.rectangle(out, (0, 0), (out.shape[1], th + baseline + 2 * pad), (20, 20, 20), -1)
    cv2.putText(out, text, (pad, th + pad), font, scale, (245, 245, 245), thickness, cv2.LINE_AA)
    return out


def _side_by_side(left: np.ndarray, right: np.ndarray, left_text: str, right_text: str,
                  gap: int = 12) -> np.ndarray:
    return _row([left, right], [left_text, right_text], gap)


def _row(images: list[np.ndarray], texts: list[str], gap: int = 12) -> np.ndarray:
    """The images next to each other, each with its label on top."""
    labelled = [_label(im, t) for im, t in zip(images, texts)]
    h = max(im.shape[0] for im in labelled)
    w = sum(im.shape[1] for im in labelled) + gap * (len(labelled) - 1)
    out = np.full((h, w, 3), 28, np.uint8)
    x = 0
    for im in labelled:
        y = (h - im.shape[0]) // 2
        out[y:y + im.shape[0], x:x + im.shape[1]] = im
        x += im.shape[1] + gap
    return out


def _mask_for_kind(room_scan: scan.RoomScan, kind: str) -> np.ndarray:
    shape = room_scan.surfaces[0].alpha.shape if room_scan.surfaces else (0, 0)
    mask = np.zeros(shape, bool)
    for surface in room_scan.surfaces:
        if surface.kind == kind:
            mask |= surface.alpha >= 0.5
    return mask


def _crop(image: np.ndarray, mask: np.ndarray, pad: int = 24) -> np.ndarray:
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return image.copy()
    x0 = max(0, int(xs.min()) - pad)
    x1 = min(image.shape[1], int(xs.max()) + pad + 1)
    y0 = max(0, int(ys.min()) - pad)
    y1 = min(image.shape[0], int(ys.max()) + pad + 1)
    return image[y0:y1, x0:x1]


def _metrics(model: np.ndarray, fallback: np.ndarray, mask: np.ndarray) -> dict:
    if not mask.any():
        return {"pixels": 0}
    model_lab = cv2.cvtColor(model, cv2.COLOR_BGR2LAB).astype(np.float32)
    fallback_lab = cv2.cvtColor(fallback, cv2.COLOR_BGR2LAB).astype(np.float32)
    delta_l = np.abs(model_lab[..., 0] - fallback_lab[..., 0])[mask]
    delta_e = np.sqrt(np.sum((model_lab - fallback_lab) ** 2, axis=2))[mask]
    return {
        "pixels": int(mask.sum()),
        "mean_abs_luma_delta": round(float(delta_l.mean()), 3),
        "p95_abs_luma_delta": round(float(np.percentile(delta_l, 95)), 3),
        "mean_delta_e76": round(float(delta_e.mean()), 3),
        "p95_delta_e76": round(float(np.percentile(delta_e, 95)), 3),
        "pixels_delta_e_gt_3_pct": round(float((delta_e > 3).mean() * 100), 3),
        "pixels_delta_e_gt_10_pct": round(float((delta_e > 10).mean() * 100), 3),
    }


def _markdown(report: dict) -> str:
    lines = [
        "# Intrinsic model vs fallback",
        "",
        f"Room: `{report['room']}`",
        "",
        "The renders use the same cached scan, products, and settings. Only the lighting source differs.",
        "",
        "## Surface differences",
        "",
        "| Surface | Pixels | Mean abs luma | p95 abs luma | Mean DeltaE | p95 DeltaE | DeltaE > 3 | DeltaE > 10 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for kind, data in report["surfaces"].items():
        if not data.get("pixels"):
            continue
        lines.append(
            f"| {kind} | {data['pixels']} | {data['mean_abs_luma_delta']} | "
            f"{data['p95_abs_luma_delta']} | {data['mean_delta_e76']} | "
            f"{data['p95_delta_e76']} | {data['pixels_delta_e_gt_3_pct']}% | "
            f"{data['pixels_delta_e_gt_10_pct']}% |"
        )
    lines.extend([
        "",
        "## Timing",
        "",
        f"- Intrinsic model generation: {report['timing_s']['model_generation']:.2f} s",
        f"- Model compose: {report['timing_s']['model_compose']:.2f} s",
        f"- Fallback compose: {report['timing_s']['fallback_compose']:.2f} s",
        "",
        "## Interpretation",
        "",
        "- DeltaE is measured on the tiled pixels only (Lab, CIE76).",
        "- Small mean values with a few large outliers usually mean a global tone change rather than structural ghosting.",
        "- Inspect `difference.png` and the per-surface comparisons for old-pattern leakage and shadow changes.",
    ])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--room", required=True, help="room id")
    parser.add_argument("--floor-marble", help="product id for the floor")
    parser.add_argument("--wall-marble", help="product id for the walls")
    parser.add_argument("--countertop-marble", help="product id for the countertops")
    parser.add_argument("--out", type=Path, help="output directory")
    parser.add_argument("--cached-model", action="store_true",
                        help="use the cached model shading instead of regenerating it")
    args = parser.parse_args()

    with models.session() as session:
        room = session.get(models.Room, args.room)
    if room is None:
        raise SystemExit(f"room {args.room} does not exist")
    room_scan = scan.load_scan(args.room)
    if room_scan is None or room_scan.status != "ok":
        raise SystemExit(f"room {args.room} has no usable scan")

    photo = storage.load_image("rooms", room.image)
    products = _products(args)
    layers = _layers(room_scan, products)
    if not layers:
        raise SystemExit("the room has no floor, wall, or countertop surfaces")

    out_dir = args.out or (storage.root() / "diag" / f"intrinsic-ab-{time.strftime('%Y%m%d-%H%M%S')}")
    out_dir.mkdir(parents=True, exist_ok=True)

    cached_path = intrinsic.shading_path(args.room)
    cached = None
    if cached_path.exists():
        cached = np.load(cached_path).astype(np.float32)
    model_started = time.perf_counter()
    if args.cached_model:
        if cached is None:
            raise SystemExit("the room has no cached intrinsic shading")
        model_shading = cached
    else:
        decomposer = intrinsic.MarigoldDecomposer()
        model_shading = decomposer.shading(photo)
    model_generation = time.perf_counter() - model_started
    if model_shading.shape != photo.shape[:2]:
        raise SystemExit(f"model shading shape {model_shading.shape} does not match photo {photo.shape[:2]}")

    model_image, model_compose = _compose(
        args.room, layers, model_shading, ("comparison-intrinsic-model", time.time_ns()))
    fallback_image, fallback_compose = _compose(args.room, layers, None, None)

    _write(out_dir / "intrinsic_model.jpg", model_image)
    _write(out_dir / "intrinsic_fallback.jpg", fallback_image)
    side = _side_by_side(
        model_image, fallback_image,
        "MARIGOLD (the room lighting model)",
        "FALLBACK (blurred old-surface luminance; no model)")
    _write(out_dir / "side_by_side.jpg", side)

    difference = cv2.absdiff(model_image, fallback_image)
    amplified = np.clip(difference.astype(np.float32) * 8, 0, 255).astype(np.uint8)
    _write(out_dir / "difference_x8.png", amplified)

    reports: dict[str, dict] = {}
    for kind in ("floor", "wall", "countertop"):
        mask = _mask_for_kind(room_scan, kind)
        if not mask.any():
            continue
        reports[kind] = _metrics(model_image, fallback_image, mask)
        crop = _side_by_side(
            _crop(model_image, mask), _crop(fallback_image, mask),
            f"MODEL - {kind}", f"FALLBACK - {kind}")
        _write(out_dir / f"comparison_{kind}.jpg", crop)

    all_mask = np.zeros(photo.shape[:2], bool)
    for kind in reports:
        all_mask |= _mask_for_kind(room_scan, kind)
    reports["all_tiled"] = _metrics(model_image, fallback_image, all_mask)

    cache_comparison = None
    if cached is not None and not args.cached_model and cached.shape == model_shading.shape:
        delta = np.abs(cached.astype(np.float32) - model_shading.astype(np.float32))
        cache_comparison = {
            "mean_abs_delta": round(float(delta.mean()), 6),
            "p95_abs_delta": round(float(np.percentile(delta, 95)), 6),
            "max_abs_delta": round(float(delta.max()), 6),
        }

    report = {
        "room": args.room,
        "products": products,
        "model": "Marigold IID Lighting v1.1",
        "fallback": "render.shading_map (blurred old-surface luminance)",
        "same_scan": True,
        "cached_model_comparison": cache_comparison,
        "timing_s": {
            "model_generation": round(model_generation, 3),
            "model_compose": round(model_compose, 3),
            "fallback_compose": round(fallback_compose, 3),
        },
        "surfaces": reports,
    }
    (out_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (out_dir / "report.md").write_text(_markdown(report), encoding="utf-8")
    np.save(out_dir / "intrinsic_model_shading.npy", model_shading)

    print(json.dumps(report, indent=2))
    print("comparison written to", out_dir)


if __name__ == "__main__":
    main()
