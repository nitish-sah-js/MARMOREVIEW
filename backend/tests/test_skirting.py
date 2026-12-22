"""The skirting's geometry (`pipeline/skirting.py`) and the points it stands on
(`room_edges.on_plane`), on ray-cast rooms: no request, no model.

A wall's plane and its floor line come from the room's frame (`level.wall_frames`), as
the compose will get them; `on_wall` and `blocked` are built from the labels and the depth
points as the compose will build them (`room_masks`). Heights are mm on the frame's plane."""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from app.pipeline import level, room_edges, roomscale, scan, skirting
from app.pipeline.depth import RoomGeometry
from app.pipeline.labels import FLOOR, OBJECT, WALL
from app.pipeline.layout import ScanPlane
from app.services import drawing

from .synthetic import Scene

BOX = (-300.0, 300.0, 4600.0, 5000.0, 1000.0)  # 600 wide, 400 deep, 400 tall, against the back wall
LEG = (200.0, 215.0, 4700.0, 4715.0, 1250.0)  # 15 x 15 mm, 150 mm tall, 300 mm before the wall


# ---------------------------------------------------------------- the room as the compose sees it


def wall(sid: str, alpha) -> SimpleNamespace:
    return SimpleNamespace(id=sid, kind="wall", alpha=np.asarray(alpha, np.float32), group=None)


def floor_plane(s: Scene) -> ScanPlane:
    return ScanPlane("floor", "floor", np.asarray(s.down, np.float64), float(s.cam_h), s.floor)


def frames_of(s: Scene, geo: RoomGeometry, walls: list) -> tuple[dict, dict]:
    """The walls' frames ({id: (plane, origin)}) and their planes, as `geometry_cache.wall_frames`
    gives them to the compose."""
    floor = floor_plane(s)
    fits = level.wall_planes(walls, geo, floor.normal)
    return level.wall_frames(walls, geo, floor, s.image, fits), fits


def room_masks(s: Scene, geo: RoomGeometry, fits: dict, sid: str, labels: np.ndarray,
               others: list | None = None) -> tuple[np.ndarray, np.ndarray]:
    """(blocked, on_wall) for wall `sid`: blocked = the objects and worktops with the margin
    the scan cut them with, and every other surface but the floor; on_wall = its points on
    its own plane, with the floor's and the other walls' points no evidence against it."""
    shape = labels.shape
    blocked = drawing.not_this_surface(labels, "wall").copy()
    for x in others or []:
        blocked |= x.alpha >= 0.5
    fit = fits[sid]
    beside = [(np.asarray(s.down, np.float64), float(s.cam_h))]
    beside += [(p.normal, p.distance) for k, p in fits.items() if k != sid]
    on_wall = room_edges.on_plane(geo, fit.normal, fit.distance, shape,
                                  skirting.ON_WALL_TOL_FRAC * fit.distance, beside=beside)
    return blocked, on_wall


def plane_uv(plane, shape) -> tuple[np.ndarray, np.ndarray]:
    """(u, v) mm on the plane of every pixel's centre."""
    h, w = shape
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
    q = np.stack([xs, ys, np.ones_like(xs)], -1) @ np.linalg.inv(plane.homography()).T
    return q[..., 0] / q[..., 2], q[..., 1] / q[..., 2]


def mm_per_px(plane, shape) -> np.ndarray:
    """How many mm of the plane's v one pixel down spans, per pixel."""
    v = plane_uv(plane, shape)[1]
    return np.abs(np.diff(v, axis=0, append=v[-1:] + (v[-1:] - v[-2:-1])))


def top_edge(alpha: np.ndarray, x: int) -> float | None:
    """The sub-pixel row of an anti-aliased top edge in column x (the topmost covered pixel,
    less the part of it the edge leaves uncovered)."""
    rows = np.nonzero(alpha[:, x] > 1e-3)[0]
    if not len(rows):
        return None
    r = rows[0]
    return r + 0.5 - float(alpha[r, x])


def bottom_edge(alpha: np.ndarray, x: int) -> float | None:
    rows = np.nonzero(alpha[:, x] > 1e-3)[0]
    if not len(rows):
        return None
    r = rows[-1]
    return r - 0.5 + float(alpha[r, x])


def simple_room(stride: int = 4, **kw):
    """A scene with its back wall's frame and masks; the wall's alpha is the true wall."""
    s = Scene(**kw)
    geo = s.geometry(stride=stride)
    walls = [wall("wall-1", s.wall)]
    frames, fits = frames_of(s, geo, walls)
    plane, origin = frames["wall-1"]
    blocked, on_wall = room_masks(s, geo, fits, "wall-1", s.labels)
    return SimpleNamespace(s=s, geo=geo, plane=plane, floor_v=origin[1], fits=fits, frames=frames,
                           blocked=blocked, on_wall=on_wall, alpha=walls[0].alpha)


# ---------------------------------------------------------------- the synthetic skirting


def test_a_scene_without_a_skirting_is_as_it_was():
    plain, explicit = Scene(), Scene(skirting_mm=None)
    assert np.array_equal(plain.image, explicit.image)
    assert np.array_equal(plain.labels, explicit.labels)
    assert not plain.skirting.any()


@pytest.mark.parametrize("label", [WALL, FLOOR, OBJECT])
def test_a_scene_skirting_stands_at_the_wall_foot_in_green_labelled_as_asked(label):
    s = Scene(skirting_mm=80.0, skirting_label=label)
    assert s.skirting.sum() > 1000
    assert (s.labels[s.skirting] == label).all()
    g = s.image[s.skirting].astype(float).mean(0)
    assert g[1] > 140 and g[0] < 80 and g[2] < 80  # green (BGR)
    # it is the wall's foot: the wall stops 80 mm above the floor line
    r = simple_room(skirting_mm=80.0)
    v = plane_uv(r.plane, s.wall.shape)[1]
    assert abs(float(v[s.wall].max()) - (r.floor_v - 80.0)) < 2.0


# ---------------------------------------------------------------- room_edges.on_plane


def test_on_plane_without_depth_is_all_false():
    out = room_edges.on_plane(None, np.array([0.0, 0, 1]), 5000.0, (40, 60), 75.0)
    assert out.shape == (40, 60) and out.dtype == bool and not out.any()


def test_on_plane_with_no_point_on_the_plane_is_all_false():
    r = simple_room()
    out = room_edges.on_plane(r.geo, r.fits["wall-1"].normal, r.fits["wall-1"].distance + 2000.0,
                              r.s.wall.shape, 75.0)
    assert not out.any()


def test_on_plane_takes_the_wall_and_not_a_box_before_it():
    s = Scene(obj=BOX)
    geo = s.geometry(stride=4)
    fits = level.wall_planes([wall("wall-1", s.wall)], geo, np.asarray(s.down, float))
    fit = fits["wall-1"]
    on = room_edges.on_plane(geo, fit.normal, fit.distance, s.wall.shape, 75.0)
    box = s.part == Scene.OBJ
    off = np.abs(np.nan_to_num(s.points) @ fit.normal - fit.distance) > 75.0
    assert (box & off).sum() > 5000
    assert not on[box & off].any()  # every pixel of the box off the plane, its outline included
    inner = cv2.erode(s.wall.astype(np.uint8), np.ones((11, 11), np.uint8)).astype(bool)
    assert on[inner].mean() > 0.99


def test_on_plane_tolerance_is_millimetres_of_the_points():
    """A board 15 mm proud of the wall is on the wall at 20 mm and off it at 10 mm: the
    tolerance is in the points' own (the model's) millimetres, not a fraction."""
    s = Scene(skirting_mm=150.0)
    geo = s.geometry(stride=2)
    fit = level.wall_planes([wall("wall-1", s.wall)], geo, np.asarray(s.down, float))["wall-1"]
    inner = cv2.erode(s.skirting.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
    assert inner.sum() > 200
    assert room_edges.on_plane(geo, fit.normal, fit.distance, s.wall.shape, 20.0)[inner].all()
    assert not room_edges.on_plane(geo, fit.normal, fit.distance, s.wall.shape, 10.0)[inner].any()


def test_on_plane_beside_lets_the_floor_meet_the_wall():
    """Next to the floor line the grid cells hold floor points too: alone they would be
    evidence against the wall and stop it a cell short of its foot."""
    r = simple_room()
    fit = r.fits["wall-1"]
    shape = r.s.wall.shape
    v = plane_uv(r.plane, shape)[1]
    foot_rows = r.s.wall & (v > r.floor_v - 30.0)  # the wall's last 30 mm
    alone = room_edges.on_plane(r.geo, fit.normal, fit.distance, shape, 75.0)
    beside = room_edges.on_plane(r.geo, fit.normal, fit.distance, shape, 75.0,
                                 beside=[(np.asarray(r.s.down, float), r.s.cam_h)])
    assert not alone[foot_rows].all()
    assert beside[foot_rows].all()
    assert not beside[r.s.floor & (v > r.floor_v + 200.0)].any()  # the floor itself is not the wall


def test_on_plane_refuses_a_grid_that_is_not_the_photos():
    r = simple_room()
    with pytest.raises(ValueError):
        room_edges.on_plane(r.geo, r.fits["wall-1"].normal, r.fits["wall-1"].distance, (100, 100), 75.0)


# ---------------------------------------------------------------- foot and band (test 15)


def test_foot_returns_its_input_for_a_wall_that_ends_on_its_floor_line():
    r = simple_room()
    assert skirting.foot(r.alpha, r.plane, r.floor_v, r.blocked, r.on_wall) is r.alpha


def short_wall(r, mm: float) -> np.ndarray:
    """The true wall, stopping `mm` above its floor line."""
    v = plane_uv(r.plane, r.alpha.shape)[1]
    return (r.alpha * (v < r.floor_v - mm)).astype(np.float32)


def test_foot_closes_a_wall_down_to_its_floor_line():
    r = simple_room()
    alpha = short_wall(r, 120.0)
    out = skirting.foot(alpha, r.plane, r.floor_v, r.blocked, r.on_wall)
    v = plane_uv(r.plane, alpha.shape)[1]
    step = mm_per_px(r.plane, alpha.shape)
    gap = r.s.wall & (v > r.floor_v - 120.0 + step) & (v < r.floor_v - step)
    assert gap.sum() > 1000
    assert (out[gap] >= 0.5).all()
    assert not (out[v > r.floor_v + step] > alpha[v > r.floor_v + step]).any()  # ends on the line
    assert (out >= alpha).all() and out.dtype == np.float32


def test_foot_leaves_a_wall_that_stops_beyond_reach_of_its_floor_line():
    r = simple_room()
    alpha = short_wall(r, skirting.FOOT_REACH_MM + 40.0)
    assert skirting.foot(alpha, r.plane, r.floor_v, r.blocked, r.on_wall) is alpha


@pytest.mark.parametrize("cut", [0.0, 60.0, 150.0])
def test_band_is_never_more_than_foot(cut):
    r = simple_room()
    alpha = short_wall(r, cut)
    alpha[::7] *= 0.5  # soft rows: the band follows every value
    out = skirting.foot(alpha, r.plane, r.floor_v, r.blocked, r.on_wall)
    b = skirting.band(out, r.plane, r.floor_v, skirting.HEIGHT_MM)
    assert b.shape == out.shape and b.dtype == np.float32
    assert (b <= out).all()
    assert b.max() > 0.4


def test_band_stands_height_mm_above_the_floor_line_with_a_soft_top():
    r = simple_room()
    b = skirting.band(r.alpha, r.plane, r.floor_v, skirting.HEIGHT_MM)
    v = plane_uv(r.plane, b.shape)[1]
    step = mm_per_px(r.plane, b.shape)
    inside = r.s.wall & (v > r.floor_v - skirting.HEIGHT_MM + step) & (v < r.floor_v - step)
    assert (b[inside] == 1.0).all()
    assert not b[v < r.floor_v - skirting.HEIGHT_MM - step].any()
    assert not b[v > r.floor_v + step].any()
    soft = (b > 0.02) & (b < 0.98)
    assert soft.any()  # the top edge is anti-aliased
    assert np.abs(v[soft] - (r.floor_v - skirting.HEIGHT_MM)).min() < step[soft].max()


# ---------------------------------------------------------------- test 6: the room's scale


def test_a_room_at_scale_two_has_a_band_half_as_tall():
    r = simple_room()
    plane2, origin2 = roomscale.scaled_frames(r.frames, 2.0)["wall-1"]
    b1 = skirting.band(r.alpha, r.plane, r.floor_v, skirting.HEIGHT_MM)
    b2 = skirting.band(r.alpha, plane2, origin2[1], skirting.HEIGHT_MM)
    cols = np.nonzero(b1.sum(0) > 4)[0]
    assert len(cols) > 300
    h1, h2 = b1[:, cols].sum(0), b2[:, cols].sum(0)
    assert np.abs(h2 - h1 / 2).max() <= 1.0, np.abs(h2 - h1 / 2).max()


# ---------------------------------------------------------------- test 7: a box on the floor


def box_room(case: str):
    """A box standing on the floor against the back wall, labelled as `case` says; the wall's
    alpha is the scan's own (what the compose draws), cut 120 mm short of the floor line
    beside the box, so that the foot has work to do next to it."""
    if case == "leg-wall":
        s, stride, relabel = Scene(obj=LEG), 8, WALL
    else:
        s, stride, relabel = Scene(obj=BOX), 4, (OBJECT if case == "box-object" else WALL)
    labels = s.labels.copy()
    body = s.part == Scene.OBJ
    labels[body] = relabel
    geo = s.geometry(stride=stride)
    result = scan.scan_room(s.image, labels, geo, s.f)
    walls = [x for x in result.surfaces if x.kind == "wall" and not x.group]
    assert walls, case
    frames, fits = frames_of(s, geo, walls)
    sid = next(x.id for x in walls if x.id in frames and (x.alpha[s.wall] >= 0.5).mean() > 0.5)
    me = next(x for x in walls if x.id == sid)
    others = [x for x in result.surfaces if x.id != sid and x.kind != "floor"]
    blocked, on_wall = room_masks(s, geo, fits, sid, labels, others)
    plane, origin = frames[sid]
    return SimpleNamespace(s=s, body=body, alpha=me.alpha, plane=plane, floor_v=origin[1],
                           blocked=blocked, on_wall=on_wall)


@pytest.mark.parametrize("case", ["box-object", "box-wall", "leg-wall"])
def test_a_box_against_the_wall_gets_no_foot_and_no_band(case):
    b = box_room(case)
    v = plane_uv(b.plane, b.alpha.shape)[1]
    cols = np.nonzero(b.body.any(0))[0]
    beside = np.ones(b.alpha.shape[1], bool)
    beside[max(0, cols[0] - 20):cols[-1] + 21] = False  # the box's columns, and 20 px either side
    for cut in (0.0, 120.0):
        short = beside[None, :] & (v > b.floor_v - cut)
        alpha = (b.alpha * ~short).astype(np.float32) if cut else b.alpha
        out = skirting.foot(alpha, b.plane, b.floor_v, b.blocked, b.on_wall)
        added = out > alpha
        assert not added[b.body].any(), (case, cut, int(added[b.body].sum()))
        band = skirting.band(out, b.plane, b.floor_v, skirting.HEIGHT_MM)
        # on the box the band is never more than what the scan's own alpha put there
        assert (band[b.body] <= alpha[b.body]).all(), case
        if cut:
            assert added.sum() > 500  # beside the box the foot was closed


# ---------------------------------------------------------------- test 8: no depth


def test_without_depth_points_foot_returns_its_input():
    r = simple_room()
    alpha = short_wall(r, 120.0)
    on_wall = room_edges.on_plane(None, r.fits["wall-1"].normal, r.fits["wall-1"].distance, alpha.shape, 75.0)
    assert skirting.foot(alpha, r.plane, r.floor_v, r.blocked, on_wall) is alpha


def test_a_clad_box_against_the_wall_covers_the_band_behind_it(client, monkeypatch):
    """Spec test 9, with the box set against the back wall and clad (three faces): the faces
    carry no band and every pixel of them shows the wall's tile, not the floor's. No band is
    drawn behind the box at all (a foot is closed only through the wall's own depth points,
    and behind the box they are the box's), so "the faces cover the band behind" holds by
    that and by the drawing order (the faces after the band)."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s = Scene(yaw_deg=-20, obj=(700.0, 1300.0, 4200.0, 5000.0, 700.0))
    _, room = ray_room(client, monkeypatch, scene=s)
    rid = room["id"]
    r = _save_selection(client, rid, s.obj_axis >= 0, clad=True)
    assert r.status_code == 200, r.text
    block = r.json()
    faces = [x["id"] for x in block["surfaces"] if x["group"] == "box-1"]
    assert len(faces) >= 2
    plain = [x["id"] for x in block["surfaces"] if x["kind"] == "wall" and x["group"] is None]
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    drawn = spy_drawn(monkeypatch)
    img, answer = compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, faces + plain)])
    assert answer["skirting"] == "on"
    d = drawn[-1]
    assert not set(d.bands) & set(faces)
    on_faces = np.zeros(s.wall.shape, bool)
    for x in scan.load_scan(rid).surfaces:
        if x.id in faces:
            on_faces |= x.alpha > 0.99
    assert on_faces.sum() > 5000
    assert any(b.any() for b in d.bands.values())  # the back wall has its band beside the box
    assert reads(img, WALL_BGR)[on_faces].all()


# ---------------------------------------------------------------- test 10: a corner


def test_two_walls_at_a_corner_have_their_band_top_on_one_row():
    s = Scene(side_wall_x=-2500.0)
    geo = s.geometry(stride=4)
    side = s.part == Scene.SIDE
    walls = [wall("wall-1", s.wall), wall("wall-2", side)]
    frames, fits = frames_of(s, geo, walls)
    bands = {}
    for x in walls:
        plane, origin = frames[x.id]
        blocked, on_wall = room_masks(s, geo, fits, x.id, s.labels)
        f = skirting.foot(x.alpha, plane, origin[1], blocked, on_wall)
        bands[x.id] = skirting.band(f, plane, origin[1], skirting.HEIGHT_MM)
    # the corner at the band's top: the side wall meets the back wall there
    p = s.K @ (s.R @ np.array([-2500.0, s.cam_h - skirting.HEIGHT_MM, 5000.0]))
    xc = p[0] / p[2]
    assert 20 < xc < s.w - 20

    def at_corner(alpha, xs):
        tops = [(x, top_edge(alpha, x)) for x in xs]
        tops = [(x, t) for x, t in tops if t is not None]
        assert len(tops) >= 6
        k, c = np.polyfit([x for x, _ in tops], [t for _, t in tops], 1)
        return k * xc + c

    back = at_corner(bands["wall-1"], range(int(np.ceil(xc)) + 3, int(np.ceil(xc)) + 16))
    left = at_corner(bands["wall-2"], range(int(np.floor(xc)) - 15, int(np.floor(xc)) - 2))
    assert abs(back - left) <= 1.0, (back, left)
    assert abs(back - p[1] / p[2]) <= 1.0


# ---------------------------------------------------------------- test 13b: a wobbling floor


def test_band_bottom_is_straight_over_a_floor_outline_wobbling_above_the_line():
    r = simple_room()
    shape = r.alpha.shape
    v = plane_uv(r.plane, shape)[1]
    step = mm_per_px(r.plane, shape)
    above_px = (r.floor_v - v) / step  # px above the floor line
    xs = np.arange(shape[1])[None, :]
    wobble = 2.0 + 2.0 * np.sin(xs / 9.0)  # 0..4 px
    stolen = r.s.wall & (above_px < wobble)
    floor_alpha = (r.s.floor | stolen).astype(np.float32)
    labels = r.s.labels.copy()
    labels[stolen] = FLOOR
    alpha = (r.alpha * ~stolen).astype(np.float32)
    blocked = drawing.not_this_surface(labels, "wall")
    f = skirting.foot(alpha, r.plane, r.floor_v, blocked, r.on_wall)
    b = skirting.band(f, r.plane, r.floor_v, skirting.HEIGHT_MM)
    cols = [x for x in range(shape[1]) if b[:, x].sum() > 4]
    assert len(cols) > 300
    bottoms = np.array([bottom_edge(b, x) for x in cols])
    k, c = np.polyfit(cols, bottoms, 1)
    assert np.abs(bottoms - (k * np.array(cols) + c)).max() <= 1.0
    # under it the floor is closed up to the foot: no photo between the two
    fl = skirting.under(floor_alpha, f, blocked)
    for x in cols[::5]:
        y = int(round(bottoms[cols.index(x)]))
        seam = np.maximum(fl[y - 3:y + 4, x], f[y - 3:y + 4, x])
        assert (seam >= 0.5).all(), x


# ---------------------------------------------------------------- the design's own tests


def test_a_foot_behind_a_sofa_is_left_alone():
    s = Scene(obj=(-900.0, 900.0, 4200.0, 5000.0, 700.0))  # 700 mm tall, against the wall
    geo = s.geometry(stride=4)
    walls = [wall("wall-1", s.wall)]
    frames, fits = frames_of(s, geo, walls)
    plane, origin = frames["wall-1"]
    blocked, on_wall = room_masks(s, geo, fits, "wall-1", s.labels)
    v = plane_uv(plane, s.wall.shape)[1]
    alpha = (walls[0].alpha * (v < origin[1] - 60.0)).astype(np.float32)
    out = skirting.foot(alpha, plane, origin[1], blocked, on_wall)
    sofa = s.part == Scene.OBJ
    added = out > alpha
    assert added[:, ~sofa.any(0)].sum() > 500  # beside it the foot is closed
    near = cv2.dilate(sofa.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    assert not added[near].any()  # not on it, nor next to it
    # where the wall the photo shows stops on the sofa's top, its foot is hidden: left alone
    rows = np.arange(s.wall.shape[0])[:, None]
    lowest = np.where(s.wall, rows, -1).max(0)
    hidden = np.array([x for x in range(s.wall.shape[1])
                       if lowest[x] >= 0 and v[lowest[x], x] < origin[1] - 600.0])
    assert len(hidden) > 200
    assert not added[:, hidden].any()


def test_a_gap_is_never_crossed_sideways():
    """A slot 300 mm tall at the wall's foot, its pixels on the wall's plane and not blocked
    (a pipe the depth did not see), between two parts of the wall that stop 60 mm short:
    the foot closes beside it and never into it."""
    r = simple_room()
    shape = r.alpha.shape
    u, v = plane_uv(r.plane, shape)
    u0 = float(np.median(u[r.s.wall]))
    slot = (u > u0) & (u < u0 + 60.0) & (v > r.floor_v - 300.0)
    alpha = (r.alpha * (v < r.floor_v - 60.0) * ~slot).astype(np.float32)
    assert (r.on_wall & slot & r.s.wall).sum() > 100  # the depth would allow it
    out = skirting.foot(alpha, r.plane, r.floor_v, r.blocked, r.on_wall)
    du = np.abs(np.diff(u, axis=1, append=u[:, -1:] + (u[:, -1:] - u[:, -2:-1])))
    inner = slot & (u > u0 + du) & (u < u0 + 60.0 - du)
    assert not (out[inner] > 0).any(), int((out[inner] > 0).sum())
    assert (out > alpha).sum() > 500


def test_a_wall_seen_at_30_degrees_is_closed_along_its_own_uprights():
    """The wall's columns are its lines of constant u (upright on the wall), not the photo's
    columns: with the camera pitched they lean in the photo. A wall that ends at an upright
    edge (a door's jamb) and stops 150 mm short of the floor is closed down to the line up to
    that edge and not a pixel past it."""
    r = simple_room(yaw_deg=30.0)
    shape = r.alpha.shape
    u, v = plane_uv(r.plane, shape)
    # an edge where the photo's columns and the wall's uprights part most: on the right
    xs = np.nonzero(r.s.wall.any(0))[0]
    x_edge = int(xs[0] + 0.8 * (xs[-1] - xs[0]))
    rows = np.nonzero(r.s.wall[:, x_edge])[0]
    u_edge = float(u[rows[-1], x_edge])
    alpha = (r.alpha * (u < u_edge) * (v < r.floor_v - 150.0)).astype(np.float32)
    out = skirting.foot(alpha, r.plane, r.floor_v, r.blocked, r.on_wall)
    du = np.abs(np.diff(u, axis=1, append=u[:, -1:] + (u[:, -1:] - u[:, -2:-1])))
    step = mm_per_px(r.plane, shape)
    lean = np.ptp(np.nonzero((np.abs(u - u_edge) < du / 2) & r.s.wall & (v > r.floor_v - 150))[1])
    assert lean >= 2  # the upright leans in the photo over the closed strip
    added = out > alpha
    assert not (added & (u > u_edge + du)).any(), int((added & (u > u_edge + du)).sum())
    want = r.s.wall & (u < u_edge - du) & (v > r.floor_v - 150.0 + step) & (v < r.floor_v - step)
    assert want.sum() > 500
    assert (out[want] >= 0.5).all(), int((out[want] < 0.5).sum())


def test_under_reaches_under_the_feet_and_never_into_blocked():
    r = simple_room()
    shape = r.alpha.shape
    v = plane_uv(r.plane, shape)[1]
    step = mm_per_px(r.plane, shape)
    below_px = (v - r.floor_v) / step
    floor_alpha = (r.s.floor & (below_px > 3.0)).astype(np.float32)  # 3 px short of the line
    feet = r.alpha
    xs = np.nonzero(r.s.wall.any(0))[0]
    blocked = np.zeros(shape, bool)
    blocked[:, xs[0] + 100:xs[0] + 130] = True  # an object's margin across the strip
    out = skirting.under(floor_alpha, feet, blocked)
    assert np.array_equal(out[blocked], floor_alpha[blocked])
    free = ~cv2.dilate(blocked.astype(np.uint8), np.ones((1, 9), np.uint8)).astype(bool)
    cols = [x for x in xs[5:-5] if free[:, x].all() and feet[:, x].any()]
    assert len(cols) > 100
    for x in cols:
        rows = np.nonzero(feet[:, x] >= 0.5)[0]
        edge = rows[-1]  # the foot's last row
        assert (out[edge + 1:edge + 6, x] >= 0.5).all(), x  # the strip closed
        under = out[edge - level.UNDERLAP_PX + 1:edge + 1, x]
        assert (under >= 0.5).all(), x  # under the foot's edge
        assert out[edge - level.UNDERLAP_PX - 3, x] < 0.5, x  # and no farther
    assert skirting.under(floor_alpha, np.zeros(shape, np.float32), blocked) is floor_alpha


# ================================================================ the room view (phase 2)
#
# The compose (`POST /api/rooms/{id}/compose`) on ray-cast rooms with the true labels and
# points (no model). The floor's and the wall's products are two flat colours: a pixel
# "reads as" the nearer of the two in chromaticity, whatever the room's light on it.

from app import storage  # noqa: E402
from app.services import geometry_cache, scanning  # noqa: E402

from .test_api import (CLAD_BOX, _capture_renders, _layer, _save_selection,  # noqa: E402,F401
                       _scene_room, _StubEstimator, _StubLabeler, client)
from .test_compose_reference import REFERENCE_DIR, SWITCHES  # noqa: E402

FLOOR_BGR = (30, 200, 230)  # a yellow floor tile
WALL_BGR = (220, 90, 30)  # a blue wall tile


@pytest.fixture(autouse=True)
def default_switches(monkeypatch):
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)
    cv2.setRNGSeed(0)  # GrabCut draws from OpenCV's generator


def flat_marble(client, bgr, surfaces: str, **extra) -> dict:
    img = np.zeros((256, 256, 3), np.uint8)
    img[:] = bgr
    data = {"name": "Flat", "width_mm": "600", "height_mm": "600", "surfaces": surfaces, **extra}
    r = client.post("/api/marbles", files={"image": ("f.png", cv2.imencode(".png", img)[1].tobytes(), "image/png")},
                    data=data)
    assert r.status_code == 200, r.text
    return r.json()


def lay(marble, ids, **kw):
    return _layer(marble["id"], ids, grout_mm=0, **kw)


def ray_room(client, monkeypatch, stride=4, labels=None, image=None, scene=None, **kw):
    """A ray-cast room (a back wall, a side wall on the left, the floor) uploaded with its true
    labels and points; `labels` / `image` replace the scene's own."""
    from app.pipeline import depth
    from app.pipeline import labels as labels_mod

    s = scene if scene is not None else Scene(side_wall_x=-2500.0, **kw)
    lbl = s.labels if labels is None else labels
    img = s.image if image is None else image
    monkeypatch.setattr(labels_mod, "get_labeler", lambda: _StubLabeler(lbl))
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator(s.geometry(stride=stride)))
    r = client.post("/api/rooms", files={"image": ("r.png", cv2.imencode(".png", img)[1].tobytes(), "image/png")})
    assert r.status_code == 200, r.text
    room = r.json()
    assert room["scan"]["status"] == "ok"
    return s, room


def compose(client, monkeypatch, rid, layers, skirting=None) -> tuple[np.ndarray, dict]:
    saved = _capture_renders(monkeypatch)
    body = {"layers": layers}
    if skirting is not None:
        body["skirting"] = skirting
    r = client.post(f"/api/rooms/{rid}/compose", json=body)
    assert r.status_code == 200, r.text
    assert len(saved) == 1
    return saved[0], r.json()


def spy_drawn(monkeypatch) -> list:
    """Every `drawing.drawn_room` result the compose makes."""
    got, original = [], drawing.drawn_room

    def wrap(*a, **kw):
        out = original(*a, **kw)
        got.append(out)
        return out

    monkeypatch.setattr(drawing, "drawn_room", wrap)
    return got


def walls_of(room) -> list[str]:
    return [x["id"] for x in room["scan"]["surfaces"] if x["kind"] == "wall" and x["group"] is None]


def surface(rid, sid):
    return next(x for x in scan.load_scan(rid).surfaces if x.id == sid)


def wall_showing(rid, truth) -> str:
    """The id of the scanned wall that covers most of `truth`."""
    walls = [x for x in scan.load_scan(rid).surfaces if x.kind == "wall" and not x.group]
    return max(walls, key=lambda x: int(((x.alpha >= 0.5) & truth).sum())).id


def photo_of(rid) -> np.ndarray:
    return storage.load_image("rooms", scanning.find_room(rid).image)


def frame_of(rid, sid):
    rs = scan.load_scan(rid)
    frames, _ = geometry_cache.wall_frames(rid, rs, geometry_cache.room_geometry(rid), photo_of(rid))
    return frames[sid]


def reads(img, bgr) -> np.ndarray:
    """The pixels whose colour is nearer `bgr` than the other tile's, in chromaticity."""
    other = WALL_BGR if tuple(bgr) == FLOOR_BGR else FLOOR_BGR
    c = img.astype(np.float64) / np.maximum(img.astype(np.float64).sum(-1, keepdims=True), 1.0)

    def dist(col):
        k = np.asarray(col, np.float64) / sum(col)
        return np.linalg.norm(c - k, axis=-1)

    return dist(bgr) < dist(other)


def is_photo(img, photo) -> np.ndarray:
    return np.abs(img.astype(int) - photo.astype(int)).max(-1) <= 2


def at_height(rid, sid, truth, mm, half=6.0) -> np.ndarray:
    """Pixels of the true wall `truth` (away from its sides) `mm` above wall `sid`'s floor line."""
    plane, origin = frame_of(rid, sid)
    v = plane_uv(plane, truth.shape)[1]
    inner = cv2.erode(truth.astype(np.uint8), np.ones((1, 41), np.uint8)).astype(bool)
    return inner & (np.abs(origin[1] - v - mm) < half)


# ---------------------------------------------------------------- tests 1 and 14


def test_with_the_switch_off_the_room_view_is_as_it_was(client, monkeypatch):
    """Spec test 1: `MARBLE_SKIRTING` unset, the compose with `skirting` true, false and left
    out is the compose's own reference image ("kitchen", made before the skirting existed),
    and the answer says "none"; the editor's `/api/render` is the same with the switch on."""
    from .test_api import _dark_marble, _post_marble

    _, room = _scene_room(client, monkeypatch, obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0))
    block = room["scan"]
    floor = _post_marble(client, surfaces="floor").json()
    wall = _post_marble(client, surfaces="wall", width_mm="300", height_mm="600").json()
    top = _dark_marble(client, surfaces="countertop")
    tops = [x["id"] for x in block["surfaces"] if x["kind"] == "countertop"]
    layers = [_layer(floor["id"], ["floor"]), _layer(wall["id"], walls_of(room)),
              _layer(top["id"], tops, layout="continuous")]
    want = cv2.imdecode(np.fromfile(str(REFERENCE_DIR / "kitchen.png"), np.uint8), cv2.IMREAD_COLOR)
    for setting in (None, True, False):
        got, answer = compose(client, monkeypatch, room["id"], layers, setting)
        assert answer["skirting"] == "none"
        assert np.array_equal(got, want), setting

    sel = client.post(f"/api/rooms/{room['id']}/scan/surfaces/wall-1/selection").json()
    renders = []
    for switch in ("off", "on"):
        monkeypatch.setenv("MARBLE_SKIRTING", switch)
        saved = _capture_renders(monkeypatch)
        r = client.post("/api/render", json={"room_id": room["id"], "mask_id": sel["mask_id"],
                                             "marble_id": wall["id"], "quad": sel["quad"],
                                             "quad_width_mm": sel["quad_width_mm"], "surface": "wall"})
        assert r.status_code == 200, r.text
        renders.append(saved[0])
    assert np.array_equal(*renders)


@pytest.mark.parametrize("setting", [True, False])
def test_one_product_on_floor_and_wall(client, monkeypatch, setting):
    """Spec test 14."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    _, room = ray_room(client, monkeypatch)
    both = flat_marble(client, FLOOR_BGR, "floor,wall")
    _, answer = compose(client, monkeypatch, room["id"], [lay(both, ["floor"]), lay(both, walls_of(room))], setting)
    assert answer["skirting"] == ("on" if setting else "off")


# ---------------------------------------------------------------- tests 2 to 5: the table


def test_on_lays_the_floor_tile_upright_under_the_wall_tile(client, monkeypatch):
    """Spec test 2: on, floor and wall laid, `skirting` left out."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    img, answer = compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, walls_of(room))])
    assert answer["skirting"] == "on"
    back = wall_showing(rid, s.wall)
    low, high = at_height(rid, back, s.wall, 50.0), at_height(rid, back, s.wall, 150.0)
    assert low.sum() > 300 and high.sum() > 300
    assert reads(img, FLOOR_BGR)[low].mean() > 0.97
    assert reads(img, WALL_BGR)[high].mean() > 0.97


def test_off_carries_the_wall_tile_down_to_the_floor_line(client, monkeypatch):
    """Spec test 3."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    img, answer = compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, walls_of(room))], False)
    assert answer["skirting"] == "off"
    back = wall_showing(rid, s.wall)
    assert reads(img, WALL_BGR)[at_height(rid, back, s.wall, 50.0)].mean() > 0.97
    plane, origin = frame_of(rid, back)
    v = plane_uv(plane, s.wall.shape)[1]
    foot_px = cv2.erode(s.wall.astype(np.uint8), np.ones((1, 41), np.uint8)).astype(bool)
    foot_px &= (origin[1] - v > 2 * mm_per_px(plane, s.wall.shape)) & (origin[1] - v < skirting.HEIGHT_MM)
    assert foot_px.sum() > 1000
    assert not reads(img, FLOOR_BGR)[foot_px].any()


def test_only_the_floor_laid(client, monkeypatch):
    """Spec test 4: on, a band of the floor's tile with the photo above it; off, today's image."""
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    floor = flat_marble(client, FLOOR_BGR, "floor")
    layers = [lay(floor, ["floor"])]
    today, answer = compose(client, monkeypatch, rid, layers)
    assert answer["skirting"] == "none"
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    img, answer = compose(client, monkeypatch, rid, layers)
    assert answer["skirting"] == "on"
    back = wall_showing(rid, s.wall)
    assert reads(img, FLOOR_BGR)[at_height(rid, back, s.wall, 50.0)].mean() > 0.97
    assert is_photo(img, photo_of(rid))[at_height(rid, back, s.wall, 150.0)].mean() > 0.97
    off, answer = compose(client, monkeypatch, rid, layers, False)
    assert answer["skirting"] == "off"
    assert np.array_equal(off, today)


def test_only_a_wall_laid(client, monkeypatch):
    """Spec test 5: on, today's image (no floor tile to cut a skirting from); off, the wall's
    tile down to the floor line."""
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    wall = flat_marble(client, WALL_BGR, "wall")
    layers = [lay(wall, walls_of(room))]
    today, _ = compose(client, monkeypatch, rid, layers)
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    on, answer = compose(client, monkeypatch, rid, layers)
    assert answer["skirting"] == "on"
    assert np.array_equal(on, today)
    off, answer = compose(client, monkeypatch, rid, layers, False)
    assert answer["skirting"] == "off"
    back = wall_showing(rid, s.wall)
    assert reads(off, WALL_BGR)[at_height(rid, back, s.wall, 50.0)].mean() > 0.97


# ---------------------------------------------------------------- test 6: the room's scale


def test_a_measured_room_draws_its_band_in_real_millimetres(client, monkeypatch):
    """Spec test 6: at scale 2 the band is half as many pixels tall as in the same room
    unmeasured (the scale is the room's, `scaling.room_scale`)."""
    from app.services import scaling

    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    layers = [lay(floor, ["floor"]), lay(wall, walls_of(room))]
    heights = []
    for k in (1.0, 2.0):
        monkeypatch.setattr(scaling, "room_scale", lambda room, k=k: k)
        drawn = spy_drawn(monkeypatch)
        compose(client, monkeypatch, rid, layers)
        heights.append(drawn[-1].bands[wall_showing(rid, s.wall)].sum(0))
    cols = np.nonzero(heights[0] > 4)[0]
    assert len(cols) > 300
    assert np.abs(heights[1][cols] - heights[0][cols] / 2).max() <= 1.0


# ---------------------------------------------------------------- test 7: a box on the floor


@pytest.mark.parametrize("case", ["box-object", "box-wall", "leg-wall"])
def test_the_skirting_adds_nothing_on_a_box_against_the_wall(client, monkeypatch, case):
    """Spec test 7, as ruled: "zero band pixels on the box" means the skirting adds none. No
    pixel of the wall's outline on the box's body is new (against the outline the room view
    drew before, switch off), and on the body the band is never more than that outline.
    Not zero outright: before any skirting runs the scan already lays wall alpha on a box
    the label model calls wall (554 px, up to 5.7 px in, on this box) and on a leg narrower
    than the point grid (30 px): the band takes the floor's tile there instead of the
    wall's. And the image: every pixel of the body the room view left as the photo stays so."""
    if case == "leg-wall":
        s, stride, relabel = Scene(side_wall_x=-2500.0, obj=LEG), 8, WALL
    else:
        s, stride, relabel = Scene(side_wall_x=-2500.0, obj=BOX), 4, (OBJECT if case == "box-object" else WALL)
    body = s.part == Scene.OBJ
    labels = s.labels.copy()
    labels[body] = relabel
    _, room = ray_room(client, monkeypatch, stride=stride, labels=labels, scene=s)
    rid = room["id"]
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    layers = [lay(floor, ["floor"]), lay(wall, walls_of(room))]
    drawn = spy_drawn(monkeypatch)
    today_img, _ = compose(client, monkeypatch, rid, layers)
    today = drawn[-1].outlines
    photo = photo_of(rid)
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    for setting in (True, False):
        img, _ = compose(client, monkeypatch, rid, layers, setting)
        d = drawn[-1]
        for sid in walls_of(room):
            assert not (d.outlines[sid] > today[sid])[body].any(), (case, setting, sid)
            if sid in d.bands:
                assert (d.bands[sid][body] <= today[sid][body]).all(), (case, setting, sid)
        left_alone = body & is_photo(today_img, photo)
        assert is_photo(img, photo)[left_alone].all(), (case, setting)


# ---------------------------------------------------------------- test 8: no depth


def test_a_room_without_depth_points_is_drawn_as_it_was(client, monkeypatch):
    """Spec test 8."""
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    storage.path("geometry", f"{rid}.npz").unlink()
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    layers = [lay(floor, ["floor"]), lay(wall, walls_of(room))]
    today, _ = compose(client, monkeypatch, rid, layers)
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    for setting in (True, False):
        img, answer = compose(client, monkeypatch, rid, layers, setting)
        assert answer["skirting"] == "none"
        assert np.array_equal(img, today)


# ---------------------------------------------------------------- test 9: a clad box


def test_a_clad_box_has_no_band_and_covers_the_band_behind(client, monkeypatch):
    """Spec test 9: the clad box's faces carry no band, and none of their pixels shows the
    floor's tile (they are drawn after the band). This box stands 2.7 m before the wall, so
    no band runs behind it to be covered: that half is held by the drawing order only."""
    from .test_api import _box_room

    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    r = _save_selection(client, rid, s.obj_axis >= 0, clad=True)
    assert r.status_code == 200, r.text
    block = r.json()
    faces = [x["id"] for x in block["surfaces"] if x["group"] == "box-1"]
    plain = [x["id"] for x in block["surfaces"] if x["kind"] == "wall" and x["group"] is None]
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    drawn = spy_drawn(monkeypatch)
    img, answer = compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, faces + plain)])
    assert answer["skirting"] == "on"
    d = drawn[-1]
    assert not set(d.bands) & set(faces)
    assert any(b.any() for b in d.bands.values())
    on_faces = np.zeros(s.wall.shape, bool)
    for x in scan.load_scan(rid).surfaces:
        if x.id in faces:
            on_faces |= x.alpha > 0.99
    assert on_faces.sum() > 1000
    assert reads(img, WALL_BGR)[on_faces].all()  # no floor tile on a face: drawn after the band, over it


# ---------------------------------------------------------------- test 10: a corner


@pytest.mark.parametrize("laid", ["both", "back"])
def test_the_band_turns_a_corner_on_one_row(client, monkeypatch, laid):
    """Spec test 10: the band's top edge on the same row on both walls at their corner, and
    no photo in the corner's strip; again with only one of the two walls laid."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    back = wall_showing(rid, s.wall)
    side = wall_showing(rid, s.part == Scene.SIDE)
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    drawn = spy_drawn(monkeypatch)
    img, _ = compose(client, monkeypatch, rid, [lay(floor, ["floor"]),
                                                 lay(wall, [back, side] if laid == "both" else [back])])
    d = drawn[-1]
    p = s.K @ (s.R @ np.array([-2500.0, s.cam_h - skirting.HEIGHT_MM, 5000.0]))
    xc = p[0] / p[2]

    def at_corner(alpha, xs):
        tops = [(x, top_edge(alpha, x)) for x in xs]
        tops = [(x, t) for x, t in tops if t is not None]
        assert len(tops) >= 6
        k, c = np.polyfit([x for x, _ in tops], [t for _, t in tops], 1)
        return k * xc + c

    a = at_corner(d.bands[back], range(int(np.ceil(xc)) + 3, int(np.ceil(xc)) + 16))
    b = at_corner(d.bands[side], range(int(np.floor(xc)) - 15, int(np.floor(xc)) - 2))
    assert abs(a - b) <= 1.0, (a, b)
    # the corner's strip: within 4 px of the corner line, between the floor line and the band's top
    q = s.K @ (s.R @ np.array([-2500.0, s.cam_h, 5000.0]))
    y0, y1 = int(np.ceil(p[1] / p[2])) + 1, int(np.floor(q[1] / q[2])) - 1
    strip = np.zeros(s.wall.shape, bool)
    for y in range(y0, y1 + 1):
        t = (y - p[1] / p[2]) / (q[1] / q[2] - p[1] / p[2])
        x = xc + t * (q[0] / q[2] - xc)
        strip[y, int(round(x)) - 4:int(round(x)) + 5] = True
    assert strip.sum() > 20
    assert not is_photo(img, photo_of(rid))[strip].any()
    assert reads(img, FLOOR_BGR)[strip].mean() > 0.9


# ---------------------------------------------------------------- test 11: splits


def test_a_split_wall_and_a_split_floor(client, monkeypatch):
    """Spec test 11: a wall cut in two, one part "no tile". Off: that part's foot is the
    photo, the other's its own tile; on: the band runs along both. A split floor: the band
    carries the floor layer's tile, not a part's."""
    from app.pipeline import partition

    from .test_api import _vertical_split

    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    back = wall_showing(rid, s.wall)
    line = _vertical_split(surface(rid, back).alpha)
    xm = int(line[0])
    left, right = partition.key_at([line], xm - 50, line[1]), partition.key_at([line], xm + 50, line[1])
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    r = client.put(f"/api/rooms/{rid}/scan/surfaces/{back}/splits",
                   json={"lines": [line], "parts": {left: wall["id"], right: None}})
    assert r.status_code == 200, r.text
    layers = [lay(floor, ["floor"]), lay(wall, [back])]
    low = at_height(rid, back, s.wall, 50.0)
    cols = np.arange(s.wall.shape[1])[None, :]
    own, bare = low & (cols < xm - 10), low & (cols > xm + 10)
    assert own.sum() > 100 and bare.sum() > 100
    off, _ = compose(client, monkeypatch, rid, layers, False)
    assert reads(off, WALL_BGR)[own].mean() > 0.97
    assert is_photo(off, photo_of(rid))[bare].mean() > 0.97
    on, _ = compose(client, monkeypatch, rid, layers, True)
    assert reads(on, FLOOR_BGR)[own | bare].mean() > 0.97

    fl = surface(rid, "floor")
    fline = _vertical_split(fl.alpha)
    fx = int(fline[0])
    a, b = partition.key_at([fline], fx - 50, fline[1]), partition.key_at([fline], fx + 50, fline[1])
    both = flat_marble(client, WALL_BGR, "floor")  # a part of the floor in the wall's colour
    r = client.put(f"/api/rooms/{rid}/scan/surfaces/floor/splits",
                   json={"lines": [fline], "parts": {a: both["id"], b: floor["id"]}})
    assert r.status_code == 200, r.text
    on, _ = compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, [back])], True)
    assert reads(on, FLOOR_BGR)[low].mean() > 0.97


# ---------------------------------------------------------------- test 12: the band's grid


def test_the_band_is_laid_straight_from_the_frame(client, monkeypatch):
    """Spec test 12: a 600 x 600 floor product with a dark 4 mm grout, laid staggered and
    turned 45 degrees: the band is laid straight and unrotated, with the floor layer's grout,
    its grid on the frame's u and 100 mm above the floor line (its top row a joint, the next
    600 mm below it: no grout row inside the band). Checked on what the band is drawn with."""
    from app.api import compose as compose_api

    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    calls, original = [], compose_api.render_surface

    def spy(img, mask, plane, texture, finish="polished", rotation_deg=0.0, offset_mm=(0.0, 0.0), **kw):
        calls.append((mask, plane, texture, rotation_deg, offset_mm, kw))
        return original(img, mask, plane, texture, finish, rotation_deg, offset_mm, **kw)

    monkeypatch.setattr(compose_api, "render_surface", spy)
    made, make = [], compose_api.product_texture

    def texture_spy(*args):
        out = make(*args)
        made.append((args, out[0]))
        return out

    monkeypatch.setattr(compose_api, "product_texture", texture_spy)
    drawn = spy_drawn(monkeypatch)
    compose(client, monkeypatch, rid, [
        _layer(floor["id"], ["floor"], layout="staggered", rotation_deg=45, grout_mm=4, grout_color="#202020"),
        lay(wall, walls_of(room))])
    bands = drawn[-1].bands
    by_mask = [c for c in calls if any(c[0] is b for b in bands.values())]
    assert len(by_mask) == len(bands) >= 2
    floor_call = next(c for c in calls if c[3] == 45)
    for sid, b in bands.items():
        mask, plane, texture, rotation, offset, kw = next(c for c in by_mask if c[0] is b)
        frame_plane, origin = frame_of(rid, sid)
        assert rotation == 0.0
        assert offset == pytest.approx((origin[0], origin[1] - skirting.HEIGHT_MM))
        assert np.allclose(plane.quad, frame_plane.quad)
        assert kw["grout_mm"] == 4
        assert kw["reflect"] is False
        args = next(a for a, t in made if t is texture)
        assert args == (floor["id"], "straight", 4, "#202020")  # the floor layer's tile and grout, laid straight
    assert next(a for a, t in made if t is floor_call[2])[1] == "staggered"  # the floor itself as asked


# ---------------------------------------------------------------- test 13: a skirting in the photo


@pytest.mark.parametrize("label", [WALL, FLOOR, OBJECT])
def test_a_skirting_in_the_photo(client, monkeypatch, label):
    """Spec test 13: an 80 mm green skirting. Labelled wall or floor: no green pixel is left
    between the floor's tile and the wall's, on or off. Labelled object: no band on it (the
    safety rule wins: decision D10), and the answer still says "on"."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s = Scene(side_wall_x=-2500.0, skirting_mm=80.0, skirting_label=label)
    _, room = ray_room(client, monkeypatch, scene=s)
    rid = room["id"]
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    layers = [lay(floor, ["floor"]), lay(wall, walls_of(room))]
    board = cv2.erode(s.skirting.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    assert board.sum() > 2000
    for setting in (True, False):
        drawn = spy_drawn(monkeypatch)
        img, answer = compose(client, monkeypatch, rid, layers, setting)
        assert answer["skirting"] == ("on" if setting else "off")
        g = img.astype(int)
        green = (g[..., 1] > g[..., 0] + 40) & (g[..., 1] > g[..., 2] + 40)
        if label == OBJECT:
            for b in drawn[-1].bands.values():
                assert not (b[s.skirting] > 0).any()
        else:
            assert not green[board].any(), (label, setting, int(green[board].sum()))


def test_a_wall_the_floor_does_not_reach_gets_no_band(client, monkeypatch):
    """Spec test 13a: only the floor laid, and the floor (redrawn by hand) stops well short
    of the side wall, as the floor of this room stops at a doorway: no band on that wall."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    side = s.part == Scene.SIDE
    side_id = wall_showing(rid, side)
    back_id = wall_showing(rid, s.wall)
    dist = cv2.distanceTransform((~side).astype(np.uint8), cv2.DIST_L2, 3)
    r = _save_selection(client, rid, s.floor & (dist > 60), kind="floor", replaces="floor")
    assert r.status_code == 200, r.text
    floor = flat_marble(client, FLOOR_BGR, "floor")
    drawn = spy_drawn(monkeypatch)
    compose(client, monkeypatch, rid, [lay(floor, ["floor"])])
    bands = drawn[-1].bands
    assert bands[back_id].sum() > 500
    assert bands.get(side_id) is None or not bands[side_id].any()


def test_the_band_takes_the_light_of_its_wall(client, monkeypatch):
    """Spec test 13c: a wall whose light falls off towards the floor (to 0.45 at the floor
    line), with the room's decomposed shading (the default path; stored here as the true
    light): the band (lit with the wall's own pixels as its reference) is as bright as the
    wall's tile is on the same rows with the skirting off, within 10 %, row by row, and
    darker at the floor than at its top. Without the decomposed shading the fallback blurs
    the photo 900 mm within the surface's own mask, so a 100 mm band takes its own mean
    light (flat across it) where the wall's tile takes the wall's mean: not held here."""
    from app.pipeline import intrinsic

    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s = Scene(side_wall_x=-2500.0)
    up = s.cam_h - np.nan_to_num(np.einsum("ij,hwj->hwi", s.R.T, np.nan_to_num(s.points)))[..., 1]
    light = np.where(s.wall, 0.45 + 0.55 * np.clip(up / 400.0, 0, 1), 1.0).astype(np.float32)
    image = np.clip(s.image * light[..., None], 0, 255).astype(np.uint8)
    _, room = ray_room(client, monkeypatch, scene=s, image=image)
    rid = room["id"]
    intrinsic.save_shading(rid, light)
    monkeypatch.setenv("MARBLE_INTRINSIC", "auto")  # after the upload: no model is ever asked for
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    layers = [lay(floor, ["floor"]), lay(wall, walls_of(room))]
    drawn = spy_drawn(monkeypatch)
    on, _ = compose(client, monkeypatch, rid, layers, True)
    off, _ = compose(client, monkeypatch, rid, layers, False)
    back = wall_showing(rid, s.wall)
    band = (drawn[0].bands[back] > 0.99) & cv2.erode(s.wall.astype(np.uint8), np.ones((1, 41), np.uint8)).astype(bool)
    rows = [y for y in range(band.shape[0]) if band[y].sum() > 100]
    assert len(rows) >= 6
    lum_on = on.astype(float).mean(-1) / np.mean(FLOOR_BGR)  # each tile's light, as a share of its colour
    lum_off = off.astype(float).mean(-1) / np.mean(WALL_BGR)
    lit_band = np.array([lum_on[y][band[y]].mean() for y in rows])
    lit_wall = np.array([lum_off[y][band[y]].mean() for y in rows])
    assert np.abs(lit_band / lit_wall - 1).max() < 0.1, (lit_band, lit_wall)
    assert lit_band[-1] < lit_band[0]  # darker at the floor, as the wall is (the shading is blurred a little)


def test_the_band_counts_as_tiled_for_the_rim(client, monkeypatch):
    """Spec test 13d: with `MARBLE_BAND` on, the band's pixels are tiled for the rim's re-tone."""
    from app.pipeline import band as band_mod

    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    monkeypatch.setenv("MARBLE_BAND", "on")
    s, room = ray_room(client, monkeypatch, obj=BOX)
    rid = room["id"]
    seen, original = [], band_mod.retone

    def spy(out, photo, labels, tiled, codes):
        seen.append(tiled.copy())
        return original(out, photo, labels, tiled, codes)

    monkeypatch.setattr(band_mod, "retone", spy)
    floor = flat_marble(client, FLOOR_BGR, "floor")
    drawn = spy_drawn(monkeypatch)
    compose(client, monkeypatch, rid, [lay(floor, ["floor"])])
    assert seen
    for b in drawn[-1].bands.values():
        assert seen[-1][b >= 0.5].all()


# ---------------------------------------------------------------- the seam's hairline


@pytest.mark.parametrize("setting", [True, False])
def test_no_hairline_of_photo_where_floor_meets_wall(client, monkeypatch, setting):
    """The benchmark's hairline (one row less than half tiled where the drawn floor meets a
    drawn wall, 29 of 31 rooms): with the floor and a wall laid, at most 1 % of the seam's
    pixels show the photo, on and off."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    drawn = spy_drawn(monkeypatch)
    compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, walls_of(room))], setting)
    d = drawn[-1]
    back = wall_showing(rid, s.wall)
    seam = (cv2.dilate(s.wall.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
            & cv2.dilate(s.floor.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool))
    seam &= cv2.erode(s.wall.astype(np.uint8), np.ones((1, 41), np.uint8)).astype(bool) | s.floor
    seam &= cv2.dilate(cv2.erode(s.wall.astype(np.uint8), np.ones((1, 41), np.uint8)),
                       np.ones((5, 1), np.uint8)).astype(bool)
    assert seam.sum() > 200
    bare = 1.0 - d.outlines["floor"]
    bare = bare * (1.0 - d.outlines[back])
    for b in d.bands.values():
        bare = bare * (1.0 - b)
    shows = (1.0 - bare) < 0.5
    assert shows[seam].mean() <= 0.01, shows[seam].mean()


# ---------------------------------------------------------------- the benchmark reaches it


def test_the_benchmark_scores_the_outlines_the_room_view_draws(client, monkeypatch):
    """`scripts/benchmark.py`'s `drawn_alphas` passes the setting to `drawing.drawn_outlines`:
    None is today's outlines; "on" and "off" are one drawing when every surface is laid (the
    walls closed down to their floor line, the floor under them), and it is the room view's:
    the outlines the compose draws the same room with."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "benchmark_script", Path(__file__).resolve().parents[1] / "scripts" / "benchmark.py")
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)

    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    rs, photo, geo = scan.load_scan(rid), photo_of(rid), geometry_cache.room_geometry(rid)
    today = bench.drawn_alphas(rs, photo, geo)
    on, off = bench.drawn_alphas(rs, photo, geo, "on"), bench.drawn_alphas(rs, photo, geo, "off")
    assert [k for k, _ in on] == [k for k, _ in off] == [k for k, _ in today]
    for (k, a), (_, b) in zip(on, off):
        assert np.array_equal(a, b), k
    # the skirting's outlines are its own (the feet closed down to the line, the floor under
    # them), not today's (the cracks between the tiles closed, `drawing._no_new_cracks`)
    assert any(not np.array_equal(a, b) for (_, a), (_, b) in zip(on, today))

    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    drawn = spy_drawn(monkeypatch)
    compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, walls_of(room))])
    for k, v in drawn[-1].outlines.items():  # every outline the compose drew is one the benchmark scored
        assert any(a.shape == v.shape and np.abs(a - v).max() < 1e-6 for _, a in on), k


def test_the_bands_joints_meet_at_the_corner(client, monkeypatch):
    """Spec test 10, its joints: each wall's band is laid from its frame's corner, so with a
    dark 20 mm grout an upright joint stands on the corner line on both walls (the band's
    pixels beside the line, on each wall's own side, are grout-dark), and the band's own
    tile beside it is not."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    back, side = wall_showing(rid, s.wall), wall_showing(rid, s.part == Scene.SIDE)
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    drawn = spy_drawn(monkeypatch)
    img, _ = compose(client, monkeypatch, rid, [
        _layer(floor["id"], ["floor"], grout_mm=20, grout_color="#000000"), lay(wall, [back, side])])
    bands = drawn[-1].bands
    p = s.K @ (s.R @ np.array([-2500.0, s.cam_h - 50.0, 5000.0]))
    q = s.K @ (s.R @ np.array([-2500.0, s.cam_h, 5000.0]))
    (xa, ya), (xb, yb) = p[:2] / p[2], q[:2] / q[2]
    lum = img.astype(float).mean(-1)
    for sid, sign in ((back, 1), (side, -1)):
        b = bands[sid] > 0.99
        near, far = [], []
        for y in range(int(np.ceil(ya)), int(np.floor(yb)) + 1):
            xc = xa + (y - ya) / (yb - ya) * (xb - xa)
            cols = [int(round(xc + sign * d)) for d in range(1, 5)]
            near += [lum[y, x] for x in cols if b[y, x]]
            far += [lum[y, x] for x in range(int(round(xc + sign * 15)), int(round(xc + sign * 40)), sign) if b[y, x]]
        assert len(near) >= 5 and len(far) >= 20, (sid, len(near), len(far))
        assert min(near) < 0.6 * np.median(far), (sid, min(near), np.median(far))


# ================================================================ the real rooms' gate (fix round 1)


def above_band(rid, sid, truth, gap_mm=25.0):
    """Pixels of the true wall `truth` more than `gap_mm` above the band's top on wall `sid`."""
    plane, origin = frame_of(rid, sid)
    v = plane_uv(plane, truth.shape)[1]
    return truth & (origin[1] - v > skirting.HEIGHT_MM + gap_mm)


def test_a_band_never_runs_past_the_corner_onto_the_next_wall(client, monkeypatch):
    """Gate finding 1 (eb42, 804a, 8e02, 2a43: a band sticking out 45-65 px past the corner,
    sheared). At a corner `level.corner_seams` gives the wall drawn first the whole strip
    around the planes' line, and the next wall is laid over it: the first wall's foot runs
    on under the next one. Its band, cut from that foot and drawn after every wall, lay on
    the next wall, at the first wall's floor line extended past the corner. No pixel of
    either wall above its own band reads as the floor's tile, and no band pixel lies where
    a wall drawn after its own covers."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    back, side = wall_showing(rid, s.wall), wall_showing(rid, s.part == Scene.SIDE)
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    drawn = spy_drawn(monkeypatch)
    img, _ = compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, walls_of(room))])
    d = drawn[-1]
    order = list(d.outlines)
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            if a in d.bands and b in d.outlines and b.startswith("wall"):
                assert not ((d.bands[a] > 0.01) & (d.outlines[b] >= 0.99)).any(), (a, b)
    for sid, truth in ((back, s.wall), (side, s.part == Scene.SIDE)):
        high = above_band(rid, sid, truth)
        assert high.sum() > 1000
        assert not reads(img, FLOOR_BGR)[high].any(), (sid, int(reads(img, FLOOR_BGR)[high].sum()))


DARK_BGR = (40, 40, 40)  # a dark floor tile
LIGHT_BGR = (235, 235, 235)  # a light wall tile


def seam_strip(rid, sid, truth, below_px=10):
    """The pixels of the wall's inner columns from the band's top down to `below_px` under its
    floor line: where only the band and the floor may show."""
    plane, origin = frame_of(rid, sid)
    v = plane_uv(plane, truth.shape)[1]
    per_px = mm_per_px(plane, truth.shape)
    inner = cv2.erode(truth.astype(np.uint8), np.ones((1, 61), np.uint8)).astype(bool).any(0)[None, :]
    return inner & (origin[1] - v < skirting.HEIGHT_MM - 2 * per_px) & (v - origin[1] < below_px * per_px)


def brightest_allowed(img, rid, sid, truth, strip):
    """The lighter of the band's and the floor's own tone beside the strip (the median of the
    band's middle rows and of the floor 15-30 px below the floor line), and the pixels'
    luminance: nothing between them may be lighter than both."""
    lum = img.astype(float).mean(-1)
    plane, origin = frame_of(rid, sid)
    v = plane_uv(plane, truth.shape)[1]
    per_px = mm_per_px(plane, truth.shape)
    cols = strip.any(0)[None, :]
    band_mid = cols & truth & (np.abs(origin[1] - v - skirting.HEIGHT_MM / 2) < 15)
    floor_low = cols & (v - origin[1] > 15 * per_px) & (v - origin[1] < 30 * per_px)
    return max(np.median(lum[band_mid]), np.median(lum[floor_low])), lum


def test_no_wall_tile_shows_under_the_band_where_the_wall_outline_reaches_below_the_line(client, monkeypatch):
    """Gate finding 2, its strip (1f75: 8-10 px of the wall's tile under the band; 6995: 13 px).
    The band was cut at the frame's floor line; where the wall's own outline reaches below that
    line (the planes' line is a few mm off the photo's seam on real rooms: 4 to 38 mm on the
    gate's walls), the wall's tile was left between the band and the floor. Here the back wall
    is redrawn by hand (as the gate's walls were) 6 px into the floor. Nothing between the
    band's top and the floor is lighter than the band and the floor beside it: no light wall
    tile under a dark band."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    back = wall_showing(rid, s.wall)
    below = cv2.dilate(s.wall.astype(np.uint8), np.ones((13, 1), np.uint8)).astype(bool) & s.floor
    r = _save_selection(client, rid, s.wall | below, kind="wall", replaces=back)
    assert r.status_code == 200, r.text
    back = wall_showing(rid, s.wall)
    assert (surface(rid, back).alpha[below] >= 0.5).mean() > 0.9  # the hand-made wall reaches below
    floor, wall = flat_marble(client, DARK_BGR, "floor"), flat_marble(client, LIGHT_BGR, "wall")
    img, _ = compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, walls_of(room))])
    strip = seam_strip(rid, back, s.wall)
    ref, lum = brightest_allowed(img, rid, back, s.wall, strip)
    assert strip.sum() > 1000
    assert lum[strip].max() < ref + 12, (ref, lum[strip].max(), int((lum[strip] >= ref + 12).sum()))


def test_the_wall_does_not_show_through_the_bands_soft_bottom_edge(client, monkeypatch):
    """Gate finding 2, its line (every room: a 1-2 px light line between a dark band and a dark
    floor). The wall's outline and the band end on the same soft edge: drawn the wall at alpha
    c and the band over it at c, the pixel kept c(1 - c) of the wall's tile (a quarter at
    c = 0.5), and the wall's grid has a joint on that line. The wall is drawn under its band at
    (a - b) / (1 - b), so where the two share an edge the wall gives none of it."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    floor, wall = flat_marble(client, DARK_BGR, "floor"), flat_marble(client, LIGHT_BGR, "wall")
    img, _ = compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, walls_of(room))])
    back = wall_showing(rid, s.wall)
    strip = seam_strip(rid, back, s.wall, below_px=4)
    ref, lum = brightest_allowed(img, rid, back, s.wall, strip)
    assert strip.sum() > 1000
    assert lum[strip].max() < ref + 12, (ref, lum[strip].max(), int((lum[strip] >= ref + 12).sum()))


def test_a_closed_foot_ends_on_the_line_anti_aliased_on_both_sides():
    """Gate finding 6 (eb42, skirting off: a saw-tooth along the right wall's foot). `foot`
    added only the pixels whose centre is above the floor line, at their share above it (0.5
    to 1), so the pixel row whose centre lies just below the line kept 0: the edge was soft on
    one side only, a staircase. Every pixel within half a pixel of the line takes its share."""
    r = simple_room()
    alpha = short_wall(r, 120.0)
    out = skirting.foot(alpha, r.plane, r.floor_v, r.blocked, r.on_wall)
    v = plane_uv(r.plane, alpha.shape)[1]
    gy, gx = np.gradient(v)
    grad = np.hypot(gx, gy)
    want = np.clip(0.5 + (r.floor_v - v) / grad, 0.0, 1.0)
    inner = cv2.erode(r.s.wall.astype(np.uint8), np.ones((1, 41), np.uint8)).astype(bool).any(0)[None, :]
    edge = inner & (np.abs(v - r.floor_v) < grad)
    assert edge.sum() > 300
    assert np.abs(out[edge] - want[edge]).max() < 0.2, np.abs(out[edge] - want[edge]).max()


def true_height(s: Scene) -> np.ndarray:
    """Every pixel's true height above the floor, mm (nan where the ray met nothing)."""
    return s.cam_h - s.points @ np.asarray(s.down, np.float64)


class FarWallScene(Scene):
    """The back wall's depth points `far_mm` farther along their rays than the wall is, as a
    geometry model puts a wall it misjudges: the wall's fitted plane, and its floor line,
    stand off the wall's own seam with the floor in the photo."""

    far_mm = 300.0

    def geometry(self, stride: int = 4, **kw) -> RoomGeometry:
        g = super().geometry(stride=stride, **kw)
        pts = g.points.copy()
        back = self.wall[::stride, ::stride][:pts.shape[0], :pts.shape[1]] & g.valid
        n = np.linalg.norm(pts[back], axis=-1, keepdims=True)
        pts[back] = pts[back] * (n + self.far_mm) / n
        return RoomGeometry(pts, g.valid, g.stride, g.focal_px)


def test_a_wall_whose_frame_misses_its_seam_in_the_photo_gets_no_band(client, monkeypatch):
    """Gate finding 3 (6995: the far wall seen through a doorway, its band at another slope,
    12 px above where the wall meets the floor). A band is laid on the wall's frame: its floor
    line is where the wall's fitted plane meets the floor's. Where the geometry misjudged the
    wall, that line is not where the photo shows the wall meeting the floor (98 mm below it on
    6995's far wall, 61 mm above on the next), and the band floated on the wall with the
    wall's own foot below it. A wall whose frame misses its own seam by more than
    `skirting.SEAM_TOL_MM` gets no band and is drawn as before; the other walls keep theirs."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    # the scan as it was when the gate found this: with the walls' specks taken (`pieces.py`)
    # this wall's foot, which the misjudged depth leaves in dashes, does not reach the floor
    monkeypatch.setenv("MARBLE_WALL_PIECES", "off")
    s = FarWallScene(side_wall_x=-2500.0)
    _, room = ray_room(client, monkeypatch, scene=s)
    rid = room["id"]
    back, side = wall_showing(rid, s.wall), wall_showing(rid, s.part == Scene.SIDE)
    plane, origin = frame_of(rid, back)
    v = plane_uv(plane, s.wall.shape)[1]
    seam = s.wall & (true_height(s) < 15.0)
    assert abs(np.median(origin[1] - v[seam])) > 60.0  # the frame's line stands well off the seam
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    layers = [lay(floor, ["floor"]), lay(wall, walls_of(room))]
    drawn = spy_drawn(monkeypatch)
    monkeypatch.delenv("MARBLE_SKIRTING")
    compose(client, monkeypatch, rid, layers)
    today = drawn[-1].outlines
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    compose(client, monkeypatch, rid, layers, True)
    d = drawn[-1]
    assert back not in d.bands
    # ... as before: no foot. (Without the skirting the room view also closes the crack that
    # straightening opens between this wall and its neighbours' tile, `drawing._no_new_cracks`.)
    was, now = today[back] >= 0.5, d.outlines[back] >= 0.5
    assert not (now & ~was).any() and (was & ~now).sum() < 0.01 * was.sum()
    assert side in d.bands


def test_no_band_where_the_wall_does_not_rise_above_it(client, monkeypatch):
    """Gate finding 3, its doorway (8e02: a band across a French door's opening). The scan
    leaves a strip of wall a few mm tall under a door or a window that comes down nearly to
    the floor; the band took the whole strip, and ran across the opening. A skirting is the
    foot of a wall: where the wall's outline does not rise above the band's top, the column
    gets no band (and is drawn as before); beside the door the wall keeps its band."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s = Scene(side_wall_x=-2500.0)
    cols = np.zeros(s.wall.shape, bool)
    xs = np.nonzero(s.wall.any(0))[0]
    c0, c1 = xs.min() + (xs.max() - xs.min()) // 3, xs.min() + (xs.max() - xs.min()) // 2
    cols[:, c0:c1] = True
    door = s.wall & cols & (true_height(s) > 60.0)
    lbl = s.labels.copy()
    lbl[door] = OBJECT
    _, room = ray_room(client, monkeypatch, labels=lbl, scene=s)
    rid = room["id"]
    back = wall_showing(rid, s.wall & ~door)
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    drawn = spy_drawn(monkeypatch)
    compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, walls_of(room))], True)
    b = drawn[-1].bands[back]
    margin = 12
    under_door = np.zeros(b.shape, bool)
    under_door[:, c0 + margin:c1 - margin] = True
    beside = np.zeros(b.shape, bool)
    beside[:, xs.min() + 40:c0 - margin] = True
    assert (b[beside] >= 0.5).sum() > 500
    assert not (b[under_door] > 0).any(), int((b[under_door] > 0).sum())


# ================================================================ the real rooms' gate (fix round 2)

LOW_BOX = (-300.0, 300.0, 4300.0, 4600.0, 1250.0)  # 600 wide, 150 tall, 400 mm before the back wall


def test_a_low_box_before_the_wall_leaves_the_band_whole_beside_it(client, monkeypatch):
    """Round 2, the notch beside a low object: an object standing before the wall hides the
    wall's foot behind it, and the wall still stands there. Beside the box the band runs at
    its full height right up to the box on both sides, and the box gets no band and no foot."""
    s = Scene(side_wall_x=-2500.0, obj=LOW_BOX)
    body = s.part == Scene.OBJ
    labels = s.labels.copy()
    labels[body] = OBJECT
    _, room = ray_room(client, monkeypatch, labels=labels, scene=s)
    rid = room["id"]
    back = wall_showing(rid, s.wall)
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    layers = [lay(floor, ["floor"]), lay(wall, walls_of(room))]
    drawn = spy_drawn(monkeypatch)
    compose(client, monkeypatch, rid, layers)
    today = drawn[-1].outlines
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    img, _ = compose(client, monkeypatch, rid, layers, True)
    d = drawn[-1]
    cols = np.nonzero(body.any(0))[0]
    beside = np.zeros(body.shape, bool)
    beside[:, cols[0] - 40:cols[0] - 3] = True
    beside[:, cols[-1] + 4:cols[-1] + 41] = True
    for mm in (15.0, 50.0, 85.0):
        px = at_height(rid, back, s.wall, mm) & beside
        assert px.sum() > 40, mm
        assert reads(img, FLOOR_BGR)[px].mean() > 0.98, (mm, float(reads(img, FLOOR_BGR)[px].mean()))
    assert not (d.bands[back][body] > 0).any(), int((d.bands[back][body] > 0).sum())
    assert not (d.outlines[back] > today[back])[body].any()


def test_a_band_stays_where_the_depth_says_its_wall_is_though_a_later_walls_seam_took_it(client, monkeypatch):
    """Round 2, the notch of the gate's 2a43 (columns 562-598 beside the drain): the side wall's
    plane is misfitted (a narrow return, its points too few), so `level.corner_seams` puts its
    seam with the back wall 40 px into the back wall, where the two hand-made outlines overlap,
    and lays the side wall over that strip. The back wall's band was cut there (round 1: a band
    never lies where a later wall covers it) and the side wall's own band, on its own frame,
    did not reach those pixels: the wall's tile ran down to the floor. The depth says the strip
    is the back wall's (on its plane, not on the side wall's): its band stays there, drawn after
    the side wall. Nothing above either wall's band reads as the floor's tile."""
    monkeypatch.setenv("MARBLE_SKIRTING", "on")
    s, room = ray_room(client, monkeypatch)
    rid = room["id"]
    side_truth = s.part == Scene.SIDE
    side = wall_showing(rid, side_truth)
    strip = cv2.dilate(side_truth.astype(np.uint8), np.ones((1, 81), np.uint8)).astype(bool) & s.wall
    r = _save_selection(client, rid, side_truth | strip, kind="wall", replaces=side)
    assert r.status_code == 200, r.text
    back, side = wall_showing(rid, s.wall & ~strip), wall_showing(rid, side_truth)
    assert back != side
    original = level.wall_planes
    ex = s.R @ np.array([1.0, 0.0, 0.0])  # the room's x, towards the back wall's middle

    def misfitted(*a, **kw):  # the side wall's plane 600 mm into the room: its frame and its seam
        planes = dict(original(*a, **kw))
        p = planes[side]
        planes[side] = dataclasses.replace(p, distance=float(p.distance + 600.0 * (np.asarray(p.normal) @ ex)))
        return planes

    monkeypatch.setattr(level, "wall_planes", misfitted)
    geometry_cache._frames_cache.clear()
    floor, wall = flat_marble(client, FLOOR_BGR, "floor"), flat_marble(client, WALL_BGR, "wall")
    drawn = spy_drawn(monkeypatch)
    img, _ = compose(client, monkeypatch, rid, [lay(floor, ["floor"]), lay(wall, [back, side])], True)
    d = drawn[-1]
    strip_cols = strip & (cv2.erode(strip.astype(np.uint8), np.ones((1, 9), np.uint8)) > 0).any(0)[None, :]
    for mm in (20.0, 50.0, 80.0):
        px = at_height(rid, back, s.wall, mm) & strip_cols
        assert px.sum() > 20, mm
        assert (d.outlines[side][px] >= 0.99).mean() > 0.8  # the case: the side wall took the strip
        assert reads(img, FLOOR_BGR)[px].mean() > 0.95, (mm, float(reads(img, FLOOR_BGR)[px].mean()))
    # the true heights: the side wall's frame is the misfitted plane's (it gets no band)
    for name, truth in (("back", s.wall), ("side", side_truth)):
        high = truth & (true_height(s) > skirting.HEIGHT_MM + 25.0)
        assert not reads(img, FLOOR_BGR)[high].any(), (name, int(reads(img, FLOOR_BGR)[high].sum()))


def test_on_any_plane_is_the_union_of_on_plane_with_the_others_beside():
    """Round 2, time: the floor's `under` asked `on_plane` once per plane, each with all the
    others beside it; `on_any_plane` answers the union in one pass, pixel for pixel the same
    (with two walls, a box before them and a stride that does not divide the photo)."""
    s = Scene(side_wall_x=-2500.0, obj=BOX)
    for stride in (3, 4):
        geo = s.geometry(stride=stride)
        walls = [wall("wall-1", s.wall), wall("wall-2", s.part == Scene.SIDE)]
        _, fits = frames_of(s, geo, walls)
        planes = [(np.asarray(s.down, float), s.cam_h)] + [(p.normal, p.distance) for p in fits.values()]
        for tol in (20.0, 75.0):
            loop = np.zeros(s.wall.shape, bool)
            for i, (n, d) in enumerate(planes):
                loop |= room_edges.on_plane(geo, n, d, s.wall.shape, tol, beside=planes[:i] + planes[i + 1:])
            one = room_edges.on_any_plane(geo, planes, s.wall.shape, tol)
            assert loop.any() and (one == loop).all(), (stride, tol, int((one != loop).sum()))
    assert not room_edges.on_any_plane(None, planes, s.wall.shape, 75.0).any()
