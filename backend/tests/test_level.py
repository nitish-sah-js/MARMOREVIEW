"""One datum for a room's walls, and no crack between them (`app.pipeline.level`)."""
import cv2
import numpy as np
import pytest

from app.pipeline import geometry, level, scan
from app.pipeline.layout import ScanPlane

from . import synthetic as syn


@pytest.fixture(scope="module")
def corner_room():
    """A back wall and a side wall meeting at a corner, both made by hand, each saved as
    the editor would: its own quad (the side wall's 15 % too large, as measured on a
    real room), its grid starting on that quad's corner (0, 0)."""
    s = syn.Scene(yaw_deg=30, side_wall_x=-2000.0)
    floor = ScanPlane("floor", "floor", s.down, s.cam_h, s.floor)
    walls = []
    for sid, mask, scale in (("wall-1", s.part == s.SIDE, 1.15), ("wall-2", s.part == s.BACK, 1.0)):
        pts = geometry.sample_points(s.points, np.isfinite(s.points).all(-1), 1, mask)
        normal, distance, _ = geometry.fit_plane(pts)
        plane = geometry.plane_from_fit(s.image, mask, "wall", s.f, normal, distance, down=s.down)
        assert plane is not None
        own = geometry.Plane(plane.quad, plane.width_mm * scale, plane.height_mm * scale)
        walls.append(scan.ScanSurface(sid, "wall", sid, own, (0.0, 0.0), mask.astype(np.float32), source="hand"))
    return s, floor, walls


def _height_on(s, plane, origin, X) -> float:
    """How far above a wall's grid origin the point X lies, along the wall (mm)."""
    K = geometry.intrinsics(s.f, s.w, s.h)
    return float(origin[1] - scan._plane_coords(plane, X, K)[1])


CORNER = np.array([-2000.0, 0.0, 5000.0])  # the side wall's x, the back wall's z (room frame)


def _on_corner(s, up: float) -> np.ndarray:
    """The point `up` mm above the floor on the line where the two walls meet."""
    return s.R @ (CORNER + np.array([0.0, s.cam_h - up, 0.0]))


def test_two_hand_made_walls_share_the_rooms_frame(corner_room):
    s, floor, walls = corner_room
    frames = level.wall_frames(walls, s.geometry(stride=4), floor, s.image)
    assert set(frames) == {"wall-1", "wall-2"}
    for up in (0.0, 600.0, 1500.0):
        X = _on_corner(s, up)
        # a joint `up` mm above the floor is at that height on both walls: one floor
        # line, and one scale (the side wall's own quad was 15 % too large)
        for w in walls:
            plane, origin = frames[w.id]
            assert _height_on(s, plane, origin, X) == pytest.approx(up, abs=5.0), (w.id, up)
    # ... where, each with its own quad and its grid on that quad's corner, they were apart
    saved = [_height_on(s, w.plane, w.offset_mm, _on_corner(s, 1500.0)) for w in walls]
    assert abs(saved[0] - saved[1]) > 50.0


def test_a_hand_made_wall_starts_on_its_corner_with_the_wall_on_its_left(corner_room):
    s, floor, walls = corner_room
    frames = level.wall_frames(walls, s.geometry(stride=4), floor, s.image)
    K = geometry.intrinsics(s.f, s.w, s.h)
    plane, origin = frames["wall-2"]  # the back wall: the side wall is on its left
    assert scan._plane_coords(plane, _on_corner(s, 0.0), K)[0] == pytest.approx(origin[0], abs=5.0)


def test_a_scanned_wall_is_in_the_same_frame_as_a_hand_made_one(corner_room):
    # one rule for every wall: who made it does not change where its joints are
    s, floor, walls = corner_room
    import dataclasses
    scanned = [dataclasses.replace(w, source="scan", offset_mm=(123.0, 456.0)) for w in walls]
    a = level.wall_frames(scanned, s.geometry(stride=4), floor, s.image)
    b = level.wall_frames(walls, s.geometry(stride=4), floor, s.image)
    for w in walls:
        assert np.allclose(a[w.id][0].quad, b[w.id][0].quad) and a[w.id][1] == pytest.approx(b[w.id][1])


def test_a_wall_whose_points_lean_is_held_upright(corner_room):
    """A wall's free plane fit leans a degree or two (a real one: 2.2 deg, its selection
    took in a pilaster). Seen at a grazing angle that lean was 45 mm of height at the
    corner. Bend the side wall's points by 2.5 deg: the joints still meet."""
    s, floor, walls = corner_room
    geo = s.geometry(stride=4)
    side = s.part == s.SIDE
    grid = side[::geo.stride, ::geo.stride][:geo.valid.shape[0], :geo.valid.shape[1]]
    n = s.R @ np.array([1.0, 0.0, 0.0])
    # push each of the wall's points along its normal by its height above the floor x tan(2.5 deg)
    up = s.cam_h - geo.points[grid] @ s.down.astype(np.float32)
    geo.points[grid] += np.outer(up * np.tan(np.radians(2.5)), n).astype(np.float32)
    planes = level.wall_planes(walls, geo)
    leaning = np.degrees(np.arcsin(abs(float(planes["wall-1"].normal @ s.down))))
    assert leaning > 1.5  # the free fit follows the lean
    upright = level.wall_planes(walls, geo, s.down)
    assert abs(float(upright["wall-1"].normal @ s.down)) < 1e-6
    frames = level.wall_frames(walls, geo, floor, s.image)
    K = geometry.intrinsics(s.f, s.w, s.h)
    base = scan._meet(upright["wall-1"], upright["wall-2"], floor)  # the corner, on the floor
    for up_mm in (600.0, 1500.0):
        X = base - up_mm * s.down
        for w in walls:
            plane, origin = frames[w.id]
            assert float(origin[1] - scan._plane_coords(plane, X, K)[1]) == pytest.approx(up_mm, abs=1.0), w.id


def test_no_floor_no_frame(corner_room):
    s, _, walls = corner_room
    assert level.wall_frames(walls, s.geometry(stride=4), None, s.image) == {}


def test_a_clad_objects_faces_are_not_walls_to_level(corner_room):
    s, floor, walls = corner_room
    import dataclasses
    face = dataclasses.replace(walls[0], group="box-1")
    assert set(level.wall_frames([face, walls[1]], s.geometry(stride=4), floor, s.image)) == {"wall-2"}


# ---------------------------------------------------------------- the crack between two walls

def _two_walls(gap: int):
    h, w = 200, 300
    a, b = np.zeros((h, w), np.float32), np.zeros((h, w), np.float32)
    a[20:180, 20:150 - gap // 2] = 1.0
    b[20:180, 150 + (gap - gap // 2):280] = 1.0
    return a, b


def _photo_left(a, b):
    """How much of the photo shows after the two are drawn one after the other."""
    return (1.0 - a) * (1.0 - b)


def test_the_strip_between_two_walls_is_closed():
    a, b = _two_walls(6)
    assert _photo_left(a, b)[40:160, 148:152].min() == 1.0  # the crack: bare photo
    out = level.join_walls({"wall-1": a, "wall-2": b}, {"wall-1"})
    assert _photo_left(out["wall-1"], out["wall-2"])[40:160, 140:160].max() < 0.02
    # nothing else moved
    assert np.array_equal(out["wall-1"][:, :130], a[:, :130])
    assert np.array_equal(out["wall-2"][:, 170:], b[:, 170:])
    # each half of the strip is its nearer wall's
    assert out["wall-2"][100, 152] > 0.9 and out["wall-2"][100, 147] < 0.1


def test_walls_the_scan_made_are_left_alone():
    # the strip between two scanned walls is the scan's margin around an object
    a, b = _two_walls(6)
    out = level.join_walls({"wall-1": a, "wall-2": b}, set())
    assert np.array_equal(out["wall-1"], a) and np.array_equal(out["wall-2"], b)


def test_an_object_between_two_walls_stays_untiled():
    a, b = _two_walls(6)
    pipe = np.zeros(a.shape, bool)
    pipe[:, 147:153] = True
    out = level.join_walls({"wall-1": a, "wall-2": b}, {"wall-1", "wall-2"}, blocked=pipe)
    assert np.array_equal(out["wall-1"], a) and np.array_equal(out["wall-2"], b)


def test_walls_far_apart_are_not_joined():
    a, b = _two_walls(60)
    out = level.join_walls({"wall-1": a, "wall-2": b}, {"wall-1"})
    assert np.array_equal(out["wall-1"], a) and np.array_equal(out["wall-2"], b)


def test_walls_that_already_meet_are_unchanged():
    a, b = _two_walls(0)
    out = level.join_walls({"wall-1": a, "wall-2": b}, {"wall-1"})
    assert np.array_equal(out["wall-1"], a) and np.array_equal(out["wall-2"], b)
    assert cv2.countNonZero((out["wall-1"] > 0).astype(np.uint8)) == cv2.countNonZero((a > 0).astype(np.uint8))


# ---------------------------------------------------------------- the seam on the corner

def _corner_columns(s, rows) -> dict[int, float]:
    """The picture column of the two walls' true corner on each of the given rows."""
    K = geometry.intrinsics(s.f, s.w, s.h)
    ups = np.linspace(-200.0, 2600.0, 5601)
    pts = np.array([_on_corner(s, u) for u in ups])
    px = (K @ pts.T).T
    px = px[:, :2] / px[:, 2:]
    return {int(r): float(px[int(np.argmin(np.abs(px[:, 1] - r))), 0]) for r in rows}


def _seam_columns(left: np.ndarray, right: np.ndarray, rows) -> dict[int, float]:
    """Where the wall drawn on top (`right`) begins, per row."""
    out = {}
    for r in rows:
        xs = np.nonzero(right[int(r)] >= 0.5)[0]
        if len(xs):
            out[int(r)] = float(xs.min())
    return out


def test_the_seam_between_two_walls_is_the_corner_of_their_planes(corner_room):
    """Two walls whose outlines meet 20 px off their corner (a rounded plaster corner: a
    real room's outlines met on one side of the cove, 26 px from where the planes do).
    Joints of the two walls coincide only on the planes' line, so a seam drawn off it
    shows every joint as a step. The seam is drawn on that line, and nothing of the
    photo shows through it."""
    s, floor, walls = corner_room
    geo = s.geometry(stride=4)
    side, back = walls
    true = _corner_columns(s, range(40, s.h - 40, 10))
    # the rows on which the corner is in the picture, with both walls beside it
    rows = [r for r, x in true.items() if 60 < x < s.w - 60
            and side.alpha[r, int(x) - 40:int(x) - 30].min() >= 0.5 and back.alpha[r, int(x) + 30:int(x) + 40].min() >= 0.5]
    assert len(rows) >= 14
    rows = rows[2:-2]  # not at the walls' own ends (the ceiling, the floor)
    true = {r: true[r] for r in rows}
    # the outlines meet 20 px to the right of the corner: the side wall drawn over the back wall
    yy, xx = np.mgrid[0:s.h, 0:s.w]
    line_x = np.interp(yy[:, 0], sorted(true), [true[r] for r in sorted(true)])[:, None]
    both = (side.alpha >= 0.5) | (back.alpha >= 0.5)
    moved_side = (both & (xx < line_x + 20)).astype(np.float32)
    moved_back = (both & (xx >= line_x + 20)).astype(np.float32)
    drawn = _seam_columns(moved_side, moved_back, rows)
    assert np.median([abs(drawn[r] - true[r]) for r in rows]) > 15

    import dataclasses
    moved = [dataclasses.replace(side, alpha=moved_side), dataclasses.replace(back, alpha=moved_back)]
    planes = level.wall_planes(moved, geo, s.down)
    out = level.corner_seams({"wall-1": moved_side, "wall-2": moved_back}, planes, geo, s.image.shape)
    seam = _seam_columns(out["wall-1"], out["wall-2"], rows)
    assert max(abs(seam[r] - true[r]) for r in rows) <= 1.5
    # watertight: drawn one after the other, no photo is left along the seam
    for r in rows:
        x = int(round(true[r]))
        assert _photo_left(out["wall-1"], out["wall-2"])[r, x - 6:x + 7].max() < 0.02
    # the walls are what they were away from the corner, and cover no more than before
    far = np.abs(xx - line_x) > 60
    assert np.array_equal(out["wall-1"][far], moved_side[far]) and np.array_equal(out["wall-2"][far], moved_back[far])
    assert not ((np.maximum(out["wall-1"], out["wall-2"]) > 0) & ~both).any()


def test_a_wall_takes_nothing_at_the_corner_where_it_has_a_doorway(corner_room, monkeypatch):
    """The side wall has a doorway right at the corner, and the back wall's outline begins 10 px
    on the side wall's side of the planes' line. Above the doorway the seam goes onto the line.
    Beside the doorway there is no side wall to have a seam with: the back wall keeps its
    pixels. On a real room the side wall's tile hung 40 px down the back wall's jamb, under its
    own lintel: the reach was measured all round, and it is across the seam."""
    s, floor, walls = corner_room
    geo = s.geometry(stride=4)
    side, back = walls
    true = _corner_columns(s, range(40, s.h - 40, 10))
    rows = sorted(r for r, x in true.items() if 60 < x < s.w - 60
                  and side.alpha[r, int(x) - 40:int(x) - 30].min() >= 0.5
                  and back.alpha[r, int(x) + 30:int(x) + 40].min() >= 0.5)[2:-2]
    yy, xx = np.mgrid[0:s.h, 0:s.w]
    line_x = np.interp(yy[:, 0], rows, [true[r] for r in rows])[:, None]
    both = (side.alpha >= 0.5) | (back.alpha >= 0.5)
    lintel = rows[len(rows) // 2]
    doorway = (yy >= lintel) & (xx > line_x - 150)
    moved_side = (both & (xx < line_x - 10) & ~doorway).astype(np.float32)
    moved_back = (both & (xx >= line_x - 10)).astype(np.float32)

    import dataclasses
    moved = [dataclasses.replace(side, alpha=moved_side), dataclasses.replace(back, alpha=moved_back)]
    planes = level.wall_planes(moved, geo, s.down)
    out = level.corner_seams({"wall-1": moved_side, "wall-2": moved_back}, planes, geo, s.image.shape)
    above = [r for r in rows if r < lintel - 10]
    seam = _seam_columns(out["wall-1"], out["wall-2"], above)
    assert max(abs(seam[r] - true[r]) for r in above) <= 1.5  # the corner above the doorway, as before
    below = yy >= lintel + 4
    assert not out["wall-1"][below & doorway].any()
    assert np.array_equal(out["wall-2"][below], moved_back[below])
    # `MARBLE_CLEAN_SEAMS=off`: the reach all round, as before (the rollback)
    monkeypatch.setenv("MARBLE_CLEAN_SEAMS", "off")
    off = level.corner_seams({"wall-1": moved_side, "wall-2": moved_back}, planes, geo, s.image.shape)
    assert (off["wall-1"][below & doorway] >= 0.5).sum() > 50


def test_walls_that_do_not_form_a_corner_keep_their_seam(corner_room):
    s, floor, walls = corner_room
    geo = s.geometry(stride=4)
    back = walls[1]
    yy, xx = np.mgrid[0:s.h, 0:s.w]
    on = back.alpha >= 0.5
    a, b = (on & (xx < 500)).astype(np.float32), (on & (xx >= 500)).astype(np.float32)  # one wall, in two pieces
    import dataclasses
    planes = level.wall_planes([dataclasses.replace(back, id="wall-1", alpha=a), dataclasses.replace(back, alpha=b)],
                               geo, s.down)
    out = level.corner_seams({"wall-1": a, "wall-2": b}, planes, geo, s.image.shape)
    assert np.array_equal(out["wall-1"], a) and np.array_equal(out["wall-2"], b)
