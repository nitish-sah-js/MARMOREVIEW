"""The faces of an object the customer clads (`app.pipeline.faces`), against a ray-cast
box whose every face, plane and edge is known."""
import cv2
import numpy as np
import pytest
from scipy import ndimage

from app.pipeline import faces

from . import synthetic as syn

BOX = (700.0, 1300.0, 1800.0, 2300.0, 700.0)  # x0, x1, z0, z1, top (room frame, mm)


@pytest.fixture(scope="module")
def scene():
    s = syn.Scene(yaw_deg=-20, obj=BOX)
    box = s.obj_axis >= 0
    for a in range(3):  # the test means something only if every face is well in view
        assert (s.obj_axis == a).sum() > 0.03 * box.sum()
    return s


def _true_axis(s, normal) -> int:
    return max(range(3), key=lambda a: abs(float(normal @ (s.R @ np.eye(3)[a]))))


def _angle(s, normal) -> float:
    a = _true_axis(s, normal)
    return float(np.degrees(np.arccos(min(1.0, abs(float(normal @ (s.R @ np.eye(3)[a])))))))


def _iou(a, b) -> float:
    return float((a & b).sum() / max((a | b).sum(), 1))


def test_a_box_splits_into_its_three_faces(scene):
    s = scene
    out = faces.split_faces((s.obj_axis >= 0).astype(np.float32), s.geometry(stride=4), s.down)
    assert len(out) == 3
    assert sorted(f.role for f in out) == ["front", "side", "top"]
    assert {_true_axis(s, f.normal) for f in out} == {0, 1, 2}
    for k, f in enumerate(out):
        assert _angle(s, f.normal) < 3.0
        assert _iou(f.alpha >= 0.5, s.obj_axis == _true_axis(s, f.normal)) > 0.95
        assert f.convex_with == {0, 1, 2} - {k}
    top = next(f for f in out if f.role == "top")
    assert _true_axis(s, top.normal) == 1


def test_the_faces_partition_the_selection(scene):
    s = scene
    sel = (s.obj_axis >= 0).astype(np.float32)
    out = faces.split_faces(sel, s.geometry(stride=4), s.down)
    total = np.sum([f.alpha for f in out], axis=0)
    assert np.abs(total - sel).max() < 0.02
    assert max(float(f.alpha.max()) for f in out) <= 1.0


def test_the_seams_are_the_true_edges(scene):
    # A pixel given to the wrong face lies on the edge between the two faces, within 1 px.
    s = scene
    out = faces.split_faces((s.obj_axis >= 0).astype(np.float32), s.geometry(stride=4), s.down)
    box = s.obj_axis >= 0
    for f in out:
        truth = s.obj_axis == _true_axis(s, f.normal)
        wrong = ((f.alpha >= 0.5) != truth) & box
        edge = ndimage.distance_transform_edt(truth) + ndimage.distance_transform_edt(~truth & box) - 1
        assert not wrong.any() or edge[wrong].max() <= 1.0


def test_a_flat_wall_is_one_plane():
    s = syn.Scene()
    sel = np.zeros(s.part.shape, bool)
    sel[60:200, 250:600] = True
    sel &= s.wall
    assert faces.split_faces(sel.astype(np.float32), s.geometry(stride=4), s.down) == []


def test_a_plate_on_a_face_is_part_of_that_face(scene):
    # A flush plate 50 mm proud of the front (as on a real cistern box): not a fourth face.
    s = scene
    geo = s.geometry(stride=4)
    front = next(f for f in faces.split_faces((s.obj_axis >= 0).astype(np.float32), geo, s.down)
                 if f.role == "front")
    m = front.alpha[::geo.stride, ::geo.stride][:geo.valid.shape[0], :geo.valid.shape[1]] >= 0.5
    ys, xs = np.nonzero(m)
    cy, cx = int(np.median(ys)), int(np.median(xs))
    patch = np.zeros_like(m)
    patch[cy - 6:cy + 6, cx - 6:cx + 6] = True
    patch &= m
    assert patch.sum() > 50
    geo.points[patch] = geo.points[patch] - 50.0 * front.normal.astype(np.float32)
    out = faces.split_faces((s.obj_axis >= 0).astype(np.float32), geo, s.down)
    assert len(out) == 3
    new_front = next(f for f in out if f.role == "front")
    on_plate = np.kron(patch, np.ones((geo.stride, geo.stride), bool))[:s.h, :s.w]
    assert new_front.alpha[on_plate].min() > 0.99


def test_noisy_depth_still_gives_three_faces(scene):
    s = scene
    geo = s.geometry(stride=4, noise=0.002, smooth=0.01, seed=3)
    out = faces.split_faces((s.obj_axis >= 0).astype(np.float32), geo, s.down)
    assert len(out) == 3
    for f in out:
        assert _angle(s, f.normal) < 3.0
        assert _iou(f.alpha >= 0.5, s.obj_axis == _true_axis(s, f.normal)) > 0.9


def test_missing_depth_inside_a_face_belongs_to_that_face(scene):
    s = scene
    geo = s.geometry(stride=4)
    side_px = s.obj_axis == 0
    gside = side_px[::geo.stride, ::geo.stride][:geo.valid.shape[0], :geo.valid.shape[1]]
    ys, xs = np.nonzero(gside)
    cy, cx = int(np.median(ys)), int(np.median(xs))
    hole = np.zeros_like(gside)
    hole[cy - 3:cy + 3, cx - 2:cx + 2] = True
    hole &= gside
    geo.valid[hole] = False
    out = faces.split_faces((s.obj_axis >= 0).astype(np.float32), geo, s.down)
    side = next(f for f in out if _true_axis(s, f.normal) == 0)
    in_hole = np.kron(hole, np.ones((geo.stride, geo.stride), bool))[:s.h, :s.w] & side_px
    assert side.alpha[in_hole].min() > 0.99


def test_same_input_same_faces(scene):
    s = scene
    sel = (s.obj_axis >= 0).astype(np.float32)
    a = faces.split_faces(sel, s.geometry(stride=4), s.down)
    b = faces.split_faces(sel, s.geometry(stride=4), s.down)
    assert len(a) == len(b)
    for x, y in zip(a, b):
        assert np.array_equal(x.alpha, y.alpha) and np.array_equal(x.normal, y.normal)


def test_a_concave_corner_keeps_each_face_on_its_side():
    # The floor in front of a wall: a concave edge. Taking the farther plane there (right
    # for a box's convex corner) would hand the floor to the wall.
    s = syn.Scene()
    sel = np.zeros(s.part.shape, bool)
    rows = np.nonzero(s.wall.any(1))[0]
    bottom = int(rows.max())
    sel[bottom - 120:bottom + 120, 300:650] = True
    sel &= s.wall | s.floor
    assert (sel & s.wall).sum() > 0.2 * sel.sum() and (sel & s.floor).sum() > 0.2 * sel.sum()
    out = faces.split_faces(sel.astype(np.float32), s.geometry(stride=4), s.down)
    assert len(out) == 2
    for f in out:
        assert not f.convex_with
    floor = next(f for f in out if f.role == "top")
    wall = next(f for f in out if f.role != "top")
    assert _iou(floor.alpha >= 0.5, sel & s.floor) > 0.95
    assert _iou(wall.alpha >= 0.5, sel & s.wall) > 0.95


def test_a_face_without_a_valid_quad_is_no_face(scene):
    s = scene
    sel = (s.obj_axis >= 0).astype(np.float32)
    not_level = lambda n, d, m: abs(float(n @ s.down)) < 0.9  # noqa: E731
    out = faces.split_faces(sel, s.geometry(stride=4), s.down, usable=not_level)
    assert len(out) == 2
    assert all(f.role != "top" for f in out)
    assert np.abs(np.sum([f.alpha for f in out], axis=0) - sel).max() < 0.02


def test_no_points_no_faces(scene):
    s = scene
    geo = s.geometry(stride=4)
    geo.valid[:] = False
    assert faces.split_faces((s.obj_axis >= 0).astype(np.float32), geo, s.down) == []


# ---------------------------------------------------------------- stepped objects

LEDGE = (300.0, 700.0, 1950.0, 2300.0, 1000.0)  # beside BOX: 150 mm set back, 300 mm lower
LOW_LEDGE = (1300.0, 1800.0, 1950.0, 2300.0, 1000.0)  # on BOX's other side: its top is small in the picture


def _truth(s, box: int, axis: int) -> np.ndarray:
    return (s.obj_box == box) & (s.obj_axis == axis)


def _best(out, truth) -> tuple[float, object]:
    return max(((_iou(f.alpha >= 0.5, truth), f) for f in out), key=lambda x: x[0])


def test_a_ledge_beside_a_box_is_a_step_with_its_own_top():
    # Two parallel fronts 150 mm apart and two tops 300 mm apart: each a face on its own
    # plane. Merged into the front (as "a fixture on it"), the ledge was laid out on the
    # wrong plane by its whole depth.
    s = syn.Scene(yaw_deg=-20, obj=BOX, obj2=LEDGE)
    out = faces.split_faces((s.obj_axis >= 0).astype(np.float32), s.geometry(stride=4), s.down)
    roles = sorted(f.role for f in out)
    assert roles.count("front") == 1 and roles.count("step") == 1 and roles.count("top") == 2
    front = next(f for f in out if f.role == "front")
    step = next(f for f in out if f.role == "step")
    assert _iou(front.alpha >= 0.5, _truth(s, 0, 2)) > 0.95
    # (the ledge's own side is a strip three points wide: no face, it goes to the step)
    on_step = _truth(s, 1, 2)
    assert ((step.alpha >= 0.5) & on_step).sum() > 0.97 * on_step.sum()
    assert _iou(step.alpha >= 0.5, on_step | _truth(s, 1, 0)) > 0.95
    assert float(np.degrees(np.arccos(min(1.0, abs(float(front.normal @ step.normal)))))) < 1.0
    assert step.distance - front.distance == pytest.approx(150.0, abs=10.0)
    tops = sorted((f for f in out if f.role == "top"), key=lambda f: f.distance)
    assert tops[1].distance - tops[0].distance == pytest.approx(300.0, abs=10.0)
    assert _iou(tops[0].alpha >= 0.5, _truth(s, 0, 1)) > 0.95
    assert _iou(tops[1].alpha >= 0.5, _truth(s, 1, 1)) > 0.9
    total = np.sum([f.alpha for f in out], axis=0)
    assert np.abs(total - (s.obj_axis >= 0)).max() < 0.02


def test_an_inside_corner_between_faces_is_a_straight_seam():
    # The ledge's top meets the box's side at an inside (concave) corner: the seam is the
    # line where the two planes meet, not the point grid's stair-steps.
    s = syn.Scene(yaw_deg=-20, obj=BOX, obj2=LEDGE)
    out = faces.split_faces((s.obj_axis >= 0).astype(np.float32), s.geometry(stride=4), s.down)
    box = s.obj_axis >= 0
    top = _best(out, _truth(s, 1, 1))[1]
    side = _best(out, _truth(s, 0, 0))[1]
    k = np.ones((9, 9), np.uint8)
    near_seam = (cv2.dilate(_truth(s, 1, 1).astype(np.uint8), k) & cv2.dilate(_truth(s, 0, 0).astype(np.uint8), k)).astype(bool)
    # (not at the corner where the ledge's front meets them too: three faces, and a rule
    # for two)
    near_seam &= ~cv2.dilate(_truth(s, 1, 2).astype(np.uint8), np.ones((25, 25), np.uint8)).astype(bool)
    assert near_seam.sum() > 200
    for f, truth in ((top, _truth(s, 1, 1)), (side, _truth(s, 0, 0))):
        wrong = ((f.alpha >= 0.5) != truth) & box & near_seam
        edge = ndimage.distance_transform_edt(truth) + ndimage.distance_transform_edt(~truth & box) - 1
        assert not wrong.any() or edge[wrong].max() <= 1.5


def test_a_small_top_in_a_big_selection_is_still_a_face():
    # A face is judged by its real size: this top is well under 3 % of the selection (the
    # old cutoff), because the selection also holds the wall behind the object.
    s = syn.Scene(yaw_deg=-20, obj=BOX, obj2=LOW_LEDGE)
    sel = s.obj_axis >= 0
    sel[40:330, 120:700] |= s.wall[40:330, 120:700]
    truth = _truth(s, 1, 1)
    assert 0 < truth.sum() < 0.03 * sel.sum()
    out = faces.split_faces(sel.astype(np.float32), s.geometry(stride=4), s.down)
    iou, top = _best(out, truth)
    assert top.role == "top" and iou > 0.85


def test_the_selection_spilling_over_the_outline_is_not_a_face():
    # A few pixels of floor and wall around the box (a loose loop, a straightened edge):
    # a rim one point wide, never a face of its own.
    s = syn.Scene(yaw_deg=-20, obj=BOX)
    box = s.obj_axis >= 0
    loose = cv2.dilate(box.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(np.float32)
    out = faces.split_faces(loose, s.geometry(stride=4), s.down)
    assert sorted(f.role for f in out) == ["front", "side", "top"]


def test_a_bent_wall_is_one_plane():
    # The depth model bends a flat wall by centimetres: its far end is "set back", but
    # without a jump - not a step.
    s = syn.Scene()
    sel = np.zeros(s.part.shape, bool)
    sel[40:230, 150:800] = True
    sel &= s.wall
    for seed in range(3):
        geo = s.geometry(stride=4, smooth=0.02, seed=seed)
        assert faces.split_faces(sel.astype(np.float32), geo, s.down) == []


def test_faces_are_squared_to_gravity():
    # A small face's free fit tilts with its points' noise (a real box's top came out
    # 14 deg off level): what is built square is fitted square.
    s = syn.Scene(yaw_deg=-20, obj=BOX)
    geo = s.geometry(stride=4, noise=0.003, seed=5)
    out = faces.split_faces((s.obj_axis >= 0).astype(np.float32), geo, s.down)
    assert len(out) == 3
    for f in out:
        c = abs(float(f.normal @ s.down))
        assert c == pytest.approx(1.0 if f.role == "top" else 0.0, abs=1e-6)
    free = faces.split_faces((s.obj_axis >= 0).astype(np.float32), geo, None)
    assert len(free) == 3  # without gravity the faces are still found, as fitted


def _rows_on_the_edge(alpha_front, truth_front, truth_back) -> float:
    """Of the picture rows the edge between two faces crosses, the share on which the
    front face is drawn to within 1.5 px of where it truly ends."""
    drawn = alpha_front >= 0.5
    good = total = 0
    for y in range(truth_front.shape[0]):
        xs = np.nonzero(truth_front[y])[0]
        if not len(xs) or not truth_back[y, min(xs.max() + 1, truth_front.shape[1] - 1)]:
            continue  # the front does not end on the face behind in this row
        total += 1
        dx = np.nonzero(drawn[y])[0]
        good += bool(len(dx)) and abs(int(dx.max()) - int(xs.max())) <= 1.5
    assert total > 60
    return good / total


def test_the_edge_where_one_face_hides_another_is_straight():
    """A box in front of a ledge: the box's front ends on its own edge, with the ledge's
    front showing behind it. No two planes meet there, so the boundary came from the depth
    grid alone - a ragged line down the middle of the tiling (seen on a real pilaster).
    It is the box's edge in the photo: straight."""
    s = syn.Scene(yaw_deg=-20, obj=BOX, obj2=LOW_LEDGE)
    sel = (s.obj_axis >= 0).astype(np.float32)
    geo = s.geometry(stride=4, noise=0.004, smooth=0.01, seed=2)
    front, step = _truth(s, 0, 2), _truth(s, 1, 2)
    assert (cv2.dilate(front.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & step).sum() > 60

    ragged = faces.split_faces(sel, geo, s.down)
    straight = faces.split_faces(sel, geo, s.down, image_bgr=s.image)
    rough = _rows_on_the_edge(_best(ragged, front)[1].alpha, front, step)
    clean = _rows_on_the_edge(_best(straight, front)[1].alpha, front, step)
    assert rough < 0.7  # the depth grid's own boundary wanders
    assert clean > 0.9  # (not all: at its top the edge meets the box's top too)
    # still one partition of the selection
    assert np.abs(np.sum([f.alpha for f in straight], axis=0) - sel).max() < 0.02


PILASTER = (-1400.0, -1310.0, 3085.0, 3200.0, -3000.0)  # 90 mm wide, 115 mm deep, in the corner of two walls


def _pilaster():
    s = syn.Scene(yaw_deg=5, pitch_deg=8, wall_z=3200.0, side_wall_x=-1400.0, obj=PILASTER)
    sel = (s.part == s.SIDE) | (s.obj_axis >= 0)  # the wall and the pilaster in its corner, as one selection
    assert (s.obj_axis == 2).sum() > 5000 and (s.obj_axis == 0).sum() > 2000  # its front and its side are in view
    return s, sel


def test_a_narrow_pilaster_in_a_corner_keeps_its_front():
    # A real room (a wall and the pilaster in its corner, clad together): the pilaster's
    # front is 90 mm wide and has a face on each side - the wall, and its own side. Each
    # of them had taken the points within its band along the shared edge, what was left
    # of the front measured 59 mm, and it was dropped as a sliver: the wall's tile ran
    # flat across it.
    s, sel = _pilaster()
    front = s.obj_axis == 2
    out = faces.split_faces(sel.astype(np.float32), s.geometry(stride=3), s.down)
    assert len(out) == 3
    found = max(out, key=lambda f: _iou(f.alpha >= 0.5, front))
    assert _true_axis(s, found.normal) == 2
    assert _iou(found.alpha >= 0.5, front) > 0.9
    wall = max(out, key=lambda f: float(f.alpha.sum()))
    assert _iou(wall.alpha >= 0.5, s.part == s.SIDE) > 0.98  # the wall stops at the pilaster


def test_a_narrow_face_between_two_neighbours_is_not_a_fixture_on_one():
    # From above: a wall (z = 1000), a pilaster's front at 90 deg to it (x = 500, 87 mm
    # wide) and the pilaster's side, parallel to the wall and 110 mm in front of it.
    # Nearly every point beside the front is within reach of two planes and has no label;
    # the only labelled ones are one column of the side's. Judged by those alone the front
    # was "surrounded by the side" and dropped as a fixture on it (a real room: 19 labelled
    # points of one neighbour to 8 of the other, among 519 beside the front).
    rows, cols, band = 40, np.arange(60), 14.0
    x = np.where(cols < 40, 500.0 - 12.5 * (40 - cols), np.where(cols < 47, 500.0, 500.0 + 30.0 * (cols - 46)))
    z = np.where(cols < 40, 1000.0, np.where(cols < 47, 1000.0 - 12.5 * (cols - 39), 890.0))
    pts = np.stack([np.tile(x, (rows, 1)), np.tile(12.5 * np.arange(rows)[:, None], (1, 60)), np.tile(z, (rows, 1))], -1)
    inside = np.ones((rows, 60), bool)
    idx = np.argwhere(inside)
    wall, side, front = (np.array([0.0, 0.0, 1.0]), 1000.0), (np.array([0.0, 0.0, 1.0]), 890.0), (np.array([1.0, 0.0, 0.0]), 500.0)
    grid = faces._grid_labels(inside, inside, idx, pts.reshape(-1, 3), [wall, side, front], band)
    assert (grid[:, 30] == 0).all() and (grid[:, 55] == 1).all()
    assert (grid[:, 42:46] == 2).all()  # the front's own points keep their face
