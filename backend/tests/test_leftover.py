import dataclasses
import json

import cv2
import numpy as np
import pytest

from app import storage
from app.pipeline import clad, coverage, layout, leftover, level, scan, straighten
from app.pipeline.depth import RoomGeometry
from app.pipeline.labels import FLOOR, OBJECT, WALL
from app.pipeline.scan import ScanSurface
from app.services import drawing

from . import synthetic as syn


def _surface(alpha, kind="wall"):
    return ScanSurface("wall-1", kind, "Wall 1", None, (0.0, 0.0), alpha.astype(np.float32))


def _labels():
    lab = np.full((400, 600), WALL, np.uint8)
    lab[300:] = FLOOR
    return lab


def test_a_strip_of_wall_under_no_surface_is_bare():
    lab = _labels()
    tiled = np.zeros(lab.shape, bool)
    tiled[:300, :500] = True  # the last 100 columns of wall are under nothing
    bare = leftover.bare_wall(lab, [_surface(tiled)])
    assert bare[:300, 510:].mean() > 0.9 and not bare[:300, :500].any() and not bare[300:].any()
    assert leftover.bare_wall_share(lab, [_surface(tiled)]) == pytest.approx(100 / 600, abs=0.02)


def test_the_margin_beside_an_object_is_not_a_piece():
    lab = _labels()
    lab[100:200, 200:300] = OBJECT
    tiled = lab == WALL
    tiled[94:206, 194:306] = False  # a 6 px ring of wall left bare around the object
    assert not leftover.bare_wall(lab, [_surface(tiled)]).any()
    assert leftover.bare_wall_share(lab, [_surface(tiled)]) == 0.0


def test_no_wall_no_share():
    lab = np.full((100, 100), FLOOR, np.uint8)
    assert leftover.bare_wall_share(lab, []) == 0.0


PILLAR = (900.0, 1020.0, 2600.0, 3000.0, -2000.0)  # 120 mm wide, 400 mm deep, on the back wall, floor to above the view
LOW_BOX = (900.0, 1020.0, 2600.0, 3000.0, 700.0)   # the same, 700 mm tall
SLIM = (900.0, 960.0, 2900.0, 3000.0, -2000.0)     # 2.3 % of the wall's pixels: moved, it is too small to be found as a wall


def _room(box, **kw):
    """A back wall 3 m away, a side wall, a ceiling, and a box on the back wall that the label model calls wall."""
    s = syn.Scene(yaw_deg=0, pitch_deg=5, wall_z=3000.0, ceiling_y=-1300.0, side_wall_x=-1500.0, obj=box, **kw)
    labels = s.labels.copy()
    labels[s.part == s.OBJ] = WALL
    return s, labels, s.geometry(stride=4)


def _judged(s, labels, geo):
    planes = layout.fit_room_planes(labels, geo)
    alphas = coverage.surface_alphas(s.image, labels, planes, s.f, geo)
    surfaces = scan._surfaces(s.image, planes, alphas, s.f)
    pieces = leftover.judge(s.image, labels, planes, surfaces, geo)
    assert {p.reason for p in pieces} <= set(leftover.REASONS)
    return pieces, planes, surfaces


def test_a_deep_pillar_the_label_model_calls_wall_has_two_faces():
    s, labels, geo = _room(PILLAR)
    pieces, _, _ = _judged(s, labels, geo)
    pillar = s.part == s.OBJ
    piece = max(pieces, key=lambda p: (p.mask & pillar).sum())
    assert piece.reason == "clad" and sorted(f.role for f in piece.faces) == ["front", "side"]
    assert (piece.mask & pillar).sum() > 0.8 * pillar.sum()


def test_a_low_box_stays_bare_and_says_why():
    s, labels, geo = _room(LOW_BOX)
    pieces, _, _ = _judged(s, labels, geo)
    box = s.part == s.OBJ
    assert [p.reason for p in pieces if (p.mask & box).sum() > 0.5 * p.mask.sum()] == ["low"]


def test_without_a_floor_nothing_is_judged_a_face():
    s, labels, geo = _room(PILLAR)
    planes = [p for p in layout.fit_room_planes(labels, geo) if p.kind != "floor"]
    alphas = coverage.surface_alphas(s.image, labels, planes, s.f, geo)
    pieces = leftover.judge(s.image, labels, planes, scan._surfaces(s.image, planes, alphas, s.f), geo)
    assert pieces and {p.reason for p in pieces} == {"no_floor"}


def test_a_piece_behind_a_walls_plane_is_beyond():
    # (PILLAR moved the same way is 7 % of the wall's points and becomes a wall of its own, 400 mm behind: not bare)
    s, labels, geo = _room(SLIM)
    pillar = s.part == s.OBJ
    pts = geo.points.copy()
    g = pillar[::4, ::4]
    pts[g] *= (3400.0 / np.abs(pts[g] @ s.wall_normal))[:, None]  # along each ray, onto a plane 400 mm behind the back wall
    pieces, _, _ = _judged(s, labels, RoomGeometry(pts, geo.valid, geo.stride, geo.focal_px))
    assert [p.reason for p in pieces if (p.mask & pillar).sum() > 0.5 * p.mask.sum()] == ["beyond"]


def test_a_piece_with_no_points_says_no_depth():
    s, labels, geo = _room(PILLAR)
    valid = geo.valid.copy()
    valid[(s.part == s.OBJ)[::4, ::4]] = False
    pieces, _, _ = _judged(s, labels, RoomGeometry(geo.points, valid, geo.stride, geo.focal_px))
    assert "no_depth" in {p.reason for p in pieces}


def _hole_in_the_back_wall(cols=(250, 450)):
    """The room of LOW_BOX with 350 x 200 px of the back wall (1.5 m tall, well away from the box and the
    wall's edges) under no surface: the planes are the ones fitted on the true points, the surfaces are
    cut there by hand, so `judge` is given a bare piece the scan would not have left."""
    s, labels, geo = _room(LOW_BOX)
    planes = layout.fit_room_planes(labels, geo)
    alphas = coverage.surface_alphas(s.image, labels, planes, s.f, geo)
    surfaces = scan._surfaces(s.image, planes, alphas, s.f)
    hole = np.zeros(labels.shape, bool)
    hole[150:500, cols[0]:cols[1]] = True
    assert (s.part[hole] == s.BACK).all()
    cut = [dataclasses.replace(sf, alpha=np.where(hole, 0.0, sf.alpha).astype(np.float32)) for sf in surfaces]
    return s, labels, geo, planes, cut, hole


def _the_piece_in(pieces, hole):
    inside = [p for p in pieces if (p.mask & hole).sum() > 0.5 * p.mask.sum()]
    assert len(inside) == 1
    return inside[0]


def test_a_flat_piece_on_its_walls_plane_is_on_wall():
    s, labels, geo, planes, cut, hole = _hole_in_the_back_wall()
    piece = _the_piece_in(leftover.judge(s.image, labels, planes, cut, geo), hole)
    assert piece.reason == "on_wall" and piece.faces == []


def _on_plane(s, geo, hole, normal_room, offset_mm):
    """The room's points with those under `hole` moved along their rays onto the plane
    {X (room frame, the camera at the origin) : normal_room @ X == offset_mm}."""
    pts = geo.points.copy()
    g = hole[::4, ::4]
    ys, xs = np.nonzero(g)
    rays_cam = np.stack([xs * 4.0, ys * 4.0, np.ones(len(xs))], -1) @ np.linalg.inv(s.K).T
    t = offset_mm / (rays_cam @ s.R @ np.asarray(normal_room, np.float64))
    assert (t > 0).all()
    pts[g] = rays_cam * t[:, None]
    return RoomGeometry(pts, geo.valid, geo.stride, geo.focal_px)


def _judged_hole(geo_of):
    s, labels, geo, planes, cut, hole = _hole_in_the_back_wall(cols=(540, 690))
    pieces = leftover.judge(s.image, labels, planes, cut, geo_of(s, geo, hole))
    assert {p.reason for p in pieces} <= set(leftover.REASONS)
    return _the_piece_in(pieces, hole)


def test_not_a_box_comes_after_not_flat_in_the_reasons():
    keys = list(leftover.REASONS)
    assert keys.index("not_a_box") == keys.index("not_flat") + 1


def test_a_box_far_before_the_wall_is_not_a_box():
    # two faces, but the pillar is moved along its rays to 0.6 of its distance: its front stands
    # 1.2 m before the back wall, and BOX_REACH_MM is 1 m
    s, labels, geo = _room(PILLAR)
    pillar = s.part == s.OBJ
    pts = geo.points.copy()
    pts[pillar[::4, ::4]] *= 0.6
    pieces, _, _ = _judged(s, labels, RoomGeometry(pts, geo.valid, geo.stride, geo.focal_px))
    piece = max(pieces, key=lambda p: (p.mask & pillar).sum())
    assert piece.reason == "not_a_box" and piece.faces == []


def test_a_piece_on_the_far_side_of_the_camera_from_a_side_wall_is_not_a_box():
    # one flat piece on a plane parallel to the side wall, right of the camera: before the back wall,
    # and "nearer than the side wall's plane" only because n @ X is negative there
    piece = _judged_hole(lambda s, geo, hole: _on_plane(s, geo, hole, [1.0, 0.0, 0.0], 500.0))
    assert piece.reason == "not_a_box" and piece.faces == []


def test_a_piece_30_degrees_off_its_wall_is_not_a_box():
    a = np.radians(30.0)
    piece = _judged_hole(lambda s, geo, hole: _on_plane(s, geo, hole, [np.sin(a), 0.0, np.cos(a)],
                                                        2600.0 * np.cos(a)))
    assert piece.reason == "not_a_box" and piece.faces == []


def test_a_piece_spread_over_more_than_a_boxs_depth_is_not_a_box():
    s, labels, geo = _room(PILLAR)
    pillar = (s.part == s.OBJ)[::4, ::4]
    pts = geo.points.copy()
    cells = np.argwhere(pillar)[::12]  # one in twelve of the pillar's points lands 2 m behind the wall
    for i, j in cells:
        pts[i, j] *= (5000.0 / abs(pts[i, j] @ s.wall_normal))
    pieces, _, _ = _judged(s, labels, RoomGeometry(pts, geo.valid, geo.stride, geo.focal_px))
    piece = max(pieces, key=lambda p: (p.mask & (s.part == s.OBJ)).sum())
    assert piece.reason == "not_a_box" and piece.faces == []


def test_a_flat_piece_proud_of_its_wall_is_one_face():
    s, labels, geo, planes, cut, hole = _hole_in_the_back_wall()
    pts = geo.points.copy()
    g = hole[::4, ::4]
    pts[g] *= (2600.0 / np.abs(pts[g] @ s.wall_normal))[:, None]  # along each ray, onto a plane 400 mm before the back wall
    pieces = leftover.judge(s.image, labels, planes, cut, RoomGeometry(pts, geo.valid, geo.stride, geo.focal_px))
    piece = _the_piece_in(pieces, hole)
    assert piece.reason == "clad" and [f.role for f in piece.faces] == ["front"]
    face = piece.faces[0]
    assert face.alpha.dtype == np.float32 and np.array_equal(face.alpha, piece.mask.astype(np.float32))
    assert np.degrees(np.arccos(abs(face.normal @ s.wall_normal))) < 3.0
    assert face.distance == pytest.approx(2600.0, abs=30.0)


def test_without_a_wall_plane_nothing_is_judged_a_face():
    s, labels, geo = _room(PILLAR)
    planes = [p for p in layout.fit_room_planes(labels, geo) if p.kind != "wall"]
    alphas = coverage.surface_alphas(s.image, labels, planes, s.f, geo)
    pieces = leftover.judge(s.image, labels, planes, scan._surfaces(s.image, planes, alphas, s.f), geo)
    assert pieces and {p.reason for p in pieces} == {"no_wall"}


def test_the_one_face_piece_is_laid_as_a_box():
    s, labels, geo, planes, cut, hole = _hole_in_the_back_wall()
    pts = geo.points.copy()
    g = hole[::4, ::4]
    pts[g] *= (2600.0 / np.abs(pts[g] @ s.wall_normal))[:, None]
    before = [x.id for x in cut]
    pieces = leftover.tile_leftovers(s.image, labels, planes, cut,
                                     RoomGeometry(pts, geo.valid, geo.stride, geo.focal_px))
    piece = _the_piece_in(pieces, hole)
    added = [x for x in cut if x.id not in before]
    assert len(added) == 1 and added[0].group == "box-1" and piece.group == "box-1"
    assert added[0].label == "Box 1 front" and added[0].source == "scan" and added[0].kind == "wall"
    assert (added[0].alpha[hole] >= 0.5).mean() > 0.9


def _scan(s, labels, geo):
    return scan.scan_room(s.image, labels.copy(), geo, s.f, None, None)


def _tiled(room_scan, mask, kind="wall"):
    alpha = np.zeros(mask.shape, np.float32)
    for x in room_scan.surfaces:
        if x.kind == kind:
            alpha = np.maximum(alpha, x.alpha)
    return float(alpha[mask].mean())


def test_the_scan_clads_a_deep_pillar(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    pillar = s.part == s.OBJ
    box = [x for x in out.surfaces if x.group == "box-1"]
    assert sorted(x.label for x in box) == ["Box 1 front", "Box 1 side"]
    assert all(x.source == "scan" and x.kind == "wall" for x in box)
    assert _tiled(out, pillar) > 0.9
    # Which of the two is called "front" is the larger one (`faces._roles`), and here they are 22,281 and
    # 21,506 px: so it is the faces that are checked, each true face by one of them.
    for axis in (0, 2):
        true = (s.obj_axis == axis) & pillar
        assert max(((x.alpha >= 0.5) & true).sum() for x in box) > 0.9 * true.sum(), axis
    assert [d for d in out.leftovers if d["group"] == "box-1"][0]["reason"] == "clad"
    assert leftover.bare_wall_share(out.labels, out.surfaces) < 0.01
    assert _tiled(out, s.part == s.BACK) > 0.99 and _tiled(out, s.part == s.FLOOR_, "floor") > 0.99  # the room around it is as it was


def test_the_scan_clads_the_pillar_when_the_switch_is_not_set(monkeypatch):
    monkeypatch.delenv("MARBLE_WALL_LEFTOVERS", raising=False)  # on by default since the gate
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    assert {x.group for x in out.surfaces if x.group} == {"box-1"}
    assert out.version == scan.SCAN_VERSION


@pytest.mark.parametrize("value", ["off", "0", "false", "no"])
def test_with_the_switch_off_the_pillar_is_bare_and_reported(monkeypatch, value):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", value)
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    assert not [x for x in out.surfaces if x.group]
    assert _tiled(out, s.part == s.OBJ) < 0.2
    assert "untiled" in {d["reason"] for d in out.leftovers}


def _boundary_share(out, geo, photo, drawn):
    """Of the pixels along the boundary between a box's faces and the plain walls and floor (within
    4 px of both, not an object), the share whose combined coverage 1 - (1 - a)(1 - b) is under 0.9:
    the line of photo that shows between them. `drawn`: the plain surfaces as the room view draws
    them (`drawing.drawn_outlines`), else as stored."""
    plain = [x for x in out.surfaces if x.kind in ("wall", "floor") and not x.group]
    box = np.maximum.reduce([x.alpha for x in out.surfaces if x.group])
    if drawn:
        floor = drawing.room_floor(out, geo)
        outlines = drawing.drawn_outlines(out, sorted(plain, key=drawing.render_key), photo,
                                          straighten.photo_lines(photo),
                                          level.wall_planes(out.surfaces, geo, floor.normal), geo)
        wall = np.max([outlines[x.id] for x in plain], 0)
    else:
        wall = np.max([x.alpha for x in plain], 0)
    near = np.ones((9, 9), np.uint8)
    zone = (cv2.dilate((box >= 0.5).astype(np.uint8), near).astype(bool)
            & cv2.dilate((wall >= 0.5).astype(np.uint8), near).astype(bool) & (out.labels != OBJECT))
    assert zone.sum() > 1000
    return float(((1 - (1 - box) * (1 - wall))[zone] < 0.9).mean())


def test_a_scan_made_box_is_laid_like_a_hand_made_one(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    faces = [x for x in out.surfaces if x.group == "box-1"]
    total = np.sum([x.alpha for x in faces], 0)
    soft = (total > 0) & (total < 1)
    assert soft.sum() > 500  # straightened and anti-aliased: the label map's own outline is 0 % soft
    assert total.max() <= 1.0 + 1e-5  # the faces partition the selection
    assert all(((x.alpha > 0) & (out.labels == OBJECT)).sum() == 0 for x in faces)


def test_the_line_of_photo_beside_a_scan_made_box(monkeypatch):
    # Measured on the pillar scene (the label map's outline is perfect here, so the real rooms' 17-21 %
    # is not): as stored, the plain walls reach the box (`clad.reach_under`: 9.0 % -> 0.9 %); as drawn,
    # `drawing.drawn_outlines` redraws each plain wall's edge straight on the photo's line, SAFE_PX
    # inside the wall, and the box's own straightened edge is SAFE_PX inside the box: 31 %, the same
    # as for a hand-made box in this scene (33 %). That is `straighten`'s, not this step's.
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    assert _boundary_share(out, geo, s.image, drawn=False) < 0.02
    assert _boundary_share(out, geo, s.image, drawn=True) < 0.40


def test_a_scan_made_boxs_wall_reaches_under_its_edge(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    box = np.maximum.reduce([x.alpha for x in out.surfaces if x.group])
    back = next(x for x in out.surfaces if x.kind == "wall" and not x.group and x.alpha[s.part == s.BACK].mean() > 0.9)
    u = level.UNDERLAP_PX
    for row in range(100, 600, 50):
        c = int(np.argmax(box[row] >= 0.5))  # the box's left edge on this row
        assert (back.alpha[row, c:c + u] == 1.0).all(), row  # the wall goes `UNDERLAP_PX` under it ...
        assert back.alpha[row, c + u + 3:c + u + 9].max() < 1e-3, row  # ... and no further
    assert ((back.alpha > 0) & (out.labels == OBJECT)).sum() == 0


def test_a_low_box_is_never_clad(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(LOW_BOX)
    out = _scan(s, labels, geo)
    assert not [x for x in out.surfaces if x.group] and "low" in {d["reason"] for d in out.leftovers}


def _five_pieces(real):
    """`judge` of the pillar scene, with the pillar's piece cut into five bands one above the other:
    five distinct pieces, each with its own mask and its faces cut to it."""
    def judge(*a, **k):
        pieces = real(*a, **k)
        whole = next(p for p in pieces if p.reason == "clad")
        rows = np.nonzero(whole.mask.any(1))[0]
        edges = np.linspace(rows[0], rows[-1] + 1, 6).astype(int)
        out = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            band = np.zeros_like(whole.mask)
            band[lo:hi] = whole.mask[lo:hi]
            out.append(leftover.Piece(band, "clad", [dataclasses.replace(f, alpha=f.alpha * band) for f in whole.faces]))
        return out
    return judge


def test_no_more_than_three_boxes(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(PILLAR)
    monkeypatch.setattr(leftover, "judge", _five_pieces(leftover.judge))
    pieces = leftover.tile_leftovers(s.image, labels.copy(), *_planes_and_surfaces(s, labels, geo), geo)
    assert len(pieces) == 5 and len({id(p) for p in pieces}) == 5 and len({id(p.mask) for p in pieces}) == 5
    assert [p.reason for p in pieces] == ["clad"] * leftover.MAX_BOXES + ["too_many"] * (5 - leftover.MAX_BOXES)
    assert [p.group for p in pieces] == ["box-1", "box-2", "box-3", None, None]
    assert all(p.faces == [] for p in pieces[3:])


def _planes_and_surfaces(s, labels, geo):
    planes = layout.fit_room_planes(labels, geo)
    alphas = coverage.surface_alphas(s.image, labels, planes, s.f, geo)
    return planes, scan._surfaces(s.image, planes, alphas, s.f)


def test_a_failure_after_the_first_box_is_in_leaves_the_scan_as_it_was(monkeypatch):
    s, labels, geo = _room(PILLAR)
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "off")
    without = _scan(s, labels, geo)
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    real = clad.add_clad
    calls = []

    def add_then_fail(*a, **k):
        real(*a, **k)  # the first box is in the surfaces, their alphas are cut ...
        calls.append(1)
        raise RuntimeError("no")  # ... and then the step fails

    monkeypatch.setattr(clad, "add_clad", add_then_fail)
    out = _scan(s, labels, geo)
    assert calls and out.status == "ok" and out.leftovers == []
    assert [x.id for x in out.surfaces] == [x.id for x in without.surfaces] and not [x for x in out.surfaces if x.group]
    for x, y in zip(out.surfaces, without.surfaces):
        assert np.array_equal(x.alpha, y.alpha), x.id
    assert np.array_equal(out.labels, without.labels)


def test_a_failure_in_the_leftover_step_does_not_fail_the_scan(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(PILLAR)

    def broken(*a, **k):
        raise RuntimeError("no")

    monkeypatch.setattr(leftover, "judge", broken)
    out = _scan(s, labels, geo)
    assert out.status == "ok" and out.leftovers == [] and [x.id for x in out.surfaces] == ["floor", "wall-1", "wall-2"]


def test_the_reasons_are_saved_with_the_scan(monkeypatch, tmp_path):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    monkeypatch.setattr(storage, "ROOT", tmp_path)
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    scan.save_scan("r1", out)
    assert scan.load_scan("r1").leftovers == out.leftovers


def test_a_scan_without_leftovers_loads_with_none(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "ROOT", tmp_path)
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    scan.save_scan("r1", out)
    path = tmp_path / "scans" / "r1" / "scan.json"
    for bad in (None, "x", 3, [1, "a"]):
        meta = json.loads(path.read_text(encoding="utf-8"))
        meta["leftovers"] = bad
        path.write_text(json.dumps(meta), encoding="utf-8")
        assert scan.load_scan("r1").leftovers == []
    meta = json.loads(path.read_text(encoding="utf-8"))
    del meta["leftovers"]
    path.write_text(json.dumps(meta), encoding="utf-8")
    assert scan.load_scan("r1").leftovers == []


def test_nothing_gains_tile_on_an_object(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(PILLAR)
    pillar = s.part == s.OBJ
    rows = np.nonzero(pillar.any(1))[0]
    labels[rows[0] : rows[0] + (rows[-1] - rows[0]) // 6][pillar[rows[0] : rows[0] + (rows[-1] - rows[0]) // 6]] = OBJECT
    out = _scan(s, labels, geo)
    assert [x for x in out.surfaces if x.group]  # still laid: the rest of the pillar is a piece
    for x in out.surfaces:
        assert ((x.alpha >= 0.5) & (out.labels == OBJECT)).sum() == 0, x.id


def test_the_leftovers_are_plain_json(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    assert out.leftovers == json.loads(json.dumps(out.leftovers))
    assert all(type(d["px"]) is int and all(type(v) is int for v in d["box"]) for d in out.leftovers)
