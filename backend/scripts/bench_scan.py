"""Time the room scan and compose through the real API on a running (warm) server.

For each photo: upload it (POST /api/rooms: MoGe-2 + labels + scan + intrinsic shading), compose the
default result (floor tile on the floor, wall tile on all walls, the floor tile on
countertops), then switch the floor tile to one not rendered yet (new texture). Stage
times are read from the server's log, so start the server with its output in a file:

    cd backend
    mkdir -p storage/bench
    .venv/Scripts/python -m uvicorn app.main:app --port 8010 > storage/bench/server.log 2>&1 &
    .venv/Scripts/python scripts/bench_scan.py --log storage/bench/server.log ../samples/rooms/*.jpg

(the server runs in the background, or start it in a second terminal). The script
needs no account: it uploads its three bench tiles as a customer's own tiles.

The first photo is uploaded once more before timing (`--no-warmup` skips that), so
model loading is not counted. Results (bench.json, bench.md and every composite) go to
storage/bench/<timestamp>/.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[1]
MARBLES = BACKEND.parent / "samples" / "marbles"
BENCH_NAMES = ("bench tile A", "bench tile B", "bench tile C")

# Server log lines (api/rooms.py / services/scanning.py / scan.py / objects.py) -> stage times in seconds.
_PATTERNS = {
    "geometry": re.compile(r"geometry (\w+) via \S+ in ([\d.]+)s"),
    "label": re.compile(r"labels (\w+) via \S+ in ([\d.]+)s"),
    "scan": re.compile(r"scan: planes ([\d.]+)s \(\d+\), objects ([\d.]+)s, alphas ([\d.]+)s, quads ([\d.]+)s"),
    "shading": re.compile(r"shading (\w+) via \S+ in ([\d.]+)s"),
    "compose": re.compile(r"compose (\w+) in ([\d.]+)s"),
}
STAGES = ("geometry", "label", "planes", "objects", "alphas", "quads", "shading")


def _log_since(log: Path | None, offset: int) -> tuple[str, int]:
    if log is None or not log.exists():
        return "", offset
    data = log.read_bytes()
    return data[offset:].decode("utf-8", "replace"), len(data)


def _stage_times(text: str) -> dict[str, float]:
    out: dict[str, float] = {}
    if m := _PATTERNS["geometry"].search(text):
        out["geometry"] = float(m.group(2))
    if m := _PATTERNS["label"].search(text):
        out["label"] = float(m.group(2))
    if m := _PATTERNS["scan"].search(text):
        out.update(zip(("planes", "objects", "alphas", "quads"), map(float, m.groups())))
    if m := _PATTERNS["shading"].search(text):
        out["shading"] = float(m.group(2))
    return out


def _compose_time(text: str) -> float | None:
    m = _PATTERNS["compose"].search(text)
    return float(m.group(2)) if m else None


def _marbles(client: httpx.Client) -> list[str]:
    """Ids of the three bench tiles (allowed everywhere), uploaded on first use."""
    have = {m["name"]: m["id"] for m in client.get("/api/marbles").json()}
    ids = []
    for i, name in enumerate(BENCH_NAMES):
        if name not in have:
            img = (MARBLES / f"synthetic_marble_{i}.jpg").read_bytes()
            r = client.post("/api/marbles", files={"image": ("m.jpg", img, "image/jpeg")},
                            data={"name": name, "width_mm": "600", "height_mm": "600", "finish": "polished",
                                  "surfaces": "floor,wall,countertop"})
            r.raise_for_status()
            have[name] = r.json()["id"]
        ids.append(have[name])
    return ids


def _layers(surfaces: list[dict], floor_tile: str, wall_tile: str) -> list[dict]:
    kinds: dict[str, list[str]] = {}
    for s in surfaces:
        kinds.setdefault(s["kind"], []).append(s["id"])
    layers = []
    if "floor" in kinds:
        layers.append({"surface_ids": kinds["floor"], "marble_id": floor_tile})
    if "wall" in kinds:
        layers.append({"surface_ids": kinds["wall"], "marble_id": wall_tile})
    if "countertop" in kinds:  # the front edges come with their tops
        layers.append({"surface_ids": kinds["countertop"], "marble_id": floor_tile, "layout": "continuous"})
    return layers


def _compose(client, room_id, layers, out: Path) -> float:
    t = time.perf_counter()
    r = client.post(f"/api/rooms/{room_id}/compose", json={"layers": layers})
    r.raise_for_status()
    out.write_bytes(client.get(r.json()["image_url"]).content)
    return time.perf_counter() - t


def bench_photo(client, photo: Path, tiles: list[str], log: Path | None, out_dir: Path) -> dict:
    _, offset = _log_since(log, 0)
    t0 = time.perf_counter()
    r = client.post("/api/rooms", files={"image": (photo.name, photo.read_bytes(), "image/jpeg")})
    r.raise_for_status()
    upload = time.perf_counter() - t0
    room = r.json()
    text, offset = _log_since(log, offset)
    row = {"photo": photo.name, "room_id": room["id"], "size": f"{room['width']}x{room['height']}",
           "upload_s": round(upload, 2), "stages_s": _stage_times(text),
           "scan_status": room["scan"]["status"], "surfaces": [s["id"] for s in room["scan"]["surfaces"]]}
    layers = _layers(room["scan"]["surfaces"], tiles[0], tiles[1])
    if not layers:
        row["note"] = "no surface found: the customer gets the manual tools"
        return row
    stem = photo.stem
    first = _compose(client, room["id"], layers, out_dir / f"{stem}_first.jpg")
    text, offset = _log_since(log, offset)
    row["compose_s"] = _compose_time(text)
    row["first_result_s"] = round(time.perf_counter() - t0, 2)
    row["first_compose_request_s"] = round(first, 2)
    # Switch: the floor (or the first layer) gets a tile whose texture is not built yet.
    switched = [dict(layers[0], marble_id=tiles[2])] + layers[1:]
    row["switch_s"] = round(_compose(client, room["id"], switched, out_dir / f"{stem}_switch.jpg"), 2)
    text, offset = _log_since(log, offset)
    row["switch_compose_s"] = _compose_time(text)
    return row


def _markdown(rows: list[dict]) -> str:
    head = ["photo", "size", *STAGES, "upload", "compose", "first result", "switch", "surfaces"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        st = r["stages_s"]
        cells = [r["photo"], r["size"], *(f"{st[s]:.2f}" if s in st else "–" for s in STAGES),
                 f"{r['upload_s']:.2f}", f"{r['compose_s']:.2f}" if r.get("compose_s") is not None else "–",
                 f"{r['first_result_s']:.2f}" if "first_result_s" in r else "–",
                 f"{r['switch_s']:.2f}" if "switch_s" in r else "–", ", ".join(r["surfaces"]) or r.get("note", "")]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photos", nargs="+", type=Path)
    ap.add_argument("--base", default="http://127.0.0.1:8010")
    ap.add_argument("--log", type=Path, help="the server's log file (for per-stage times)")
    ap.add_argument("--no-warmup", action="store_true")
    args = ap.parse_args()

    out_dir = BACKEND / "storage" / "bench" / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    # The bench tiles are uploaded as a customer's own tiles (the session is a
    # cookie), so the script needs no account.
    with httpx.Client(base_url=args.base, timeout=600) as client:
        tiles = _marbles(client)
        if not args.no_warmup:
            t = time.perf_counter()
            client.post("/api/rooms", files={"image": ("w.jpg", args.photos[0].read_bytes(), "image/jpeg")})
            print(f"warm-up upload {time.perf_counter() - t:.1f}s")
        rows = []
        for photo in args.photos:
            rows.append(bench_photo(client, photo, tiles, args.log, out_dir))
            print(json.dumps(rows[-1]))
    (out_dir / "bench.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    table = _markdown(rows)
    (out_dir / "bench.md").write_text(table, encoding="utf-8")
    print(table)
    print("results in", out_dir)


if __name__ == "__main__":
    main()
