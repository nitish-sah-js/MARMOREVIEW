"""Room planes from labels + metric points, against ray-cast scenes with known geometry."""
import cv2
import numpy as np
import pytest

from app.pipeline import geometry, layout
from app.pipeline.labels import CEILING, COUNTERTOP, FLOOR, OBJECT, WALL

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
