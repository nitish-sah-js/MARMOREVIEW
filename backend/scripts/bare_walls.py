"""How much wall the scan leaves bare, and why: the census of the stored scans.

A wall-labelled pixel under no surface is photo the room view leaves as it was
(`pipeline/leftover.py`). With no argument this reads every stored scan
(`storage/scans/*/scan.json`) and lists the rooms by their bare share, each with the
reasons its pieces are bare (`leftover.REASONS`), as the scan saved them. It loads no
model and writes nothing. A scan from before the reasons were saved shows `-`; so does a room a
person changed by hand afterwards (adding, replacing or removing a surface changes which pixels
are covered, so the save clears the reasons, `api/rooms.py`).

    cd backend
    .venv/Scripts/python scripts/bare_walls.py
    .venv/Scripts/python scripts/bare_walls.py --fresh ROOM [--out ROOM.png]

`--fresh ROOM` scans that stored room again in memory with today's switches (the label model
and the stored depth points, as `scripts/benchmark.py --run` scans a room; nothing is saved)
and prints, beside the stored scan's row, its share, its reasons and, per stored wall
surface id, the share of that wall's old pixels the fresh scan tiles. `--out` writes the
photo with the bare pieces in red and each clad object's faces in a colour of its own.
Run it with nothing else on the GPU.

Everything but the scan itself is a function of `RoomScan`s, so the tests (`tests/test_benchmark.py`)
need no model.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

from app.pipeline import leftover, scan  # noqa: E402

RED = (0, 0, 255)  # BGR, the bare wall
# One per clad object, in the order the groups first appear; more objects than colours wrap.
PALETTE = ((255, 160, 0), (0, 200, 0), (0, 210, 255), (255, 0, 255), (255, 255, 0))
OVERLAY = 0.6  # how much of the photo the colour covers


# ------------------------------------------------------------------ the census

def census_row(room_id: str, room_scan: scan.RoomScan) -> dict:
    """One scan's row: its bare share, the bare pixels, and the reasons as counts (None when
    the scan has none saved). A scan that is not usable has `error` and no share."""
    row = {"room": room_id, "share": None, "bare_px": None, "reasons": None, "error": None}
    if room_scan.status != "ok" or room_scan.labels is None:
        row["error"] = f"scan {room_scan.status}"
        return row
    bare = leftover.bare_wall(room_scan.labels, room_scan.surfaces)
    row["share"] = leftover.bare_wall_share(room_scan.labels, room_scan.surfaces)
    row["bare_px"] = int(bare.sum())
    why: dict[str, int] = {}
    for p in room_scan.leftovers:
        why[p["reason"]] = why.get(p["reason"], 0) + 1
    row["reasons"] = _in_order(why) or None
    return row


def _in_order(why: dict[str, int]) -> dict[str, int]:
    """The reasons in the order `leftover.REASONS` lists them (any other after, by name)."""
    known = [r for r in leftover.REASONS if r in why]
    return {r: why[r] for r in known + sorted(r for r in why if r not in leftover.REASONS)}


def census(room_ids, load: Callable[[str], scan.RoomScan | None] = scan.load_scan) -> list[dict]:
    """A row per room, the barest first; a room whose scan is missing or cannot be read is a
    row saying so, last."""
    rows = []
    for room_id in room_ids:
        try:
            room_scan = load(room_id)
            row = census_row(room_id, room_scan) if room_scan is not None else \
                {"room": room_id, "share": None, "bare_px": None, "reasons": None, "error": "no scan"}
        except Exception as e:  # one bad scan must not stop the census
            row = {"room": room_id, "share": None, "bare_px": None, "reasons": None, "error": type(e).__name__}  # not str(e): it can carry a path
        rows.append(row)
    return sorted(rows, key=lambda r: (r["share"] is None, -(r["share"] or 0.0), r["room"]))


def reasons_text(reasons: dict[str, int] | None) -> str:
    return "-" if not reasons else ", ".join(f"{r} {n}" for r, n in reasons.items())


def table(rows: list[dict]) -> str:
    lines = [f"{'room':18s} {'bare %':>7s} {'bare px':>9s}  reasons"]
    for r in rows:
        if r["error"]:
            lines.append(f"{r['room']:18s} {'-':>7s} {'-':>9s}  unreadable: {r['error']}")
        else:
            lines.append(f"{r['room']:18s} {100 * r['share']:7.1f} {r['bare_px']:9d}  {reasons_text(r['reasons'])}")
    shares = [r["share"] for r in rows if r["share"] is not None]
    if shares:
        bare = sum(1 for s in shares if s > 0)
        lines.append(f"{len(rows)} rooms, {len(shares)} read, {bare} with bare wall, "
                     f"median {100 * float(np.median(shares)):.1f} %")
    return "\n".join(lines)


# ------------------------------------------------------------------ a fresh scan against the stored one

def retention(stored: scan.RoomScan, fresh: scan.RoomScan) -> dict[str, float]:
    """For each wall surface of the stored scan, the share of its pixels (alpha >= 0.5) that
    some surface of the fresh scan covers (alpha >= 0.5): 1.0 where nothing of the old wall
    was lost. Keyed by the stored id; the fresh scan may number its walls differently, so a
    stored wall is judged by what covers its pixels, not by a surface of the same id."""
    covered = np.zeros(stored.labels.shape if stored.labels is not None else (0, 0), bool)
    for s in fresh.surfaces:
        if s.alpha.shape == covered.shape:
            covered |= s.alpha >= 0.5
    out = {}
    for s in stored.surfaces:
        if s.kind != "wall":
            continue
        old = s.alpha >= 0.5
        out[s.id] = float((old & covered).sum() / old.sum()) if old.any() and old.shape == covered.shape else 0.0
    return out


def picture(photo: np.ndarray, room_scan: scan.RoomScan) -> np.ndarray:
    """The photo (BGR) with the bare wall in `RED` and every clad object's faces in a colour of
    its own (one per `group`), each over `OVERLAY` of the photo. The photo itself is not changed."""
    out = photo.astype(np.float32)

    def paint(mask: np.ndarray, colour) -> None:
        out[mask] = out[mask] * (1 - OVERLAY) + np.array(colour, np.float32) * OVERLAY

    groups: list[str] = []
    for s in room_scan.surfaces:
        if s.group and s.group not in groups:
            groups.append(s.group)
    for s in room_scan.surfaces:
        if s.group:
            paint(s.alpha >= 0.5, PALETTE[groups.index(s.group) % len(PALETTE)])
    paint(leftover.bare_wall(room_scan.labels, room_scan.surfaces), RED)
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


# ------------------------------------------------------------------ main

def stored_rooms() -> list[str]:
    from app import storage

    d = storage.root() / "scans"
    return sorted(p.name for p in d.iterdir() if (p / "scan.json").exists()) if d.exists() else []


def _check_suffix(out: Path) -> None:
    """Refuse an `--out` suffix `cv2.imencode` cannot write, with a sentence."""
    try:
        cv2.imencode(out.suffix or ".png", np.zeros((1, 1, 3), np.uint8))
    except cv2.error:
        raise SystemExit(f"cannot write {out.suffix!r} images: give --out a name ending in .png or .jpg") from None


def _fresh(room_id: str, out: Path | None) -> None:
    from sqlmodel import select

    from app import models, storage
    from app.services.geometry_cache import load_geometry
    import benchmark

    stored = scan.load_scan(room_id)
    if stored is None or stored.status != "ok":
        raise SystemExit(f"{room_id} has no stored scan")
    with models.session() as session:
        room = session.exec(select(models.Room).where(models.Room.id == room_id)).first()
    if room is None:
        raise SystemExit(f"no room {room_id}")
    geo = load_geometry(room_id)
    if geo is None:
        raise SystemExit(f"{room_id} has no cached depth points")
    photo = storage.load_image("rooms", room.image)
    fresh, _ = benchmark.app_scan(room_id, photo, geo)
    if fresh.status != "ok":
        raise SystemExit(f"the fresh scan of {room_id} is {fresh.status}")
    print(table([{**census_row(room_id, stored), "room": f"{room_id} stored"},
                 {**census_row(room_id, fresh), "room": f"{room_id} fresh"}]))
    print("\nshare of each stored wall's pixels the fresh scan tiles:")
    for sid, share in retention(stored, fresh).items():
        print(f"  {sid:12s} {100 * share:6.1f} %")
    print("\nthe switches: " + (", ".join(f"{k}={v}" for k, v in benchmark.switches().items()) or "none set"))
    if out is not None:
        ok, buf = cv2.imencode(out.suffix or ".png", picture(photo, fresh))
        if not ok:
            raise SystemExit(f"could not encode {out.name}")
        buf.tofile(out)
        print(f"-> {out}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--fresh", metavar="ROOM", help="scan this stored room again in memory (loads the models)")
    ap.add_argument("--out", type=Path, help="with --fresh: write the photo with the bare wall in red as this image")
    a = ap.parse_args(argv)
    if a.out and not a.fresh:
        ap.error("--out needs --fresh")
    if a.out:
        _check_suffix(a.out)  # before the scan: it loads the models
    if a.fresh:
        _fresh(a.fresh, a.out)
    else:
        print(table(census(stored_rooms())))


if __name__ == "__main__":
    main()
