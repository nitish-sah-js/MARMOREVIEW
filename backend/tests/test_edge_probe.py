"""The straight-edge probe (`scripts/edge_probe.py`): how far a drawn outline strays from a
line, what lies across it, and which step put the wobble there. Synthetic masks and one
ray-cast `Scene`; no model is loaded."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

from app.pipeline.depth import RoomGeometry
from app.pipeline.labels import FLOOR, OBJECT, WALL

from .synthetic import Scene

_spec = importlib.util.spec_from_file_location(
    "edge_probe", Path(__file__).resolve().parents[1] / "scripts" / "edge_probe.py")
probe = importlib.util.module_from_spec(_spec)
sys.modules["edge_probe"] = probe  # its dataclasses look their module up
_spec.loader.exec_module(probe)

H, W = 400, 600


def _below(edge_y: np.ndarray) -> np.ndarray:
    """An anti-aliased alpha of the pixels below the edge y(x) (one value per column)."""
    ys = np.arange(H, dtype=np.float64)[:, None]
    return np.clip(ys - edge_y[None, :] + 0.5, 0.0, 1.0).astype(np.float32)


def _floor_room(floor: np.ndarray, labels: np.ndarray, others: dict | None = None,
                stages: list | None = None, geo=None, planes=None) -> probe.ProbeRoom:
    surfs = {"floor": probe.Surf("floor", "floor", drawn=floor, scan=floor,
                                 stages=stages or [("straighten", floor)],
                                 plane=(planes or {}).get("floor"))}
    found = {"floor": ("floor", floor)}
    for sid, (kind, a) in (others or {}).items():
        found[sid] = (kind, a)
    total = sum(a for _, a in found.values())
    return probe.ProbeRoom("synthetic", labels, surfs, found, pregate=np.zeros((H, W), np.float32),
                           drawn_total=np.asarray(total, np.float32), geo=geo, focal=500.0)


def _main_stretch(stretches: list[dict]) -> dict:
    ok = [s for s in stretches if s["status"] == "ok"]
    assert ok, [s["status"] for s in stretches]
    return max(ok, key=lambda s: s["length"])


def test_a_straight_edge_reads_no_wobble():
    x = np.arange(W, dtype=np.float64)
    floor = _below(180.0 + 0.15 * x)  # a tilted straight edge
    labels = np.where(floor >= 0.5, FLOOR, WALL).astype(np.uint8)
    s = _main_stretch(probe.probe_surface(_floor_room(floor, labels), "floor"))
    assert s["length"] > 400
    assert s["max_dev"] < 0.3
    assert s["rms_dev"] < 0.15


@pytest.mark.parametrize("k", [2.0, 4.0, 8.0])
def test_an_edge_made_to_wobble_by_k_px_reads_about_k(k):
    x = np.arange(W, dtype=np.float64)
    floor = _below(200.0 + k * np.sin(2 * np.pi * x / 70.0))
    labels = np.where(floor >= 0.5, FLOOR, WALL).astype(np.uint8)
    s = _main_stretch(probe.probe_surface(_floor_room(floor, labels), "floor"))
    assert s["max_dev"] == pytest.approx(k, abs=max(0.6, 0.1 * k))  # the robust line reads a few % high
    assert s["rms_dev"] == pytest.approx(k / np.sqrt(2), abs=0.5)


def test_a_notch_does_not_make_the_straight_rest_of_its_stretch_wobble():
    floor = _below(np.full(W, 200.0))
    floor[200:212, 280:300] = 0.0  # a 12 px bite out of an otherwise straight edge
    labels = np.where(floor >= 0.5, FLOOR, WALL).astype(np.uint8)
    s = _main_stretch(probe.probe_surface(_floor_room(floor, labels), "floor"))
    xs = s["points"][:, 0]
    off = np.abs(s["deviation"]) > 1.0
    assert s["max_dev"] > 10
    assert not off[(xs < 260) | (xs > 320)].any()  # the straight rest reads on its line


def test_a_point_with_a_box_beside_it_reads_object():
    floor = _below(np.full(W, 200.0))
    labels = np.where(floor >= 0.5, FLOOR, WALL).astype(np.uint8)
    labels[185:200, 250:350] = OBJECT  # a box standing on the floor's far edge
    floor[185:202, 248:352] = 0.0  # the scan cut it out, with its margin
    s = _main_stretch(probe.probe_surface(_floor_room(floor, labels), "floor"))
    xs = s["points"][:, 0]
    across = s["across"]
    assert set(across[(xs > 260) & (xs < 340)]) == {"object"}


def test_a_floor_against_a_found_wall_reads_found_surface():
    floor = _below(np.full(W, 200.0))
    wall = (1.0 - floor).astype(np.float32)
    labels = np.where(floor >= 0.5, FLOOR, WALL).astype(np.uint8)
    room = _floor_room(floor, labels, {"wall-1": ("wall", wall)})
    s = _main_stretch(probe.probe_surface(room, "floor"))
    assert set(s["across"]) == {"surface"}
    assert set(s["other"]) == {"wall"}


def test_a_one_px_hairline_is_not_wobble_and_is_seen_as_one():
    floor = _below(np.full(W, 200.0))  # rows 200.. tiled
    wall = np.zeros((H, W), np.float32)
    wall[:199] = 1.0  # row 199 is bare: a hairline between the two
    labels = np.where(floor >= 0.5, FLOOR, WALL).astype(np.uint8)
    room = _floor_room(floor, labels, {"wall-1": ("wall", wall)})
    s = _main_stretch(probe.probe_surface(room, "floor"))
    assert s["max_dev"] < 0.3
    assert set(s["across"]) == {"surface"}
    assert s["hairline"].mean() > 0.95


def test_a_point_whose_depth_lies_behind_the_plane_with_no_object_is_an_opening():
    # a wall facing the camera at 1 m on the left half; through the gap on the right the
    # points lie 1 m further back, labelled wall, and no surface owns them
    stride = 4
    gy, gx = np.mgrid[0:H // stride, 0:W // stride].astype(np.float32)
    z = np.where(gx * stride < 300, 1000.0, 2000.0).astype(np.float32)
    f = 500.0
    pts = np.stack([(gx * stride - W / 2) * z / f, (gy * stride - H / 2) * z / f, z], -1).astype(np.float32)
    geo = RoomGeometry(pts, np.ones(pts.shape[:2], bool), stride, f)
    xs = np.arange(W, dtype=np.float32)[None, :]
    wall = np.clip(300.0 - xs + 0.5, 0, 1).repeat(H, 0).astype(np.float32)
    labels = np.full((H, W), WALL, np.uint8)
    surf = probe.Surf("wall-1", "wall", drawn=wall, scan=wall, stages=[("straighten", wall)],
                      plane=(np.array([0.0, 0.0, 1.0]), 1000.0))
    room = probe.ProbeRoom("synthetic", labels, {"wall-1": surf}, {"wall-1": ("wall", wall)},
                           pregate=np.zeros((H, W), np.float32), drawn_total=wall, geo=geo, focal=f)
    s = _main_stretch(probe.probe_surface(room, "wall-1"))
    assert set(s["across"]) == {"opening"}


def test_the_step_that_made_the_wobble_is_named():
    x = np.arange(W, dtype=np.float64)
    straight = _below(np.full(W, 200.0))
    wobbly = _below(200.0 + 5 * np.sin(2 * np.pi * x / 70.0))
    labels = np.where(straight >= 0.5, FLOOR, WALL).astype(np.uint8)
    # the label model's outline already wobbles; every later step keeps it
    lab = probe.probe_surface(_floor_room(wobbly, labels, stages=[
        ("label", wobbly), ("relabel", wobbly), ("planes", wobbly), ("cut", wobbly), ("gate", wobbly),
        ("straighten", wobbly)]), "floor")
    s = _main_stretch(lab)
    assert (s["step"] == "label").mean() > 0.9
    # the label model's outline is straight, the cut around objects made it wobble
    cut = probe.probe_surface(_floor_room(wobbly, labels, stages=[
        ("label", straight), ("relabel", straight), ("planes", straight), ("cut", wobbly), ("gate", wobbly),
        ("straighten", wobbly)]), "floor")
    s = _main_stretch(cut)
    assert (s["step"] == "cut").mean() > 0.9


def test_a_scene_floor_meets_its_wall_and_its_box():
    """A ray-cast room: across the floor's far edge is the wall the scan found; beside the
    box standing on the floor it is the object; its true depth says neither is an opening."""
    s = Scene(yaw_deg=0.0, wall_z=4000.0, obj=(-300.0, 300.0, 2500.0, 3100.0, 700.0))
    geo = s.geometry(stride=4)
    floor = (s.labels == FLOOR).astype(np.float32)
    wall = (s.labels == WALL).astype(np.float32)
    h, w = s.labels.shape
    floor_plane = (np.asarray(s.down, np.float64), s.cam_h)
    wall_plane = (np.asarray(s.wall_normal, np.float64), 4000.0)
    surfs = {"floor": probe.Surf("floor", "floor", drawn=floor, scan=floor, stages=[("straighten", floor)],
                                 plane=floor_plane)}
    room = probe.ProbeRoom("scene", s.labels, surfs, {"floor": ("floor", floor), "wall-1": ("wall", wall)},
                           pregate=np.zeros((h, w), np.float32), drawn_total=floor + wall, geo=geo,
                           focal=float(s.f), planes={"floor": floor_plane, "wall-1": wall_plane})
    stretches = [x for x in probe.probe_surface(room, "floor") if x["status"] == "ok"]
    across = np.concatenate([x["across"] for x in stretches])
    assert "surface" in set(across) and "object" in set(across)
    assert "opening" not in set(across)
    # the floor/wall seam is on the planes' meeting line: the scan's seam lies on it
    seam = np.concatenate([x["seam_scan_px"] for x in stretches])
    seam = seam[np.isfinite(seam)]
    assert len(seam) > 100 and np.median(seam) < 1.0
    for x in stretches:
        assert x["max_dev"] < 1.0  # every straight edge of a ray-cast room reads straight


def test_an_edge_on_its_seams_line_is_straight_even_where_the_seam_turns():
    """A floor's far edge along three walls that meet at shallow angles (a zigzag, so the
    arc test keeps it): three straight seams, each on the line where the floor's plane
    meets that wall's. One line through the stretch is several px off at the turns, but no
    sample is wobbling: each lies on its own seam's line."""
    f = 500.0
    x = np.arange(W, dtype=np.float64)
    knots = [(0.0, 280.0), (200.0, 288.0), (400.0, 280.0), (W - 1.0, 288.0)]  # below the horizon
    edge_y = np.interp(x, [k[0] for k in knots], [k[1] for k in knots])
    floor = _below(edge_y)
    labels = np.where(floor >= 0.5, FLOOR, WALL).astype(np.uint8)
    K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1.0]])

    def wall_through(x0: float, y0: float, x1: float, y1: float):
        """The upright plane whose foot on the floor (y = 1000 mm) runs under the image line."""
        rays = [np.linalg.solve(K, np.array([u, v, 1.0])) for u, v in ((x0, y0), (x1, y1))]
        foot = [r * (1000.0 / r[1]) for r in rays]
        nrm = np.cross(foot[1] - foot[0], np.array([0.0, -1.0, 0.0]))
        nrm /= np.linalg.norm(nrm)
        dist = float(nrm @ foot[0])
        return (nrm, dist) if dist > 0 else (-nrm, -dist)

    planes = {"floor": (np.array([0.0, 1.0, 0.0]), 1000.0)}
    walls = {}
    for i, ((x0, y0), (x1, y1)) in enumerate(zip(knots[:-1], knots[1:]), 1):
        cols = (x[None, :] >= x0) & ((x[None, :] < x1) | (i == len(knots) - 1))
        walls[f"wall-{i}"] = ("wall", ((1.0 - floor) * cols).astype(np.float32))
        planes[f"wall-{i}"] = wall_through(x0, y0, x1, y1)
    room = _floor_room(floor, labels, walls, planes=planes)
    room.planes = planes
    s = _main_stretch(probe.probe_surface(room, "floor"))
    assert s["max_dev"] > 2  # one line through the turns is off by a few px
    assert s["on_seam"].mean() > 0.9
    assert s["max_eff"] < 1.0  # but nothing wobbles: every sample is on its seam's line


def test_what_the_room_view_shows_is_each_surface_under_the_ones_laid_after_it():
    a = np.ones((4, 4), np.float32)
    b = np.zeros((4, 4), np.float32)
    b[:, 2:] = 1.0
    vis = probe.visible_alphas(["floor", "wall-1"], {"floor": a, "wall-1": b})
    assert np.array_equal(vis["wall-1"], b)
    assert np.array_equal(vis["floor"], 1.0 - b)  # the floor under the wall is not its edge


def test_the_surface_row_is_split_by_the_kinds_that_meet():
    x = np.arange(W, dtype=np.float64)
    floor = _below(200.0 + 5 * np.sin(2 * np.pi * x / 70.0))
    wall = (1.0 - floor).astype(np.float32)
    labels = np.where(floor >= 0.5, FLOOR, WALL).astype(np.uint8)
    records = probe.probe_surface(_floor_room(floor, labels, {"wall-1": ("wall", wall)}), "floor")
    pairs = probe._surface_pairs(records, 3.0, False)
    tab = probe._table(records, 3.0, False)
    assert set(pairs) == {"floor-wall"}
    assert pairs["floor-wall"] == pytest.approx(sum(tab["surface"].values()))
