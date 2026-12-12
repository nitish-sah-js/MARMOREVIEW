"""The room view's reference renders: the real compose must not change by accident.

`tests/reference/*.png` (`render_cases.py`) guard the scan and `render.py`, but they
draw each scene with a loop of their own and never call `api.compose.compose`. What only the
compose does is not in them: the walls' one frame, the room's scale, a clad object's
faces and their light, the parts of a split surface, the order surfaces are drawn in.
A change to the compose that moved a pixel there passed every reference test.

These cases go through the API (`POST /api/rooms/{id}/compose`) on ray-cast scenes with
the true labels and points (no model, no GPU), and compare the composited image, as it
was before JPEG encoding, with `tests/reference_compose/<case>.png` pixel by pixel.

Freeze them again (after a deliberate change to what the room view draws) with:

    FREEZE_COMPOSE=1 .venv/Scripts/python -m pytest -q -p no:warnings tests/test_compose_reference.py
"""
from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from .test_api import (_box_room, _capture_renders, _dark_marble, _layer, _post_marble,  # noqa: F401
                       _save_selection, _scene_room, _vertical_split, client)

REFERENCE_DIR = Path(__file__).resolve().parent / "reference_compose"
# The switches that move a pixel of the room view: the references show the defaults,
# whatever the developer's own settings file says.
SWITCHES = ("MARBLE_SLAB_EDGE", "MARBLE_GLOSS", "MARBLE_SHADING_MODE", "MARBLE_MIP",
            "MARBLE_STRAIGHTEN", "MARBLE_EDGE_REFINE", "MARBLE_BAND", "MARBLE_FLOOR_RECLAIM",
            "MARBLE_WALL_MERGE_GUARD", "MARBLE_SKIRTING", "MARBLE_BENT_WALL_MERGE", "MARBLE_WALL_TOPS",
            "MARBLE_SEAM_ENDS")


@pytest.fixture(autouse=True)
def default_switches(monkeypatch):
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)
    cv2.setRNGSeed(0)  # GrabCut draws from OpenCV's generator: the same numbers whatever ran before


def _check(name: str, got: np.ndarray) -> None:
    path = REFERENCE_DIR / f"{name}.png"
    if os.environ.get("FREEZE_COMPOSE"):
        REFERENCE_DIR.mkdir(exist_ok=True)
        ok, buf = cv2.imencode(".png", got)
        assert ok
        buf.tofile(str(path))
        pytest.skip(f"wrote {path.name}")
    # a missing image is a failure, not a skip: a guard that is not there guards nothing
    assert path.exists(), f"no reference image for {name}: run with FREEZE_COMPOSE=1"
    want = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    assert got.shape == want.shape, f"{name}: the render changed size"
    diff = np.abs(got.astype(np.int16) - want.astype(np.int16))
    if diff.max():
        moved = int((diff.max(axis=2) > 0).sum())
        pytest.fail(f"{name}: the room view differs from the reference in {moved} px (max {diff.max()}). "
                    "If the change is deliberate, freeze again with FREEZE_COMPOSE=1.")


def _compose(client, monkeypatch, rid, layers) -> np.ndarray:
    saved = _capture_renders(monkeypatch)
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": layers})
    assert r.status_code == 200, r.text
    assert len(saved) == 1
    return saved[0]


def _ids(block, kind):
    return [x["id"] for x in block["surfaces"] if x["kind"] == kind and x["group"] is None]


def test_a_kitchen_with_three_layers(client, monkeypatch):
    """The floor, every wall and the countertop (with its slab's face), each its own tile."""
    _, room = _scene_room(client, monkeypatch, obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0))
    block = room["scan"]
    floor = _post_marble(client, surfaces="floor").json()
    wall = _post_marble(client, surfaces="wall", width_mm="300", height_mm="600").json()
    top = _dark_marble(client, surfaces="countertop")
    got = _compose(client, monkeypatch, room["id"], [
        _layer(floor["id"], ["floor"]),
        _layer(wall["id"], _ids(block, "wall")),
        _layer(top["id"], _ids(block, "countertop"), layout="continuous"),
    ])
    _check("kitchen", got)


def test_a_split_wall_with_a_tile_per_part(client, monkeypatch):
    """A wall cut in two by a line: one part its own tile, the other left bare."""
    from app.pipeline import partition, scan

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    line = _vertical_split(wall.alpha)
    xm = int(line[0])
    left, right = partition.key_at([line], xm - 50, line[1]), partition.key_at([line], xm + 50, line[1])
    white = _post_marble(client, surfaces="floor,wall").json()
    black = _dark_marble(client)
    r = client.put(f"/api/rooms/{rid}/scan/surfaces/wall-1/splits",
                   json={"lines": [line], "parts": {left: black["id"], right: None}})
    assert r.status_code == 200, r.text
    got = _compose(client, monkeypatch, rid, [
        _layer(white["id"], ["floor"]),
        _layer(white["id"], _ids(room["scan"], "wall")),
    ])
    _check("split", got)


def test_a_clad_box_before_its_walls(client, monkeypatch):
    """A box tiled on every side: its faces over the wall behind, lit as one object."""
    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    r = _save_selection(client, rid, s.obj_axis >= 0, clad=True)
    assert r.status_code == 200, r.text
    block = r.json()
    faces = [x["id"] for x in block["surfaces"] if x["group"] == "box-1"]
    assert len(faces) == 3
    tile = _post_marble(client, surfaces="floor,wall").json()
    got = _compose(client, monkeypatch, rid, [
        _layer(tile["id"], ["floor"]),
        _layer(tile["id"], faces + _ids(block, "wall")),
    ])
    _check("box", got)


def test_a_room_the_customer_measured(client, monkeypatch):
    """A width typed on one wall sets the scale every surface is drawn at."""
    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/wall-1/selection")
    assert sel.status_code == 200, sel.text
    sel = sel.json()
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "wall", "mask_id": sel["mask_id"], "quad": sel["quad"],
        "quad_width_mm": sel["quad_width_mm"] * 1.5, "quad_height_mm": sel["quad_height_mm"] * 1.5,
        "replaces": "wall-1", "width_set": True})
    assert r.status_code == 200, r.text
    block = r.json()
    tile = _post_marble(client, surfaces="floor,wall,countertop").json()
    got = _compose(client, monkeypatch, rid, [
        _layer(tile["id"], ["floor"]),
        _layer(tile["id"], _ids(block, "wall")),
        _layer(tile["id"], _ids(block, "countertop")),
    ])
    _check("scale", got)
