"""Room planes from labels + metric points, against ray-cast scenes with known geometry."""
from dataclasses import replace

import cv2
import numpy as np
import pytest

from app.pipeline import coverage, geometry, layout, scan
from app.pipeline.depth import RoomGeometry
from app.pipeline.labels import CEILING, COUNTERTOP, FLOOR, OBJECT, WALL, ClassHints

from .synthetic import Scene


def _angle_deg(a, b):
    return np.degrees(np.arccos(np.clip(np.dot(a, b) / np.linalg.norm(a) / np.linalg.norm(b), -1, 1)))


def _by_id(planes):
    return {p.id: p for p in planes}


def _assert_plane(plane, normal, distance, deg=3.0, rel=0.02):
    assert _angle_deg(plane.normal, normal) < deg
    assert plane.distance == pytest.approx(distance, rel=rel)


def _assert_contract(scene, planes):
    for p in planes:
        assert p.distance > 0
        assert np.linalg.norm(p.normal) == pytest.approx(1.0)
        assert p.support.shape == (scene.h, scene.w) and p.support.dtype == bool
        assert p.support.any()


def test_two_walls_and_floor():
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, rug=(-600.0, 600.0, 2600.0, 3600.0),
              obj=(-1200.0, -400.0, 4000.0, 4600.0, 600.0))
    planes = layout.fit_room_planes(s.labels, s.geometry(noise=0.004))
    by_id = _by_id(planes)
    assert set(by_id) == {"floor", "wall-1", "wall-2"}
    _assert_contract(s, planes)

    _assert_plane(by_id["floor"], s.down, s.cam_h)
    _assert_plane(by_id["wall-1"], s.R @ [-1, 0, 0], 2000.0)  # left wall
    _assert_plane(by_id["wall-2"], s.R @ [0, 0, 1], 5000.0)  # back wall
    xs = np.nonzero(by_id["wall-1"].support)[1].mean(), np.nonzero(by_id["wall-2"].support)[1].mean()
    assert xs[0] < xs[1]

    # Supports only contain pixels of their own class: the rug and the box stay out.
    assert not (by_id["floor"].support & (s.labels != FLOOR)).any()
    assert (s.labels == OBJECT).sum() > 0
    walls = by_id["wall-1"].support | by_id["wall-2"].support
    assert not (walls & (s.labels != WALL)).any()
    assert not (by_id["wall-1"].support & by_id["wall-2"].support).any()


def test_single_wall_room():
    s = Scene()
    planes = layout.fit_room_planes(s.labels, s.geometry(noise=0.004))
    by_id = _by_id(planes)
    assert set(by_id) == {"floor", "wall-1"}
    _assert_contract(s, planes)
    _assert_plane(by_id["floor"], s.down, s.cam_h)
    _assert_plane(by_id["wall-1"], s.wall_normal, 5000.0)
    assert by_id["wall-1"].kind == "wall" and by_id["floor"].kind == "floor"


def test_countertop_top_and_edge():
    s = Scene(pitch_deg=25, yaw_deg=10, counter=(-1500.0, 1500.0, 1800.0, 2600.0, 500.0))
    planes = layout.fit_room_planes(s.labels, s.geometry(noise=0.004))
    by_id = _by_id(planes)
    assert {"floor", "counter-1", "counter-1-edge"} <= set(by_id)
    _assert_contract(s, planes)

    top, edge, floor = by_id["counter-1"], by_id["counter-1-edge"], by_id["floor"]
    assert top.kind == "countertop" and edge.kind == "counter_edge"
    assert _angle_deg(top.normal, s.down) < 3.0
    height = floor.distance - top.distance
    assert height == pytest.approx(s.cam_h - 500.0, rel=0.03)
    assert abs(90.0 - _angle_deg(edge.normal, s.down)) < 5.0
    # The top's support is the pixels the labeller gave it: exact.
    assert not (top.support & (s.labels != COUNTERTOP)).any()
    # The band is the slab's thickness measured on the *fitted* planes, so a pixel
    # or two can land on the cabinet where the fit is off (0.04 % of the band in
    # the scene with 0.4 % depth noise). It must not spill onto the furniture.
    spill = (edge.support & (s.labels != COUNTERTOP)).sum()
    assert spill <= 0.005 * edge.support.sum()


def test_a_worktop_the_labeller_called_an_object_is_found_in_the_room():
    """The countertops cannot come from the labeller alone.

    OneFormer calls a concrete worktop on open shelving a "shelf" (its mean
    probability in that band is 1.9, against 0.07 for "counter"), so a worktop
    that the labeller did not name is looked for in the room: the object pixels'
    heights above the floor, and a horizontal plane per peak.
    """
    s = Scene(pitch_deg=25, yaw_deg=10, counter=(-1500.0, 1500.0, 1800.0, 2600.0, 500.0))
    labels = s.labels.copy()
    labels[labels == COUNTERTOP] = OBJECT  # the labeller saw a "shelf", not a counter
    assert (labels == OBJECT).sum() > 0

    planes = layout.fit_room_planes(labels, s.geometry(noise=0.004))
    by_id = _by_id(planes)
    assert "counter-1" in by_id
    top, floor = by_id["counter-1"], by_id["floor"]
    assert top.kind == "countertop"
    # the worktop's own height (900 mm above the floor), and it covers its top
    height = floor.distance - top.distance
    assert height == pytest.approx(s.cam_h - 500.0, rel=0.05)
    on_top = s.part == Scene.C_TOP
    assert top.support[on_top].mean() > 0.9


def test_a_table_at_counter_height_is_not_a_worktop():
    """A free-standing box is a horizontal surface at counter height too, but it
    is not a worktop: it is too small (a worktop covers a good part of the
    picture)."""
    s = Scene(obj=(-1200.0, -400.0, 4000.0, 4600.0, 600.0))  # its top is 800 mm up
    planes = layout.fit_room_planes(s.labels, s.geometry(noise=0.004))
    assert [p.id for p in planes if p.kind == "countertop"] == []


def test_a_shelf_under_a_worktop_is_not_a_second_worktop():
    """The candidates that stack are one unit: the worktop is the higher one (its
    slab is on top, the shelf is inside the cabinet below it)."""
    s = Scene(pitch_deg=25, yaw_deg=10, counter=(-1500.0, 1500.0, 1800.0, 2600.0, 500.0),
              obj=(-600.0, 400.0, 900.0, 1700.0, 700.0))  # a shelf in front, 700 mm up
    geo = s.geometry(noise=0.004)
    labels = s.labels.copy()
    labels[labels == COUNTERTOP] = OBJECT  # only the worktop is missed by the labeller
    planes = layout.fit_room_planes(labels, geo)
    counters = [p for p in planes if p.kind == "countertop"]
    assert len(counters) == 1
    floor = _by_id(planes)["floor"]
    assert floor.distance - counters[0].distance == pytest.approx(s.cam_h - 500.0, rel=0.05)


def test_countertop_edge_is_a_slab_not_the_cabinet():
    """The edge of a countertop is its 40 mm slab, not the cabinet below it.

    Fitted to the cabinet, the "edge" is 700 mm of furniture and the counter
    renders as a thick slab sticking out over the cabinet.
    """
    s = Scene(pitch_deg=25, yaw_deg=10, counter=(-1500.0, 1500.0, 1800.0, 2600.0, 500.0))
    geo = s.geometry(noise=0.004)
    planes = layout.fit_room_planes(s.labels, geo)
    by_id = _by_id(planes)
    assert "counter-1-edge" in by_id
    top, edge, floor = by_id["counter-1"], by_id["counter-1-edge"], by_id["floor"]
    # The edge is the slab's front (z0 = 1800). The cabinet's front is 30 mm behind it
    # (the overhang) and its whole face is 700 mm of furniture.
    assert edge.distance == pytest.approx(1800.0, abs=15.0)
    assert floor.distance - top.distance == pytest.approx(s.cam_h - 500.0, rel=0.03)
    # the cabinet below is furniture: it is not part of the counter
    assert (by_id["counter-1"].support & (s.labels == OBJECT)).sum() == 0


def test_a_worktop_split_by_an_object_is_one_surface():
    """A sink or a tall bottle in the middle of a worktop cuts the labeller's region
    into two pieces. They are one plane, so they are one surface: as two, each gets
    its own tile grid and the pattern jumps where they meet."""
    s = Scene(pitch_deg=25, yaw_deg=10, counter=(-1500.0, 1500.0, 1800.0, 2600.0, 500.0),
              obj=(-200.0, 200.0, 1750.0, 2650.0, 450.0))
    geo = s.geometry(noise=0.004)
    # the object cuts the countertop's region in two
    region = s.labels == COUNTERTOP
    count, _ = cv2.connectedComponents(region.astype(np.uint8))
    assert count == 3  # the worktop's two pieces (the background counts as one)

    planes = layout.fit_room_planes(s.labels, geo)
    counters = [p for p in planes if p.kind == "countertop"]
    assert [p.id for p in counters] == ["counter-1"]
    # the surface covers the worktop's top on both sides of the object
    top = s.part == Scene.C_TOP
    assert counters[0].support[top].mean() > 0.9


def test_ceiling_found():
    s = Scene(pitch_deg=0, yaw_deg=10, ceiling_y=-1300.0)
    planes = layout.fit_room_planes(s.labels, s.geometry(noise=0.004))
    by_id = _by_id(planes)
    assert "ceiling" in by_id
    _assert_contract(s, planes)
    _assert_plane(by_id["ceiling"], -s.down, 1300.0)
    assert by_id["ceiling"].kind == "ceiling"
    assert not (by_id["ceiling"].support & (s.labels != CEILING)).any()


def test_too_few_points_gives_no_plane():
    s = Scene()
    labels = np.zeros_like(s.labels)
    labels[s.h - 20:, s.w - 20:] = FLOOR  # a 5 x 5 patch of points
    labels[:20, :20] = WALL
    assert layout.fit_room_planes(labels, s.geometry()) == []


def test_scan_planes_become_editable_quads():
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, counter=(-1500.0, 1500.0, 2600.0, 3200.0, 500.0))
    by_id = _by_id(layout.fit_room_planes(s.labels, s.geometry(noise=0.004)))
    for id_, surface in [("floor", "floor"), ("wall-1", "wall"), ("counter-1", "countertop"),
                         ("counter-1-edge", "wall")]:
        p = by_id[id_]
        plane = geometry.plane_from_fit(s.image, p.support, surface, s.f, p.normal, p.distance)
        assert plane is not None and plane.source == "points"
        assert geometry.quad_is_valid(plane.quad)


ROOMS = {
    "single": (dict(), lambda s: {"wall-1": s.wall_normal}),
    "two-walls": (dict(yaw_deg=30, side_wall_x=-2000.0),
                  lambda s: {"wall-1": s.R @ [-1, 0, 0], "wall-2": s.wall_normal}),
}


@pytest.mark.parametrize("room", sorted(ROOMS))
@pytest.mark.parametrize("seed", [0, 1])
@pytest.mark.parametrize("noise", [dict(noise=0.03), dict(smooth=0.03), dict(noise=0.01, smooth=0.03)])
def test_one_wall_per_physical_wall_under_noise(room, seed, noise):
    kwargs, truth = ROOMS[room]
    s = Scene(**kwargs)
    by_id = _by_id(layout.fit_room_planes(s.labels, s.geometry(seed=seed, **noise)))
    walls = truth(s)
    assert set(by_id) == {"floor"} | set(walls)
    assert _angle_deg(by_id["floor"].normal, s.down) < 3.0
    for id_, normal in walls.items():
        assert _angle_deg(by_id[id_].normal, normal) < 3.0


@pytest.mark.parametrize("seed", [0, 1])
def test_floor_survives_5_percent_noise(seed):
    s = Scene()
    by_id = _by_id(layout.fit_room_planes(s.labels, s.geometry(noise=0.05, seed=seed)))
    assert "floor" in by_id
    _assert_plane(by_id["floor"], s.down, s.cam_h, deg=3.0, rel=0.05)


def test_counter_parts_need_enough_inliers():
    # Only a few front points have depth, the rest of the front is scattered junk: the top
    # is found, and the front face is not guessed from the junk points - it comes from the
    # surface's own boundary, so it stands where the worktop really ends.
    s = Scene(pitch_deg=25, yaw_deg=10, counter=(-1500.0, 1500.0, 1800.0, 2600.0, 500.0))
    geo = s.geometry()
    lab = s.labels[::geo.stride, ::geo.stride]
    front = np.argwhere((lab == COUNTERTOP) & (np.abs(geo.points @ s.down - 500.0) > 5.0))
    rng = np.random.default_rng(0)
    front = front[rng.permutation(len(front))]
    junk = front[60:300]
    geo.valid[tuple(front[300:].T)] = False
    geo.points[tuple(junk.T)] = rng.uniform([-3000, -1000, 500], [3000, 1500, 6000], (len(junk), 3))
    by_id = _by_id(layout.fit_room_planes(s.labels, geo))
    assert "counter-1" in by_id and "counter-1-edge" in by_id
    # the junk did not drag the face away: it stands at the slab's front
    assert by_id["counter-1-edge"].distance == pytest.approx(1800.0, abs=60.0)


def test_the_front_edge_of_an_l_shaped_worktop_has_a_face_per_arm():
    """An L-shaped worktop has two perpendicular front faces: one plane for the whole
    worktop matches neither, and the tile's edge lands in the wrong place."""
    pts = np.array([[x, 300 + 0.2 * x] for x in range(0, 400, 4)] +
                    [[400 + 0.6 * (x - 400), 380] for x in range(400, 800, 4)], np.float64)
    runs = layout._straight_runs(pts, np.random.default_rng(0))
    assert len(runs) == 2
    # the first run is the left arm, the second the back arm (they meet at the corner)
    assert runs[0][:, 0].mean() < 400 < runs[1][:, 0].mean()
    # each run is a straight line, with at least as many points as a plane is
    # fitted to (a short arm's line is exact, its columns are few)
    for run in runs:
        line = layout._line_points(run[:, 1], run[:, 0].astype(int))
        assert len(line) >= max(len(run), 100)
        cols = run[:, 0].astype(int)
        assert line[:, 0].min() == cols.min() and line[:, 0].max() == cols.max()


def test_the_top_behind_an_edge_is_recovered_from_the_wall_to_the_seam():
    """The far arm of an L-shaped worktop may be labelled object.

    Its front edge is still found. The wall above it says where the top begins,
    so the strip between that wall and the seam belongs to the countertop.
    """
    labels = np.full((200, 400), FLOOR, np.uint8)
    labels[:80] = WALL
    labels[80:100] = OBJECT
    top = layout._Fit(np.array([0.0, 1.0, 0.0]), 100.0, 0.03)
    face = layout._Fit(np.array([0.0, 0.0, 1.0]), 1000.0, 0.03)
    cols = np.arange(100, 300)

    strip = layout._edge_top_strips(labels, top, face, cols, labels.shape,
                                    f=500.0, cx=200.0, cy=50.0)

    assert strip[80:100, 130:270].all()
    assert not strip[:80].any()
    assert not strip[100:].any()
    assert not strip[:, :130].any()
    assert not strip[:, 270:].any()


def test_the_slab_band_is_the_thickness_not_the_whole_face():
    """The tile wraps the front edge by the slab's thickness; the cabinet below keeps
    the photo."""
    s = Scene(pitch_deg=25, yaw_deg=10, counter=(-1500.0, 1500.0, 1800.0, 2600.0, 500.0))
    geo = s.geometry(noise=0.004)
    planes = layout.fit_room_planes(s.labels, geo, None, s.image)
    by_id = _by_id(planes)
    edge = by_id["counter-1-edge"]
    # the edge's surface: a slab's thickness, a few rows in the picture
    rows = np.nonzero(edge.support.any(axis=1))[0]
    assert len(rows) < 60
    # the cabinet below the slab keeps the photo: the band does not reach it
    cabinet = s.labels == OBJECT
    assert (edge.support & cabinet).sum() < 50


def _heights(scene, planes):
    """Height (mm) above the fitted floor of every pixel's true point."""
    floor = _by_id(planes)["floor"]
    return floor.distance - scene.points @ floor.normal


def test_cabinet_labelled_wall_is_not_a_wall():
    # The kitchen case: the cabinet under the counter (a box in front of both walls)
    # labelled WALL instead of object.
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, counter=(-1700.0, 1200.0, 3600.0, 4400.0, 500.0))
    labels = s.labels.copy()
    body = labels == OBJECT  # the cabinet
    labels[body] = WALL
    geo = s.geometry(noise=0.004)
    planes = layout.fit_room_planes(labels, geo)
    assert sum(p.kind == "wall" for p in planes) > 2  # the cabinet faces got wall planes

    out_labels, out = layout.drop_furniture_walls(labels, planes, geo)
    by_id = _by_id(out)
    assert {p.id for p in out if p.kind == "wall"} == {"wall-1", "wall-2"}
    _assert_plane(by_id["wall-1"], s.R @ [-1, 0, 0], 2000.0)
    _assert_plane(by_id["wall-2"], s.R @ [0, 0, 1], 5000.0)
    walls = by_id["wall-1"].support | by_id["wall-2"].support
    # Pixels take their nearest grid point (stride 4), so the outline may go either way.
    inside = cv2.erode(body.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    assert not (walls & inside).any()
    assert (out_labels[body] == OBJECT).mean() > 0.9  # the cabinet is cut out like furniture
    outside = ~cv2.dilate(body.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    # Nothing outside the cabinet may become a surface: an unsure pixel goes to the object.
    changed = out_labels[outside] != labels[outside]
    assert not (out_labels[outside][changed] != OBJECT).any()
    assert (labels[body] == WALL).all()  # the input is not modified


def test_real_walls_are_kept():
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, obj=(-1200.0, -400.0, 4000.0, 4600.0, 600.0))
    geo = s.geometry(noise=0.004)
    planes = layout.fit_room_planes(s.labels, geo)
    out_labels, out = layout.drop_furniture_walls(s.labels, planes, geo)
    assert [p.id for p in out] == [p.id for p in planes]
    assert all((a.support == b.support).all() for a, b in zip(out, planes))
    assert (out_labels == s.labels).all()


def test_wall_below_the_counter_height_is_not_tiled():
    # Wall seen through an opening below worktop height (an open shelf under a counter):
    # a band at 900-1000 mm across the back wall cuts its lower part off.
    s = Scene(pitch_deg=15)
    geo = s.geometry(noise=0.002)
    planes = layout.fit_room_planes(s.labels, geo)
    h = _heights(s, planes)
    labels = s.labels.copy()
    labels[(labels == WALL) & (h > 900) & (h < 1000)] = OBJECT
    planes = layout.fit_room_planes(labels, geo)
    low = (labels == WALL) & (h < 850)
    high = (labels == WALL) & (h > 1050)
    assert low.sum() > 1000 and high.sum() > low.sum()

    out_labels, out = layout.drop_furniture_walls(labels, planes, geo)
    wall = _by_id(out)["wall-1"]
    assert not (wall.support & low).any()
    assert (out_labels[low] == OBJECT).all()
    assert wall.support[high].mean() > 0.95  # the wall above stays


def test_wall_seen_only_below_the_counter_height_is_kept():
    # Its largest piece is never removed: a camera looking down at a low wall.
    s = Scene(pitch_deg=30, cam_h=800.0, wall_z=2500.0)
    geo = s.geometry(noise=0.002)
    planes = layout.fit_room_planes(s.labels, geo)
    assert "wall-1" in _by_id(planes)
    assert np.percentile(_heights(s, planes)[_by_id(planes)["wall-1"].support], 95) < layout.LOW_WALL_MM
    _, out = layout.drop_furniture_walls(s.labels, planes, geo)
    assert (_by_id(out)["wall-1"].support == _by_id(planes)["wall-1"].support).all()


def test_a_worktop_with_stray_pixels_is_still_a_band():
    """A worktop's support is one solid band; a few points elsewhere at the same
    height (a bucket's rim) must not stretch its rows and fail it (an L-shaped
    concrete worktop lost its whole top that way)."""
    sup = np.zeros((1600, 952), bool)
    sup[711:907, 50:900] = True  # the worktop: 196 rows, all of them filled
    sup[1190:1259, 700:703] = True  # strays far below it
    sup[1099:1107, 300:305] = True
    assert layout._band_shape(sup)
    # a sill / a bit of wall: scattered over many rows, no solid body
    scattered = np.zeros((1600, 952), bool)
    rng = np.random.default_rng(0)
    scattered[rng.integers(300, 1300, 4000), rng.integers(0, 952, 4000)] = True
    assert not layout._band_shape(scattered)


# ---------------------------------------------------------------- floor the labeller called wall
# (MARBLE_FLOOR_RECLAIM, layout.reclaim_floor_walls)

# A window bay: a recess 1 m deep in the back wall, its window down to the floor, and the
# far 600 mm of its floor labelled wall (the owner's room: 26 % of the bay's bright floor).
BAY = dict(yaw_deg=15, pitch_deg=15, wall_z=3000.0, bay=(-900.0, 900.0, 1000.0, -1000.0, 400.0))


def _reclaim_on(monkeypatch):
    monkeypatch.setenv("MARBLE_FLOOR_RECLAIM", "on")


def _bay_wall(s):
    """The bay's floor the scene's labeller called wall."""
    return s.bay_floor & (s.labels == WALL)


def _floor_support(planes):
    return _by_id(planes)["floor"].support


def _scan(s, labels=None):
    return scan.scan_room(s.image, s.labels if labels is None else labels, s.geometry(stride=4), s.f)


def _floor_alpha(result):
    return next(x for x in result.surfaces if x.id == "floor").alpha


def _window_foot(s):
    """Per bay column with the bay's floor right below the window: the window's lowest row."""
    win = s.part == Scene.WINDOW
    rows = np.arange(s.h)[:, None]
    foot = np.where(win, rows, -1).max(0)
    cols = [x for x in range(s.w) if foot[x] >= 0 and foot[x] + 1 < s.h and s.bay_floor[foot[x] + 1, x]]
    return np.array(cols), foot[cols]


def _top_row(alpha, cols):
    """The topmost row with floor alpha >= 0.5 in each column."""
    on = alpha[:, cols] >= 0.5
    return np.where(on.any(0), on.argmax(0), alpha.shape[0])


@pytest.mark.parametrize("value", [None, "off", "0", "", "maybe"])
def test_without_the_switch_the_scan_is_todays(monkeypatch, value):
    # Off or unset (or anything but on / 1 / true / yes): the bay floor labelled wall stays
    # bare, and the scan is the same, pixel for pixel, as with the switch absent.
    s = Scene(**BAY)
    monkeypatch.delenv("MARBLE_FLOOR_RECLAIM", raising=False)
    today = _scan(s)
    if value is not None:
        monkeypatch.setenv("MARBLE_FLOOR_RECLAIM", value)
    result = _scan(s)
    assert (result.labels == today.labels).all()
    assert [x.id for x in result.surfaces] == [x.id for x in today.surfaces]
    for a, b in zip(result.surfaces, today.surfaces):
        assert np.array_equal(a.alpha, b.alpha)
    assert (result.labels[_bay_wall(s)] == WALL).all()
    # today most of it stays bare (the floor reaches a little way in beside its own label)
    assert (_floor_alpha(result)[_bay_wall(s)] >= 0.5).mean() < 0.25


def test_off_returns_the_input_itself(monkeypatch):
    monkeypatch.delenv("MARBLE_FLOOR_RECLAIM", raising=False)
    s = Scene(**BAY)
    geo = s.geometry()
    planes = layout.fit_room_planes(s.labels, geo)
    out, out_planes = layout.reclaim_floor_walls(s.labels, planes, geo)
    assert out is s.labels and out_planes is planes


@pytest.mark.parametrize("noise", [0.0, 0.004])
def test_the_bay_floor_labelled_wall_is_floor(monkeypatch, noise):
    _reclaim_on(monkeypatch)
    s = Scene(**BAY)
    geo = s.geometry(noise=noise)
    planes = layout.fit_room_planes(s.labels, geo)
    bay = _bay_wall(s)
    assert bay.sum() > 5000 and not (_floor_support(planes) & bay).any()

    out, out_planes = layout.reclaim_floor_walls(s.labels, planes, geo)
    # Pixels take their nearest grid point (stride 4): along the window's foot a few take
    # the window's point, which is not on the floor, and stay as they were.
    assert (out[bay] == FLOOR).mean() > 0.95
    assert (_floor_support(out_planes)[bay]).mean() > 0.95
    changed = out != s.labels
    assert not (changed & ~bay).any()  # nothing but the bay's floor
    assert _floor_support(out_planes)[~changed].tolist() == _floor_support(planes)[~changed].tolist()
    for a, b in zip(out_planes, planes):  # the other planes are as they were
        if a.id != "floor":
            assert a is b
    assert (s.labels[bay] == WALL).all()  # the input is not modified


def test_with_the_switch_the_floor_reaches_the_window(monkeypatch):
    s = Scene(**BAY)
    cols, foot = _window_foot(s)
    assert len(cols) > 150
    monkeypatch.delenv("MARBLE_FLOOR_RECLAIM", raising=False)
    off = _top_row(_floor_alpha(_scan(s)), cols) - (foot + 1)
    _reclaim_on(monkeypatch)
    result = _scan(s)
    on = _top_row(_floor_alpha(result), cols) - (foot + 1)
    assert np.median(off) > 10  # today the tile stops where the labeller's "wall" begins
    # with the switch the floor's far edge runs along the window's foot (the object's
    # safety margin and the edge refine keep it a pixel or two off the window)
    assert np.abs(on).max() <= 3, np.abs(on).max()
    assert (result.labels[_bay_wall(s)] == FLOOR).mean() > 0.95


def test_reclaim_never_touches_an_object(monkeypatch):
    # A rug in the bay (flat on the floor's plane) and the window: OBJECT stays OBJECT.
    _reclaim_on(monkeypatch)
    s = Scene(**BAY, rug=(-500.0, 300.0, 3500.0, 3900.0))
    labels = s.labels.copy()
    # ... and a stretch of the bay's floor the labeller called "window" (an object)
    cols, _ = _window_foot(s)
    labels[_bay_wall(s) & (np.arange(s.w)[None, :] < int(np.median(cols)))] = OBJECT
    obj = labels == OBJECT
    assert obj[s.bay_floor].sum() > 2000
    geo = s.geometry(noise=0.004)
    planes = layout.fit_room_planes(labels, geo)
    out, out_planes = layout.reclaim_floor_walls(labels, planes, geo)
    assert ((out == OBJECT) == obj).all()
    assert not (_floor_support(out_planes) & obj).any()
    assert (out[(labels == WALL) & s.bay_floor] == FLOOR).mean() > 0.9  # the rest is reclaimed
    # Through the whole scan: no object the scan keeps without the switch gets floor tile
    # with it (the object refinement may still redraw an outline, as it does today).
    on = _scan(s, labels)
    monkeypatch.delenv("MARBLE_FLOOR_RECLAIM")
    off = _scan(s, labels)
    kept = off.labels == OBJECT
    assert not (kept & (on.labels == FLOOR)).any()
    assert not (kept & (_floor_alpha(on) >= 0.5) & (_floor_alpha(off) < 0.5)).any()


@pytest.mark.parametrize("noise", [0.0, 0.004])
def test_reclaim_never_takes_the_foot_of_a_fitted_wall(monkeypatch, noise):
    _reclaim_on(monkeypatch)
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, pitch_deg=15, wall_z=3000.0)
    geo = s.geometry(noise=noise)
    planes = layout.fit_room_planes(s.labels, geo)
    out, out_planes = layout.reclaim_floor_walls(s.labels, planes, geo)
    assert (out == s.labels).all()
    assert (_floor_support(out_planes) == _floor_support(planes)).all()
    # The same walls with their feet left out of their supports (the depth model rounds
    # the corner, so the foot is off the wall's plane and near the floor's): the wall
    # rises from that strip, so it is still the wall's.
    h = _heights(s, planes)
    walls = (s.labels == WALL)
    feet = walls & (h < 150)
    assert feet.sum() > 2000
    cut = [replace(p, support=p.support & ~feet) if p.kind == "wall" else p for p in planes]
    out, out_planes = layout.reclaim_floor_walls(s.labels, cut, geo)
    assert (out[walls] == WALL).all()
    assert not (_floor_support(out_planes) & walls).any()


@pytest.mark.parametrize("noise", [0.0, 0.002, 0.004])
@pytest.mark.parametrize("above", ["wall", "object"])
def test_reclaim_never_takes_the_foot_of_a_wall_without_a_plane(monkeypatch, noise, above):
    # Wall-labelled, no wall plane: within the floor's tolerance a strip of its foot is
    # "on the floor's plane". It is upright, and the wall rises above it. With `above`
    # "object" the wall above the strip is labelled an object (a cupboard hung on it), so
    # only the strip's own shape says it is upright.
    _reclaim_on(monkeypatch)
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, pitch_deg=15, wall_z=3000.0)
    geo = s.geometry(noise=noise)
    planes = layout.fit_room_planes(s.labels, geo)
    labels = s.labels.copy()
    walls = labels == WALL
    floor = _by_id(planes)["floor"]
    pix = layout._PixelPoints(geo, labels.shape)  # the point each pixel is judged by
    hg = floor.distance - geo.points[pix.iy[:, None], pix.ix[None, :]] @ floor.normal
    near = walls & (np.abs(hg) < max(layout.SUPPORT_TOL_FRAC, floor.band) * floor.distance)
    assert near.sum() > 1000  # the foot the floor's tolerance reaches
    if above == "object":
        labels[walls & ~near] = OBJECT
    no_walls = [p for p in planes if p.kind != "wall"]
    out, out_planes = layout.reclaim_floor_walls(labels, no_walls, geo)
    assert (out[walls] == labels[walls]).all()
    assert not (_floor_support(out_planes) & walls).any()


def test_reclaim_never_takes_a_walls_foot_the_depth_laid_flat(monkeypatch):
    # A monocular depth model rounds the corner of a wall and the floor: the strip of the
    # wall's foot comes out lying on the floor's plane, level, running away from the camera
    # (on real rooms such feet fitted planes 0.1-5 degrees from the floor's). Only the wall
    # rising from it says what it is.
    _reclaim_on(monkeypatch)
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, pitch_deg=15, wall_z=3000.0)
    geo = s.geometry()
    floor = _by_id(layout.fit_room_planes(s.labels, geo))["floor"]
    walls = s.labels == WALL
    foot = (walls & (floor.distance - s.points @ floor.normal < 150))[::geo.stride, ::geo.stride] & geo.valid
    assert foot.sum() > 100
    pts = geo.points.astype(np.float64)
    rays = pts[foot]
    pts[foot] = rays * (floor.distance / (rays @ floor.normal))[:, None]  # onto the floor
    flat = RoomGeometry(pts.astype(np.float32), geo.valid, geo.stride, geo.focal_px)
    planes = layout.fit_room_planes(s.labels, flat)
    for cut in (planes, [p for p in planes if p.kind != "wall"]):
        out, out_planes = layout.reclaim_floor_walls(s.labels, cut, flat)
        assert (out[walls] == WALL).all()
        assert not (_floor_support(out_planes) & walls).any()


def _box_top(height, cam_h=1400.0):
    """The room frame's y of the top of a box `height` tall standing on the floor."""
    return cam_h - height


@pytest.mark.parametrize("height", [100.0, 200.0, 300.0])
def test_reclaim_never_takes_a_low_upright_thing(monkeypatch, height):
    # A plinth / step / radiator box standing on the floor, labelled wall.
    _reclaim_on(monkeypatch)
    s = Scene(**BAY, obj=(-1600.0, -800.0, 2000.0, 2400.0, _box_top(height)))
    labels = s.labels.copy()
    box = s.part == Scene.OBJ
    labels[box] = WALL
    geo = s.geometry(noise=0.002)
    planes = layout.fit_room_planes(labels, geo)
    out, out_planes = layout.reclaim_floor_walls(labels, planes, geo)
    assert (out[box] == WALL).all()
    assert not (_floor_support(out_planes) & box).any()
    assert (out[_bay_wall(s)] == FLOOR).mean() > 0.95  # the bay is still the floor's


def test_reclaim_needs_depth_a_floor_and_enough_points(monkeypatch):
    _reclaim_on(monkeypatch)
    s = Scene(**BAY)
    geo = s.geometry()
    planes = layout.fit_room_planes(s.labels, geo)
    # no depth
    assert layout.reclaim_floor_walls(s.labels, planes, None) == (s.labels, planes)
    # no floor plane
    no_floor = [p for p in planes if p.id != "floor"]
    out, out_planes = layout.reclaim_floor_walls(s.labels, no_floor, geo)
    assert out is s.labels and out_planes is no_floor
    # a piece with too few points to judge: a 16 px square the labeller called wall in the
    # middle of the bay's floor (4 x 4 grid points), the rest of the bay labelled floor
    bay = _bay_wall(s)
    ys, xs = np.nonzero(bay)
    y0, x0 = int(np.median(ys)) - 8, int(np.median(xs)) - 8
    labels = s.labels.copy()
    labels[bay] = FLOOR
    labels[y0:y0 + 16, x0:x0 + 16] = WALL
    assert bay[y0:y0 + 16, x0:x0 + 16].all()
    planes = layout.fit_room_planes(labels, geo)
    out, out_planes = layout.reclaim_floor_walls(labels, planes, geo)
    assert out is labels and out_planes is planes


def test_reclaim_needs_the_piece_beside_the_floor(monkeypatch):
    # A threshold (an object) between the room's floor and the bay's: in doubt it stays.
    _reclaim_on(monkeypatch)
    s = Scene(**BAY)
    labels = s.labels.copy()
    bay = _bay_wall(s)
    ring = cv2.dilate(bay.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool) & ~bay & (labels == FLOOR)
    labels[ring] = OBJECT
    geo = s.geometry()
    planes = layout.fit_room_planes(labels, geo)
    out, out_planes = layout.reclaim_floor_walls(labels, planes, geo)
    assert (out[bay] == WALL).all()


# ---------------------------------------------------------------- the walls' merge guard
# MARBLE_WALL_MERGE_GUARD (docs/trace-dropped-walls-2026-12-06.md, 2a): a plaster box set
# 120 mm in front of a near wall is found as its own plane, and the merge of near-parallel
# planes joined it to the wall with a plane that fitted neither (it leaned, and held a third
# of the wall's points): the wall above and beside the box was lost.


def _box_before_a_near_wall():
    """A bathroom's cistern box: 900 mm wide, 1000 mm high, 120 mm deep, against a back
    wall 1.5 m from the camera, labelled WALL (the label model calls a plaster box wall)."""
    s = Scene(yaw_deg=30, wall_z=1500.0, side_wall_x=-1500.0, obj=(-300.0, 600.0, 1380.0, 1500.0, 400.0))
    labels = s.labels.copy()
    labels[labels == OBJECT] = WALL
    return s, labels, s.geometry(noise=0.004)


def _back_wall_plane(s, planes):
    """The wall plane holding most of the back wall's own pixels, its angle to the true
    wall (degrees) and the share of the back wall's pixels it holds."""
    back = s.part == Scene.PARTS[0]
    walls = [p for p in planes if p.kind == "wall"]
    best = max(walls, key=lambda p: (p.support & back).sum())
    return best, _angle_deg(best.normal, s.wall_normal), best.support[back].mean()


def test_guard_keeps_the_wall_behind_a_box_its_own_plane(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_MERGE_GUARD", "on")
    s, labels, geo = _box_before_a_near_wall()
    wall, angle, held = _back_wall_plane(s, layout.fit_room_planes(labels, geo))
    assert angle < 1.0
    assert wall.distance == pytest.approx(1500.0, abs=15.0)
    assert held > 0.98  # all of the wall above and beside the box


@pytest.mark.parametrize("value", [None, "off", "", "maybe"])
def test_without_the_guard_the_walls_are_todays(monkeypatch, value):
    # Today's merge, bit for bit: the box and the wall become one leaning plane between them.
    if value is None:
        monkeypatch.delenv("MARBLE_WALL_MERGE_GUARD", raising=False)
    else:
        monkeypatch.setenv("MARBLE_WALL_MERGE_GUARD", value)
    s, labels, geo = _box_before_a_near_wall()
    wall, angle, held = _back_wall_plane(s, layout.fit_room_planes(labels, geo))
    assert angle > 3.0
    assert 1400.0 < wall.distance < 1480.0
    assert held < 0.9


def _split_wall(monkeypatch, gap_mm: float):
    """`_fit_walls` with a search that returns a wall 1.2 m away (a bathroom's) as two parts:
    the left 2000 mm, then the right 1000 mm, `gap_mm` nearer the camera."""
    rng = np.random.default_rng(0)
    x = rng.uniform(-1500, 1500, 6000)
    y = rng.uniform(-1000, 1400, 6000)
    z = np.where(x < 500, 1200.0, 1200.0 - gap_mm)  # the left part is the larger
    pts = np.stack([x, y, z], 1)
    calls = []

    def search(remaining, accept, rng_, band=None, max_band=layout.MAX_BAND):
        calls.append(len(remaining))
        if len(calls) > 2:
            return None
        part = remaining[:, 0] < 500 if len(calls) == 1 else np.ones(len(remaining), bool)
        n, d = layout._refit(remaining[part])
        return layout._Fit(n, d, 0.02), part

    monkeypatch.setattr(layout, "_ransac", search)
    return layout._fit_walls(pts, np.array([0.0, 1.0, 0.0]), 0.02, rng)


def test_a_wall_split_in_two_still_merges_with_the_guard(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_MERGE_GUARD", "on")
    walls = _split_wall(monkeypatch, 0.0)
    assert len(walls) == 1
    _assert_plane(walls[0], [0, 0, 1], 1200.0, deg=0.5, rel=0.002)


def test_guard_keeps_the_larger_part_when_the_merge_would_lose_it(monkeypatch):
    # Two parallel parts 120 mm apart (a box before the wall): today they become one plane
    # between them; with the guard the larger part keeps its own plane.
    monkeypatch.delenv("MARBLE_WALL_MERGE_GUARD", raising=False)
    today = _split_wall(monkeypatch, 120.0)
    assert len(today) == 1
    assert abs(today[0].distance - 1200.0) > 15.0  # the joined plane is neither part
    monkeypatch.setenv("MARBLE_WALL_MERGE_GUARD", "on")
    guarded = _split_wall(monkeypatch, 120.0)
    assert len(guarded) == 1
    _assert_plane(guarded[0], [0, 0, 1], 1200.0, deg=0.5, rel=0.002)


def _bent_wall(monkeypatch, bend_deg: float):
    """`_fit_walls` on one wall 1.2 m away whose depth bends by `bend_deg` in the middle (the
    right half turns towards the camera), returned by the search as its two halves."""
    rng = np.random.default_rng(0)
    x = rng.uniform(-1500, 1500, 6000)
    y = rng.uniform(-1000, 1400, 6000)
    z = np.where(x < 0, 1200.0, 1200.0 - x * np.tan(np.radians(bend_deg)))
    pts = np.stack([x, y, z], 1)
    calls = []

    def search(remaining, accept, rng_, band=None, max_band=layout.MAX_BAND):
        calls.append(len(remaining))
        if len(calls) > 2:
            return None
        part = remaining[:, 0] < 0 if len(calls) == 1 else np.ones(len(remaining), bool)
        n, d = layout._refit(remaining[part])
        return layout._Fit(n, d, 0.02), part

    monkeypatch.setattr(layout, "_ransac", search)
    return layout._fit_walls(pts, np.array([0.0, 1.0, 0.0]), 0.02, rng)


def test_a_bent_wall_is_still_joined_with_the_guard(monkeypatch):
    # A depth map bent by 5 degrees across one wall (4c366313fc844257: two slices 24 mm and
    # 4 degrees apart): the joined plane holds about 70 % of each half. It fits both, so it is
    # one wall as today; the larger half alone moved that wall's line with the floor.
    monkeypatch.delenv("MARBLE_WALL_MERGE_GUARD", raising=False)
    today = _bent_wall(monkeypatch, 5.0)
    monkeypatch.setenv("MARBLE_WALL_MERGE_GUARD", "on")
    guarded = _bent_wall(monkeypatch, 5.0)
    assert len(today) == len(guarded) == 1
    assert np.array_equal(guarded[0].normal, today[0].normal)
    assert guarded[0].distance == today[0].distance


@pytest.mark.parametrize("name", ["test_cabinet_labelled_wall_is_not_a_wall",
                                  "test_wall_below_the_counter_height_is_not_tiled"])
def test_the_furniture_rules_hold_with_the_guard_on(monkeypatch, name):
    monkeypatch.setenv("MARBLE_WALL_MERGE_GUARD", "on")
    globals()[name]()


# ---------------------------------------------------------------- one bent wall, a half wall
# The room of 2026-12-06 (1b3a64fb152a4180, an unfinished flat): the depth map bends along the
# long right wall, so the search found it as two planes 1.6 degrees and 153 mm apart; the merge
# allows 150 mm, so they stayed two walls with a torn edge between them. And the half wall under
# a beam (one plane, 2.2 m in front of the window wall) was dropped as a cabinet.


def _wall_with_a_bent_end(monkeypatch, bend_deg: float = 3.0):
    """`_fit_walls` with a search that returns one wall, seen at a slant 2.4 m away, as two
    parts: 4.5 m of it, then its far 2 m, bent by `bend_deg` (the planes cross where the
    parts meet, 3 m along the wall from the camera's foot on it)."""
    rng = np.random.default_rng(0)
    n1 = np.array([0.84, 0.0, 0.5426])
    n1 /= np.linalg.norm(n1)
    along = np.array([n1[2], 0.0, -n1[0]])  # along the wall, away from the camera for s < 0
    s = rng.uniform(-5000, 1500, 6500)
    y = rng.uniform(-1000, 1400, 6500)
    far = s < -3000
    a = np.radians(bend_deg)
    along2 = np.cos(a) * along + np.sin(a) * n1
    pts = 2420.0 * n1 + np.where(far, -3000.0, s)[:, None] * along + y[:, None] * np.array([0.0, 1.0, 0.0])
    pts = pts + np.where(far, s + 3000.0, 0.0)[:, None] * along2
    calls = []

    def search(remaining, accept, rng_, band=None, max_band=layout.MAX_BAND):
        calls.append(len(remaining))
        if len(calls) > 2:
            return None
        # the near part first (the larger), told by where the points are along the wall
        part = (remaining @ along) > -3000 if len(calls) == 1 else np.ones(len(remaining), bool)
        n, d = layout._refit(remaining[part])
        return layout._Fit(n, d, 0.015), part

    monkeypatch.setattr(layout, "_ransac", search)
    return layout._fit_walls(pts, np.array([0.0, 1.0, 0.0]), 0.015, rng), n1


@pytest.mark.parametrize("value", [None, "off", "", "maybe"])
def test_a_wall_with_a_bent_end_is_two_walls_today(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("MARBLE_BENT_WALL_MERGE", raising=False)
    else:
        monkeypatch.setenv("MARBLE_BENT_WALL_MERGE", value)
    walls, _ = _wall_with_a_bent_end(monkeypatch)
    assert len(walls) == 2  # 157 mm apart at the origin: past the merge's 150 mm


def test_a_wall_with_a_bent_end_is_one_wall(monkeypatch):
    monkeypatch.setenv("MARBLE_BENT_WALL_MERGE", "on")
    walls, n1 = _wall_with_a_bent_end(monkeypatch)
    assert len(walls) == 1
    _assert_plane(walls[0], n1, 2420.0, deg=1.5, rel=0.02)


def test_a_bent_end_joins_with_the_guard_on_too(monkeypatch):
    monkeypatch.setenv("MARBLE_BENT_WALL_MERGE", "on")
    monkeypatch.setenv("MARBLE_WALL_MERGE_GUARD", "on")
    walls, n1 = _wall_with_a_bent_end(monkeypatch)
    assert len(walls) == 1
    _assert_plane(walls[0], n1, 2420.0, deg=1.5, rel=0.02)


def test_a_step_is_not_a_bent_wall(monkeypatch):
    # Two parallel parts 200 mm apart (a wall set back, a deep box): two walls, switch or not.
    monkeypatch.setenv("MARBLE_BENT_WALL_MERGE", "on")
    assert len(_split_wall(monkeypatch, 200.0)) == 2


def test_a_sharply_bent_end_is_not_joined(monkeypatch):
    # 7 degrees over 2 m takes the end 120 mm off the wall on average: its own surface.
    monkeypatch.setenv("MARBLE_BENT_WALL_MERGE", "on")
    walls, _ = _wall_with_a_bent_end(monkeypatch, bend_deg=7.0)
    assert len(walls) == 2


def _room_with_a_low_wall(beam: bool):
    """Hand-made points (stride 1): a floor, a back wall 6 m away, and 2 m in front of it a
    wall 1 m high on the left 100 columns, with (`beam`) a beam under the ceiling on the same
    plane. Returns labels, planes, geo and the low wall's mask."""
    h, w = 120, 160
    rows, cols = np.mgrid[0:h, 0:w]
    x = (cols - 80) * 40.0
    height = np.zeros((h, w))
    z = np.full((h, w), 6000.0)
    labels = np.full((h, w), WALL, np.uint8)
    top = rows < 30  # the beam's rows, else the back wall up to the ceiling
    height[top] = 2500.0 - rows[top] * 10.0
    mid = (rows >= 30) & (rows < 60)  # the back wall, seen over the low wall
    height[mid] = 2200.0 - (rows[mid] - 30) * 40.0
    low = (rows >= 60) & (rows < 100)
    height[low] = 1000.0 - (rows[low] - 60) * 25.0
    floor = rows >= 100
    labels[floor] = FLOOR
    front = (low & (cols < 100)) | (top & (cols < 100) if beam else np.zeros((h, w), bool))
    z[front] = 4000.0
    z[floor] = 4000.0 - (rows[floor] - 100) * 100.0
    points = np.stack([x, 1300.0 - height, z], -1).astype(np.float32)
    geo = RoomGeometry(points, np.ones((h, w), bool), 1, 300.0)
    wall = (labels == WALL)
    planes = [
        layout.ScanPlane("floor", "floor", np.array([0.0, 1.0, 0.0]), 1300.0, floor, 0.015),
        layout.ScanPlane("wall-1", "wall", np.array([0.0, 0.0, 1.0]), 4000.0, front, 0.015),
        layout.ScanPlane("wall-2", "wall", np.array([0.0, 0.0, 1.0]), 6000.0, wall & ~front, 0.015),
    ]
    return labels, planes, geo, front


@pytest.mark.parametrize("value", [None, "off", "", "maybe"])
def test_a_half_wall_under_a_beam_is_dropped_today(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("MARBLE_WALL_TOPS", raising=False)
    else:
        monkeypatch.setenv("MARBLE_WALL_TOPS", value)
    labels, planes, geo, front = _room_with_a_low_wall(beam=True)
    out, kept = layout.drop_furniture_walls(labels, planes, geo)
    assert [p.kind for p in kept].count("wall") == 1
    assert (out[front] == OBJECT).all()


def test_a_half_wall_under_a_beam_is_a_wall(monkeypatch):
    # Its plane reaches the ceiling (the beam): the wall behind does not rise above its top.
    monkeypatch.setenv("MARBLE_WALL_TOPS", "on")
    labels, planes, geo, front = _room_with_a_low_wall(beam=True)
    out, kept = layout.drop_furniture_walls(labels, planes, geo)
    assert out is labels and kept is planes
    assert (out[front] == WALL).all()


def test_a_low_body_before_a_wall_is_still_furniture(monkeypatch):
    # No beam: nothing of it reaches the wall's height, so it is dropped as today.
    monkeypatch.setenv("MARBLE_WALL_TOPS", "on")
    labels, planes, geo, front = _room_with_a_low_wall(beam=False)
    out, kept = layout.drop_furniture_walls(labels, planes, geo)
    assert [p.kind for p in kept].count("wall") == 1
    assert (out[front] == OBJECT).all()


def test_the_tops_never_drop_a_wall_todays_rule_keeps(monkeypatch):
    # A bulkhead high on the left (1200 to 2000 mm up, 2 m in front of the back wall): its
    # middle is above the back wall's, so today it stays a wall. The back wall's top is 500 mm
    # above its top; judged by the tops alone it would be dropped (seven benchmark rooms lost
    # a wall that way, one of them a wall the person kept). The switch only ever keeps a wall.
    h, w = 120, 160
    rows, cols = np.mgrid[0:h, 0:w]
    height = 2500.0 - rows * 25.0
    z = np.full((h, w), 6000.0)
    labels = np.full((h, w), WALL, np.uint8)
    floor = rows >= 100
    labels[floor] = FLOOR
    front = (rows >= 20) & (rows < 52) & (cols < 100)
    z[front] = 4000.0
    z[floor] = 4000.0 - (rows[floor] - 100) * 100.0
    height[floor] = 0.0
    points = np.stack([(cols - 80) * 40.0, 1300.0 - height, z], -1).astype(np.float32)
    geo = RoomGeometry(points, np.ones((h, w), bool), 1, 300.0)
    planes = [
        layout.ScanPlane("floor", "floor", np.array([0.0, 1.0, 0.0]), 1300.0, floor, 0.015),
        layout.ScanPlane("wall-1", "wall", np.array([0.0, 0.0, 1.0]), 4000.0, front, 0.015),
        layout.ScanPlane("wall-2", "wall", np.array([0.0, 0.0, 1.0]), 6000.0, (labels == WALL) & ~front, 0.015),
    ]
    for value in ("off", "on"):
        monkeypatch.setenv("MARBLE_WALL_TOPS", value)
        out, kept = layout.drop_furniture_walls(labels, planes, geo)
        assert [p.id for p in kept if p.kind == "wall"] == ["wall-1", "wall-2"], value
        assert (out[front] == WALL).all()


@pytest.mark.parametrize("name", ["test_cabinet_labelled_wall_is_not_a_wall",
                                  "test_wall_below_the_counter_height_is_not_tiled",
                                  "test_two_walls_and_floor"])
def test_the_furniture_rules_hold_with_the_new_wall_switches(monkeypatch, name):
    monkeypatch.setenv("MARBLE_BENT_WALL_MERGE", "on")
    monkeypatch.setenv("MARBLE_WALL_TOPS", "on")
    globals()[name]()


# ---------------------------------------------------------------- the cap on the walls
# (MARBLE_LATE_WALL_CAP, on by default: MAX_WALLS counts the walls the furniture rule left)


def _faceted_room(angles_deg, cabinet=None, size=(480, 800), f=400.0, d=3000.0, cam_h=1400.0,
                  noise=0.003):
    """A room seen from inside: upright walls tangent to a circle of `d` mm around the camera,
    at `angles_deg` from straight ahead (so no wall stands in front of another), labelled
    WALL, on a level floor `cam_h` below the camera. `cabinet` (x0, x1, y0, y1, z): a flat
    front `z` mm ahead that the labeller called wall too. Returns the labels, the geometry,
    the walls' normals and the wall each pixel shows (its index; -1 the cabinet, -2 the floor)."""
    h, w = size
    u, v = np.meshgrid(np.arange(w) - w / 2 + 0.5, np.arange(h) - h / 2 + 0.5)
    rays = np.dstack([u / f, v / f, np.ones_like(u)])
    normals = np.array([[np.sin(np.radians(a)), 0.0, np.cos(np.radians(a))] for a in angles_deg])
    along = rays @ normals.T
    t = np.where(along > 1e-6, d / np.maximum(along, 1e-6), np.inf)
    which, depth = t.argmin(-1), t.min(-1)
    floor = np.where(rays[..., 1] > 1e-6, cam_h / np.maximum(rays[..., 1], 1e-6), np.inf)
    which[floor < depth], depth = -2, np.minimum(depth, floor)
    if cabinet is not None:
        x0, x1, y0, y1, z = cabinet
        which[y0:y1, x0:x1], depth[y0:y1, x0:x1] = -1, z  # the rays have z = 1
    pts = (rays * depth[..., None])[::4, ::4]
    pts = pts * (1 + np.random.default_rng(0).normal(0, noise, pts.shape[:2] + (1,)))
    geo = RoomGeometry(pts.astype(np.float32), np.isfinite(pts).all(-1), 4, f)
    return np.where(which == -2, FLOOR, WALL).astype(np.uint8), geo, normals, which


# Four walls, the rightmost the smallest, and a cabinet front larger than it.
_FOUR_WALLS = (-40.0, -10.0, 20.0, 56.0)
_CABINET = (300, 560, 290, 480, 1600.0)  # 1.2 m high, standing on the floor


def _walls(planes):
    return [p for p in planes if p.kind == "wall"]


def _has_wall(planes, normal, distance=3000.0):
    return any(_angle_deg(p.normal, normal) < 3.0 and p.distance == pytest.approx(distance, rel=0.02)
               for p in _walls(planes))


def test_a_wall_dropped_as_furniture_does_not_take_a_real_walls_place(monkeypatch):
    # The owner's bare room of 2026-12-08: five wall planes, the back wall the fifth by
    # size; the fourth was dropped as furniture afterwards and the room had three walls.
    monkeypatch.delenv("MARBLE_LATE_WALL_CAP", raising=False)
    labels, geo, normals, which = _faceted_room(_FOUR_WALLS, _CABINET)
    planes = layout.fit_room_planes(labels, geo)
    out_labels, out = layout.drop_furniture_walls(labels, planes, geo)
    assert len(_walls(out)) == 4
    for n in normals:
        assert _has_wall(out, n)
    assert [p.id for p in _walls(out)] == ["wall-1", "wall-2", "wall-3", "wall-4"]
    inside = cv2.erode((which == -1).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    assert (out_labels[inside] == OBJECT).mean() > 0.9  # the cabinet is cut out like furniture
    assert not np.logical_or.reduce([p.support for p in _walls(out)])[inside].any()


@pytest.mark.parametrize("value", ["off", "0", "false", "no"])
def test_with_the_late_cap_off_the_walls_are_cut_in_the_search(monkeypatch, value):
    monkeypatch.setenv("MARBLE_LATE_WALL_CAP", value)
    labels, geo, normals, _ = _faceted_room(_FOUR_WALLS, _CABINET)
    planes = layout.fit_room_planes(labels, geo)
    assert len(_walls(planes)) == layout.MAX_WALLS
    assert not _has_wall(planes, normals[3])  # the smallest wall: the cabinet took its place
    _, out = layout.drop_furniture_walls(labels, planes, geo)
    assert len(_walls(out)) == 3


def test_a_room_with_more_walls_than_the_cap_keeps_the_largest(monkeypatch):
    labels, geo, normals, which = _faceted_room((-40.0, -15.0, 10.0, 30.0, 50.0))

    def scanned(value):
        if value is None:
            monkeypatch.delenv("MARBLE_LATE_WALL_CAP", raising=False)
        else:
            monkeypatch.setenv("MARBLE_LATE_WALL_CAP", value)
        return layout.drop_furniture_walls(labels, layout.fit_room_planes(labels, geo), geo)

    out_labels, out = scanned(None)
    assert len(_walls(out)) == layout.MAX_WALLS
    for n in normals[:4]:
        assert _has_wall(out, n)
    assert not _has_wall(out, normals[4])  # the smallest: not offered
    assert [p.id for p in _walls(out)] == ["wall-1", "wall-2", "wall-3", "wall-4"]
    # The wall that is not offered stays wall in the labels (bare, not an object).
    inside = cv2.erode((which == 4).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    assert (out_labels[inside] == WALL).all()
    # Nothing was dropped as furniture here, so where the walls are counted changes nothing:
    # the same walls with the same pixels as when the search cut them.
    old_labels, old = scanned("off")
    assert (out_labels == old_labels).all()
    assert [p.id for p in out] == [p.id for p in old]
    for a, b in zip(out, old):
        assert _angle_deg(a.normal, b.normal) < 1e-6 and a.distance == pytest.approx(b.distance)
        assert (a.support == b.support).all()


# ---------------------------------------------------------------- a pilaster is its wall
# (MARBLE_PILASTERS, on by default: a flat "column" on a wall's plane joins that wall)


def _pilaster_room(off_mm=150.0, wall=1, width=30, round_mm=0.0, code=OBJECT, rows=None):
    """`_faceted_room` with a pillar on one wall: a strip `width` px wide, floor to top, whose
    points stand `off_mm` in front of the wall's plane (`round_mm`: bulging that much more at
    its middle, a round column), labelled OBJECT and called a column by the label model.
    Returns the labels, the geometry, the hints, the pillar's pixels and the wall's normal."""
    labels, geo, normals, which = _faceted_room(_FOUR_WALLS)
    cols = np.nonzero((which == wall).any(0))[0]
    x0 = int(cols.min() + (cols.max() - cols.min()) // 3)
    piece = np.zeros(labels.shape, bool)
    piece[:, x0:x0 + width] = True
    piece &= which == wall
    if rows is not None:  # only this share of its rows, about the middle: a low piece
        ys = np.nonzero(piece.any(1))[0]
        mid, half = int(ys.min() + ys.max()) // 2, int((ys.max() - ys.min()) * rows / 2)
        piece[:mid - half] = False
        piece[mid + half:] = False
    bulge = round_mm * np.sin(np.pi * (np.arange(labels.shape[1]) - x0 + 0.5) / width).clip(0)
    scale = (3000.0 - off_mm - bulge[None, :]) / 3000.0  # along its ray a point's distance to the plane scales with it
    pts = np.where(piece[::4, ::4, None], geo.points * scale[:, ::4, None], geo.points)
    geo = RoomGeometry(pts.astype(np.float32), geo.valid, geo.stride, geo.focal_px)
    labels = labels.copy()
    labels[piece] = code
    none = np.zeros(labels.shape, bool)
    columns = piece if code == OBJECT else none  # a pillar the label model calls wall is no "column" to it
    return labels, geo, ClassHints(np.zeros(labels.shape, np.uint8), none, none, columns), piece, normals[wall]


def _scanned(labels, geo):
    return layout.drop_furniture_walls(labels, layout.fit_room_planes(labels, geo), geo)


def test_a_pillar_flat_on_a_wall_joins_that_wall(monkeypatch):
    # The owner's bare room of 2026-12-08: the back wall tiled, the pillar at its end (flat,
    # parallel to it, 128 mm off its plane; "column" to the label model) left in plaster.
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, piece, normal = _pilaster_room()
    labels, planes = _scanned(labels, geo)
    out_labels, out = layout.join_pilasters(labels, planes, geo, hints)
    assert (out_labels[piece] == WALL).all() and (out_labels[~piece] == labels[~piece]).all()
    assert [p.id for p in out] == [p.id for p in planes]
    for before, after in zip(planes, out):
        if before.kind == "wall" and _angle_deg(before.normal, normal) < 3.0:
            assert after.support[piece].all() and (after.proud == piece).all()
            assert (after.support[~piece] == before.support[~piece]).all()
        else:
            assert after is before


@pytest.mark.parametrize("value", ["off", "0", "false", "no"])
def test_with_the_pilasters_off_a_pillar_stays_an_object(monkeypatch, value):
    monkeypatch.setenv("MARBLE_PILASTERS", value)
    labels, geo, hints, _, _ = _pilaster_room()
    labels, planes = _scanned(labels, geo)
    out_labels, out = layout.join_pilasters(labels, planes, geo, hints)
    assert out_labels is labels and out is planes


def test_a_column_standing_free_of_the_wall_stays_an_object(monkeypatch):
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, _, _ = _pilaster_room(off_mm=900.0)
    labels, planes = _scanned(labels, geo)
    out_labels, out = layout.join_pilasters(labels, planes, geo, hints)
    assert out_labels is labels and out is planes


@pytest.mark.parametrize("with_hints", [True, False])
def test_a_pillar_the_label_model_calls_wall_joins_the_wall_it_stands_proud_of(monkeypatch, with_hints):
    # The owner's second room of 2026-12-08: a corner column, labelled wall, its side 125 mm
    # in front of a wall whose support band was 85 mm: no wall had it, and it kept its plaster.
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, piece, normal = _pilaster_room(code=WALL)
    labels, planes = _scanned(labels, geo)
    wall = next(p for p in planes if p.kind == "wall" and _angle_deg(p.normal, normal) < 3.0)
    inside = cv2.erode(piece.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    assert not wall.support[inside].any()  # 150 mm off a plane 3 m away: outside its 90 mm band
    out_labels, out = layout.join_pilasters(labels, planes, geo, hints if with_hints else None)
    after = next(p for p in out if p.id == wall.id)
    assert (out_labels == labels).all()
    assert after.support[inside].all() and after.proud[inside].all()
    assert not after.proud[~cv2.dilate(piece.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)].any()
    assert all(a is b for a, b in zip(out, planes) if b.id != wall.id)


def test_a_wall_labelled_piece_behind_the_walls_plane_is_left(monkeypatch):
    # A recess, or what is seen through an opening: behind the plane, not a pilaster on it.
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, _, _ = _pilaster_room(off_mm=-150.0, code=WALL)
    labels, planes = _scanned(labels, geo)
    out_labels, out = layout.join_pilasters(labels, planes, geo, hints)
    assert out_labels is labels and out is planes


def test_a_low_wall_labelled_piece_is_not_a_pilaster(monkeypatch):
    # A skirting, a beam, a low cupboard's front the label model calls wall: flat, parallel to the
    # wall and proud of it like a pilaster, but it does not stand. The depth gate keeps the tile off it.
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, piece, _ = _pilaster_room(code=WALL, rows=0.25)
    labels, planes = _scanned(labels, geo)
    floor = next(p for p in planes if p.kind == "floor")
    up = floor.distance - layout.sample_points(geo.points, geo.valid, geo.stride, piece).astype(np.float64) @ floor.normal
    assert 300.0 < np.ptp(up) < layout.PILASTER_MIN_HEIGHT_MM
    out_labels, out = layout.join_pilasters(labels, planes, geo, hints)
    assert out_labels is labels and out is planes
    monkeypatch.setattr(layout, "PILASTER_MIN_HEIGHT_MM", 200.0)  # its height alone held it back
    assert any(p.proud is not None for p in layout.join_pilasters(labels, planes, geo, hints)[1])


def test_a_pilaster_a_shelf_cuts_in_two_is_one_pilaster(monkeypatch):
    # The owner's room: a shelf across the corner column. The part above it is short on its own.
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, piece, _ = _pilaster_room(code=WALL)
    ys = np.nonzero(piece.any(1))[0]
    tall = int(ys.max() - ys.min())
    shelf = np.zeros(labels.shape, bool)
    shelf[ys.min() + tall // 4:ys.min() + tall // 4 + 12] = True
    labels[shelf & piece] = OBJECT
    above = piece.copy()
    above[ys.min() + tall // 4:] = False
    labels, planes = _scanned(labels, geo)
    floor = next(p for p in planes if p.kind == "floor")
    up = floor.distance - layout.sample_points(geo.points, geo.valid, geo.stride, above).astype(np.float64) @ floor.normal
    assert np.ptp(up) < layout.PILASTER_MIN_HEIGHT_MM
    inside = cv2.erode(above.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    proud = next(p.proud for p in layout.join_pilasters(labels, planes, geo, hints)[1] if p.proud is not None)
    assert proud[inside].all() and not proud[shelf].any()
    monkeypatch.setattr(layout, "PILASTER_STACK", 2.0)  # nothing is above anything: the short part is left
    proud = next(p.proud for p in layout.join_pilasters(labels, planes, geo, hints)[1] if p.proud is not None)
    assert not proud[inside].any()


def test_without_a_floor_no_wall_labelled_piece_joins(monkeypatch):
    # No floor, no height: nothing says the piece stands.
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, _, _ = _pilaster_room(code=WALL)
    labels, planes = _scanned(labels, geo)
    planes = [p for p in planes if p.kind != "floor"]
    out_labels, out = layout.join_pilasters(labels, planes, geo, hints)
    assert out_labels is labels and out is planes


def test_a_pillar_behind_another_walls_plane_is_not_this_rooms(monkeypatch):
    # A real room: a pier on the back wall's plane, seen through a doorway in the side wall,
    # 200 mm behind that side wall's plane (in the corridor). A person left it untiled.
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, _, normal = _pilaster_room()
    labels, planes = _scanned(labels, geo)
    side = next(p for p in planes if p.kind == "wall" and _angle_deg(p.normal, normal) > 20.0)
    nearer = [replace(p, distance=p.distance * 0.5) if p is side else p for p in planes]
    out_labels, out = layout.join_pilasters(labels, nearer, geo, hints)
    assert out_labels is labels and out is nearer


def test_a_round_column_against_a_wall_stays_an_object(monkeypatch):
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, _, _ = _pilaster_room(off_mm=20.0, width=60, round_mm=250.0)
    labels, planes = _scanned(labels, geo)
    out_labels, out = layout.join_pilasters(labels, planes, geo, hints)
    assert out_labels is labels and out is planes


def test_no_pilaster_is_looked_for_without_the_label_models_columns(monkeypatch):
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, _, _ = _pilaster_room()
    labels, planes = _scanned(labels, geo)
    for h in (None, ClassHints(hints.classes, hints.worktop_like, hints.fixtures)):
        out_labels, out = layout.join_pilasters(labels, planes, geo, h)
        assert out_labels is labels and out is planes


def test_a_pilaster_is_tiled_though_it_stands_off_the_walls_plane(monkeypatch):
    # 250 mm proud of a wall 3 m away: the depth gate (0 beyond 4 %, 120 mm) would cut it out.
    monkeypatch.delenv("MARBLE_PILASTERS", raising=False)
    labels, geo, hints, piece, normal = _pilaster_room(off_mm=250.0)
    labels, planes = _scanned(labels, geo)
    image = np.full(labels.shape + (3,), 128, np.uint8)
    inside = cv2.erode(piece.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    beside = cv2.dilate(piece.astype(np.uint8), np.ones((41, 41), np.uint8)).astype(bool) & ~piece & (labels == WALL)

    def wall_alpha(lab, pl):
        alphas = coverage.surface_alphas(image, lab, pl, geo.focal_px, geo)
        wall = next(p for p in pl if p.kind == "wall" and _angle_deg(p.normal, normal) < 3.0)
        return alphas[wall.id], sum(a for i, a in alphas.items() if i != wall.id)

    joined_labels, joined = layout.join_pilasters(labels, planes, geo, hints)
    alpha, others = wall_alpha(joined_labels, joined)
    assert alpha[inside].mean() > 0.97 and others[inside].max() < 0.05
    assert alpha[beside].mean() > 0.97  # and the wall beside it is not gated by the pilaster's points
    # Without the wall's `proud` the same pixels fail the gate: the depth says they are off the plane.
    alpha, _ = wall_alpha(joined_labels, [replace(p, proud=None) for p in joined])
    assert alpha[inside].mean() < 0.05


# ------------------------------------------------- a wall ends where it ends


def _pier_room():
    """A pier's face on the left (2 m ahead, facing the camera), a back wall behind it, and on
    the right a wall running from the back wall towards the camera at 45 degrees, which the
    pier's plane, taken as infinite, passes through at column 300. The depth bends the right
    wall by 1.5 % (as it does a real one). Returns the labels, the geometry and the right
    wall's first column."""
    h, w, f, stride = 300, 400, 200.0, 2
    ys, xs = np.mgrid[0:h:stride, 0:w:stride]
    rx, ry = (xs - w / 2) / f, (ys - h / 2) / f
    z = np.where(xs < 120, 2000.0, np.where(xs < 220, 3000.0 / 1.1, 3000.0 / (1.0 + rx)))
    z = np.where(xs >= 220, z * (1.0 + 0.015 * np.sin(ys / 9.0)), z)
    with np.errstate(divide="ignore"):
        floor_z = np.where(ry > 0, 1200.0 / np.maximum(ry, 1e-9), np.inf)
    on_floor = floor_z < z
    z = np.where(on_floor, floor_z, z)
    pts = np.dstack([rx * z, ry * z, z]).astype(np.float32)
    labels = np.repeat(np.repeat(np.where(on_floor, FLOOR, WALL).astype(np.uint8), stride, 0), stride, 1)
    return labels, RoomGeometry(pts, np.ones(z.shape, bool), stride, f), 220


def _pier(planes):
    return max((p for p in planes if p.kind == "wall"), key=lambda p: int(p.support[:, :120].sum()))


def test_a_walls_plane_that_crosses_another_wall_takes_none_of_it(monkeypatch):
    # The owner's room of 2026-12-08: a 24 px strip of the right wall, floor to ceiling, was the
    # left pier's - its tile in its own grid down the middle of that wall, a bare patch at its foot.
    labels, geo, right = _pier_room()
    monkeypatch.setenv("MARBLE_WALL_CROSSINGS", "off")
    before = _pier(layout.fit_room_planes(labels, geo))
    assert before.support[:, right:].sum() > 100  # reproduced: the pier's support on the right wall
    monkeypatch.delenv("MARBLE_WALL_CROSSINGS")
    planes = layout.fit_room_planes(labels, geo)
    pier = _pier(planes)
    assert not pier.support[:, right:].any()
    assert pier.support[:, :120].sum() == before.support[:, :120].sum()  # its own body untouched
    taken = before.support.copy()
    taken[:, :right] = False
    on_right = max((p for p in planes if p.kind == "wall"), key=lambda p: int(p.support[:, right:].sum()))
    assert on_right.support[taken].all()  # the strip is the right wall's again


def test_a_wall_keeps_a_piece_that_is_not_on_the_other_walls_plane():
    # Seen through an opening in another wall, a wall's piece has that wall all around it and is
    # metres behind its plane: it stays its own.
    h, w = 120, 200
    body, far = np.zeros((h, w), bool), np.zeros((h, w), bool)
    body[:, :60] = True
    far[40:80, 120:140] = True
    around = np.zeros((h, w), bool)
    around[:, 90:] = True
    around &= ~far
    z = np.where(far, 6000.0, 3000.0).astype(np.float32)
    pts = np.dstack([np.zeros_like(z), np.zeros_like(z), z])
    pix = layout._PixelPoints(RoomGeometry(pts, np.ones((h, w), bool), 1, 300.0), (h, w))
    a = layout._Fit(np.array([0.0, 0.0, 1.0]), 6000.0, 0.03)
    b = layout._Fit(np.array([0.0, 0.0, 1.0]), 3000.0, 0.03)
    out = layout._whole_walls([body | far, around], [a, b], pix, np.ones((h, w), bool))
    assert (out[0] == (body | far)).all() and (out[1] == around).all()



# ---------------------------------------------------------------- a wall's band has a floor in mm
# (MARBLE_WALL_MIN_BAND: a share of the plane's distance is nothing for a wall the camera stands beside)


def _near_wall_room(behind_mm=15.0):
    """A side wall 180 mm from the camera whose far half lies `behind_mm` behind its plane (the depth
    model's bend): the scene, the geometry, the side wall's pixels."""
    s = Scene(yaw_deg=0, pitch_deg=10, side_wall_x=-180.0, ceiling_y=-1200.0)
    geo = s.geometry(stride=4)
    side = s.part == s.SIDE
    far = side & (np.arange(s.w)[None, :] > np.nonzero(side.any(0))[0].mean())
    pts = geo.points.copy()
    pts[far[::4, ::4]] -= behind_mm * (s.R @ np.array([1.0, 0.0, 0.0])).astype(np.float32)
    return s, RoomGeometry(pts, geo.valid, geo.stride, geo.focal_px), side


def _side_wall(planes, side):
    return max((p for p in planes if p.kind == "wall"), key=lambda p: p.support[side].sum())


def test_a_wall_beside_the_camera_keeps_its_bent_half(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_MIN_BAND", "on")
    s, geo, side = _near_wall_room()
    planes = layout.fit_room_planes(s.labels, geo)
    wall = _side_wall(planes, side)
    assert wall.support[side].mean() > 0.95
    alpha = coverage.surface_alphas(s.image, s.labels, planes, s.f, geo)[wall.id]
    assert alpha[side].mean() > 0.95
    assert alpha[s.part == s.BACK].mean() < 0.01  # the wider band takes nothing of the back wall


@pytest.mark.parametrize("value", ["off", "0", "false", "no"])
def test_with_the_floor_off_the_band_is_a_share_of_the_distance(monkeypatch, value):
    monkeypatch.setenv("MARBLE_WALL_MIN_BAND", value)
    s, geo, side = _near_wall_room()
    wall = _side_wall(layout.fit_room_planes(s.labels, geo), side)
    assert wall.support[side].mean() < 0.6  # today: 0.49, the near half is lost
    assert wall.band * wall.distance < 10.0


def test_the_floor_is_capped_for_a_plane_through_the_camera(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_MIN_BAND", "on")
    fits = [layout._Fit(np.array([1.0, 0.0, 0.0]), 20.0, 0.0375), layout._Fit(np.array([0.0, 0.0, 1.0]), 4000.0, 0.0375)]
    out = layout._with_min_band(fits)
    assert out[0].band == layout.WALL_MIN_BAND_CAP  # 40 / 20 would be 2.0
    assert out[1].band == 0.0375  # 40 mm is under 3.75 % of 4 m: unchanged
