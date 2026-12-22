import cv2
import numpy as np
import pytest

from app.pipeline import layout, pieces, scan
from app.pipeline.depth import RoomGeometry
from app.pipeline.labels import WALL

from . import synthetic as syn

H, W, F, STRIDE = 400, 600, 500.0, 4
SIDE = layout.ScanPlane("wall-1", "wall", np.array([-1.0, 0.0, 0.0]), 1000.0, np.zeros((H, W), bool))  # x = -1000
BACK = layout.ScanPlane("wall-2", "wall", np.array([0.0, 0.0, 1.0]), 3000.0, np.zeros((H, W), bool))   # z = 3000
FLOOR = layout.ScanPlane("floor", "floor", np.array([0.0, 1.0, 0.0]), 1500.0, np.zeros((H, W), bool))
CORNER = 133  # the column where the side wall meets the back wall
DOOR = (slice(100, 400), slice(200, 260))  # a doorway in the back wall, down to the photo's foot
SPECK = pieces.SPECK_FRAC * H * W  # 240 px


def _room():
    """A side wall and a back wall with a doorway; through the doorway the side wall's own plane
    goes on, so the scan gave the side wall what is seen there. Returns the alphas, and the masks."""
    side = np.zeros((H, W), bool)
    side[:, :CORNER] = True
    door = np.zeros((H, W), bool)
    door[DOOR] = True
    back = ~side & ~door
    return {"wall-1": (side | door).astype(np.float32), "wall-2": back.astype(np.float32)}, side, door, back


def test_a_piece_another_walls_tile_cuts_off_is_not_the_wall():
    alphas, side, door, back = _room()
    out, parted = pieces.one_piece_walls(alphas, [SIDE, BACK])
    assert not out["wall-1"][door].any()
    assert np.array_equal(out["wall-1"][side], alphas["wall-1"][side])
    assert np.array_equal(out["wall-2"], alphas["wall-2"])
    assert parted == [pieces.Parted("wall-1", "cut_off", int(door.sum()))]
    assert alphas["wall-1"][door].all()  # the alphas given are not changed in place


def test_the_dropped_pieces_soft_edge_goes_with_it():
    alphas, side, door, back = _room()
    soft = cv2.GaussianBlur(alphas["wall-1"], (0, 0), 1.5)
    out, _ = pieces.one_piece_walls({**alphas, "wall-1": soft}, [SIDE, BACK])
    far = np.zeros((H, W), bool)
    far[:, CORNER + 20:] = True
    assert soft[far].max() > 0.9 and out["wall-1"][far].max() == 0.0
    assert np.array_equal(out["wall-1"][:, :CORNER - 10], soft[:, :CORNER - 10])


def test_a_wall_an_object_cuts_in_two_stays_one_wall():
    """A pillar before the back wall is under no surface: the wall goes on behind it."""
    alphas, side, door, back = _room()
    pillar = np.zeros((H, W), bool)
    pillar[:, 400:440] = True
    cut = alphas["wall-2"] * ~pillar
    out, parted = pieces.one_piece_walls({**alphas, "wall-2": cut}, [SIDE, BACK])
    assert np.array_equal(out["wall-2"], cut)
    assert [p.wall for p in parted] == ["wall-1"]


def test_a_piece_the_floor_cuts_off_goes_too():
    """The floor is the room's shell like the walls: a piece of a wall beyond the floor's tile is
    not the wall."""
    alphas, side, door, back = _room()
    side_only = (side & (np.arange(H)[:, None] < 300)).astype(np.float32)
    low = np.zeros((H, W), bool)
    low[360:, 20:100] = True  # the side wall's tile again, under the floor's
    floor = np.zeros((H, W), np.float32)
    floor[300:360, :] = 1
    out, parted = pieces.one_piece_walls({"wall-1": side_only + low, "wall-2": alphas["wall-2"] * (floor == 0), "floor": floor},
                                         [SIDE, BACK, FLOOR])
    assert not out["wall-1"][low].any() and np.array_equal(out["floor"], floor)
    assert ("wall-1", "cut_off", int(low.sum())) in [(p.wall, p.reason, p.px) for p in parted]


def test_the_ceiling_cuts_nothing_off():
    """The ceiling's plane has an alpha and is no surface (nothing is laid on it). A loft's slab
    across the back wall is "ceiling" to the scan: the wall above it, shut in by the slab and the
    side wall, is the same wall (on a real kitchen 51,000 px of wall a person had tiled)."""
    alphas, side, door, back = _room()
    ceiling = layout.ScanPlane("ceiling", "ceiling", np.array([0.0, -1.0, 0.0]), 1300.0, np.zeros((H, W), bool))
    slab = np.zeros((H, W), np.float32)
    slab[60:90, CORNER:] = 1
    wall = (~side).astype(np.float32) * (slab == 0)  # no doorway here
    walls = {"wall-1": side.astype(np.float32), "wall-2": wall}
    out, parted = pieces.one_piece_walls({**walls, "ceiling": slab}, [SIDE, BACK, ceiling])
    assert parted == [] and out["wall-2"] is wall
    # nor does a worktop: it stands before the wall, and the wall goes on above and under it
    top = layout.ScanPlane("counter-1", "countertop", np.array([0.0, 1.0, 0.0]), 400.0, np.zeros((H, W), bool))
    out, parted = pieces.one_piece_walls({**walls, "counter-1": slab}, [SIDE, BACK, top])
    assert parted == [] and out["wall-2"] is wall
    # the room's shell does: the same strip as a third wall's tile
    third = layout.ScanPlane("wall-3", "wall", np.array([0.0, 0.0, 1.0]), 2000.0, np.zeros((H, W), bool))
    out, parted = pieces.one_piece_walls({**walls, "wall-3": slab}, [SIDE, BACK, third])
    assert parted == [pieces.Parted("wall-2", "cut_off", 60 * (W - CORNER))] and not out["wall-2"][:60].any()


def test_a_crack_of_photo_between_two_surfaces_is_no_way_to_the_wall():
    """The doorway's piece again, with a hairline of untiled photo along the back wall's foot
    from the doorway to the side wall: it does not join the piece to its wall."""
    alphas, side, door, back = _room()
    crack = np.zeros((H, W), bool)
    crack[340:340 + 2 * pieces.CUT_CLOSE_PX, CORNER:DOOR[1].start] = True
    out, parted = pieces.one_piece_walls({**alphas, "wall-2": alphas["wall-2"] * ~crack}, [SIDE, BACK])
    assert not out["wall-1"][door].any() and [p.reason for p in parted] == ["cut_off"]
    wide = np.zeros((H, W), bool)
    wide[340:340 + 2 * pieces.CUT_CLOSE_PX + 3, CORNER:DOOR[1].start] = True  # a strip left untiled: a way through
    out, parted = pieces.one_piece_walls({**alphas, "wall-2": alphas["wall-2"] * ~wide}, [SIDE, BACK])
    assert out["wall-1"][door].all() and parted == []


def test_a_speck_goes_whatever_is_around_it_and_a_small_piece_stays():
    alphas, side, door, back = _room()
    a = alphas["wall-2"].copy()
    a[:, 400:440] = 0  # the pillar again
    a[100:110, 410:425] = 1  # 150 px of the wall's tile on the pillar: a speck
    a[200:220, 410:425] = 1  # 300 px: small, but a piece, and the pillar joins it to its wall
    assert 150 < SPECK < 300
    out, parted = pieces.one_piece_walls({"wall-1": alphas["wall-1"] * ~door, "wall-2": a}, [SIDE, BACK])
    assert not out["wall-2"][100:110, 410:425].any() and out["wall-2"][200:220, 410:425].all()
    assert parted == [pieces.Parted("wall-2", "speck", 150)]


def test_the_order_of_the_walls_does_not_matter():
    alphas, side, door, back = _room()
    one, a = pieces.one_piece_walls(alphas, [SIDE, BACK])
    two, b = pieces.one_piece_walls(dict(reversed(list(alphas.items()))), [BACK, SIDE])
    assert a == b and all(np.array_equal(one[i], two[i]) for i in one)


def test_only_plain_walls_are_judged():
    """A floor in two pieces, or an alpha with no wall plane, is left as it is."""
    two = np.zeros((H, W), np.float32)
    two[380:, :100] = 1
    two[380:, 300:320] = 1
    out, parted = pieces.one_piece_walls({"floor": two, "wall-9": two}, [FLOOR])
    assert np.array_equal(out["floor"], two) and np.array_equal(out["wall-9"], two) and parted == []


def test_a_wall_in_one_piece_is_given_back_as_it_came():
    alphas, side, door, back = _room()
    whole = {"wall-1": side.astype(np.float32), "wall-2": alphas["wall-2"]}
    out, parted = pieces.one_piece_walls(whole, [SIDE, BACK])
    assert parted == [] and out["wall-1"] is whole["wall-1"] and out["wall-2"] is whole["wall-2"]


# ---------------------------------------------------------------- what is seen, in pieces

def test_scattered_counts_what_is_seen_of_each_wall():
    a = np.zeros((100, 200), np.float32)
    a[:, :80] = 1
    a[40:60, 150:170] = 1  # 400 px of the first wall, the second wall's tile between them
    b = np.zeros((100, 200), np.float32)
    b[:, 70:140] = 1  # drawn over the first wall's last 10 columns: one piece each, as seen
    got = pieces.scattered([("wall-1", a), ("wall-2", b)], {"wall-1", "wall-2"})
    assert got == {"walls": 2, "pieces": 1, "apart": 1, "px": 400,
                   "share": pytest.approx(400 / (70 * 100 + 400 + 70 * 100))}


def test_a_wall_seen_on_both_sides_of_a_pillar_is_in_pieces_but_not_apart():
    a = np.zeros((100, 200), np.float32)
    a[:, :80] = 1
    a[:, 100:160] = 1  # the pillar (columns 80-100) is under no surface
    got = pieces.scattered([("wall-1", a)], {"wall-1"})
    assert got == {"walls": 1, "pieces": 1, "apart": 0, "px": 0, "share": 0.0}


def test_a_speck_seen_is_apart():
    a = np.zeros((100, 200), np.float32)
    a[:, :80] = 1
    a[10:13, 120:124] = 1  # 12 px, nothing around it
    assert 12 < pieces.SPECK_FRAC * a.size
    got = pieces.scattered([("wall-1", a)], {"wall-1"})
    assert (got["pieces"], got["apart"], got["px"]) == (1, 1, 12)


def test_a_piece_hidden_under_the_next_surface_is_not_scattered():
    a = np.zeros((100, 200), np.float32)
    a[:, :80] = 1
    a[40:60, 150:170] = 1
    cover = np.zeros((100, 200), np.float32)
    cover[30:70, 140:180] = 1  # a clad box drawn over the piece
    got = pieces.scattered([("wall-1", a), ("box-1-front", cover)], {"wall-1"})
    assert got["pieces"] == 0 and got["apart"] == 0 and got["px"] == 0 and got["walls"] == 1


def test_a_clad_box_or_a_worktop_before_a_wall_does_not_part_it():
    """What is drawn over a wall stands before it: the wall seen on both sides of a clad pillar
    is in two pieces and not apart. The floor and the other walls are what cuts."""
    a = np.zeros((100, 200), np.float32)
    a[:, :160] = 1
    box = np.zeros((100, 200), np.float32)
    box[:, 80:100] = 1  # floor to ceiling, drawn after the wall
    drawn = [("floor", np.zeros((100, 200), np.float32)), ("wall-1", a), ("box-1-front", box)]
    got = pieces.scattered(drawn, {"wall-1"}, {"wall-1", "floor"})
    assert (got["pieces"], got["apart"]) == (1, 0)
    assert pieces.whole_as_seen(drawn, {"wall-1"}, {"wall-1", "floor"}) == {}
    # the same strip as the floor's tile, or another wall's, does part it
    for sid in ("floor", "wall-2"):
        drawn = [("wall-1", a), (sid, box)]
        got = pieces.scattered(drawn, {"wall-1", "wall-2"}, {"wall-1", "wall-2", "floor"})
        assert (got["pieces"], got["apart"], got["px"]) == (1, 1, 60 * 100), sid


def test_whole_as_seen_takes_what_is_apart_and_gives_back_only_what_changed():
    a = np.zeros((100, 200), np.float32)
    a[:, :80] = 1
    a[40:60, 150:170] = 1  # 400 px of the first wall beyond the second wall's tile
    b = np.zeros((100, 200), np.float32)
    b[:, 70:140] = 1
    drawn = [("wall-1", a), ("wall-2", b)]
    out = pieces.whole_as_seen(drawn, {"wall-1", "wall-2"})
    assert set(out) == {"wall-1"} and not out["wall-1"][40:60, 150:170].any()
    assert np.array_equal(out["wall-1"][:, :80], a[:, :80]) and a[40:60, 150:170].all()  # not changed in place
    after = pieces.scattered([("wall-1", out["wall-1"]), ("wall-2", b)], {"wall-1", "wall-2"})
    assert (after["pieces"], after["apart"]) == (0, 0)
    assert pieces.whole_as_seen([], set()) == {}


def test_whole_as_seen_looks_again_at_what_a_taken_piece_uncovers():
    """A sliver of the second wall drawn over the first wall's far end is taken; under it is the
    first wall's own tile, which is then one piece with the rest of that wall."""
    a = np.zeros((100, 200), np.float32)
    a[:, :100] = 1
    b = np.zeros((100, 200), np.float32)
    b[:, 100:] = 1
    b[30:60, 40:46] = 1  # 180 px of the second wall on the first: a speck, as seen
    out = pieces.whole_as_seen([("wall-1", a), ("wall-2", b)], {"wall-1", "wall-2"})
    assert set(out) == {"wall-2"} and not out["wall-2"][30:60, 40:46].any()
    seen = pieces.scattered([("wall-1", a), ("wall-2", out["wall-2"])], {"wall-1", "wall-2"})
    assert (seen["pieces"], seen["apart"]) == (0, 0)


def test_no_wall_nothing_scattered():
    assert pieces.scattered([], set()) == {"walls": 0, "pieces": 0, "apart": 0, "px": 0, "share": 0.0}


def test_what_the_rule_leaves_has_nothing_apart():
    """The rule and the measure are one judgement: after `one_piece_walls` nothing is apart."""
    alphas, side, door, back = _room()
    alphas["wall-2"][5:8, 300:304] = 0
    alphas["wall-1"][5:8, 300:304] = 1  # and a speck of the side wall on the back wall
    before = pieces.scattered(list(alphas.items()), {"wall-1", "wall-2"})
    out, _ = pieces.one_piece_walls(alphas, [SIDE, BACK])
    after = pieces.scattered(list(out.items()), {"wall-1", "wall-2"})
    assert before["apart"] == 2 and after["apart"] == 0 and after["px"] == 0


# ---------------------------------------------------------------- in the scan

def _scene():
    s = syn.Scene(yaw_deg=0, pitch_deg=5, wall_z=3000.0, ceiling_y=-1300.0, side_wall_x=-1500.0)
    return s, s.labels.copy(), s.geometry(stride=4)


def test_the_scan_makes_its_walls_whole(monkeypatch):
    s, labels, geo = _scene()
    seen = {}
    real = pieces.one_piece_walls

    def spy(alphas, planes):
        seen["ids"] = sorted(alphas)
        return real(alphas, planes)

    monkeypatch.setattr(pieces, "one_piece_walls", spy)
    monkeypatch.delenv("MARBLE_WALL_PIECES", raising=False)
    out = scan.scan_room(s.image, labels, geo, s.f)
    assert out.status == "ok" and out.version == 5
    assert [i for i in seen["ids"] if i.startswith("wall")] == [x.id for x in out.surfaces if x.kind == "wall"]


def test_a_scanned_room_has_no_wall_apart():
    s, labels, geo = _scene()
    out = scan.scan_room(s.image, labels, geo, s.f)
    walls = {x.id for x in out.surfaces if x.kind == "wall" and not x.group}
    assert len(walls) >= 2
    assert pieces.scattered([(x.id, x.alpha) for x in out.surfaces], walls)["apart"] == 0


@pytest.mark.parametrize("value", ["off", "0", "false", "no"])
def test_with_the_switch_off_the_walls_are_as_the_planes_gave_them(monkeypatch, value):
    s, labels, geo = _scene()
    monkeypatch.setenv("MARBLE_WALL_PIECES", value)
    monkeypatch.setattr(pieces, "one_piece_walls", lambda *a: pytest.fail("the switch is off"))
    assert scan.scan_room(s.image, labels, geo, s.f).status == "ok"


def test_a_failure_in_the_step_does_not_fail_the_scan(monkeypatch):
    s, labels, geo = _scene()

    def boom(*a):
        raise RuntimeError("no")

    plain = scan.scan_room(s.image, labels.copy(), geo, s.f)
    monkeypatch.setattr(pieces, "one_piece_walls", boom)
    out = scan.scan_room(s.image, labels.copy(), geo, s.f)
    assert out.status == "ok" and [x.id for x in out.surfaces] == [x.id for x in plain.surfaces]
    for x, y in zip(out.surfaces, plain.surfaces):
        assert np.array_equal(x.alpha, y.alpha)


def test_a_dropped_piece_is_bare_wall_with_its_reason():
    """What the step takes from a wall is wall-labelled and under no surface: the leftover step
    judges it like any bare piece (here `beyond`: its points are behind the back wall's plane)."""
    from app.pipeline import leftover

    alphas, side, door, back = _room()
    v, u = np.mgrid[0:H, 0:W].astype(np.float64)
    rays = np.dstack([(u - W / 2) / F, (v - H / 2) / F, np.ones((H, W))])
    pts = np.zeros((H, W, 3))
    for plane, mask in ((SIDE, side | door), (BACK, back)):
        pts[mask] = rays[mask] * (plane.distance / (rays[mask] @ plane.normal))[:, None]
    geo = RoomGeometry(pts[::STRIDE, ::STRIDE].astype(np.float32), np.ones((H // STRIDE, W // STRIDE), bool), STRIDE, F)
    out, _ = pieces.one_piece_walls(alphas, [SIDE, BACK])
    labels = np.full((H, W), WALL, np.uint8)
    surfaces = [scan.ScanSurface(i, "wall", i, None, (0.0, 0.0), a) for i, a in out.items()]
    got = leftover.judge(np.zeros((H, W, 3), np.uint8), labels, [FLOOR, SIDE, BACK], surfaces, geo)
    assert [(p.reason, int(p.mask.sum()) > 0.8 * door.sum()) for p in got] == [("beyond", True)]


# ---------------------------------------------------------------- when the room is drawn

def _two_walls_with_a_sliver():
    """Two scanned walls side by side, the second's stored alpha with 600 px on the first wall's
    side (as a straightened outline or a corner's seam leaves one), and the photo."""
    from app.services import drawing  # noqa: F401  (the tests below draw with it)

    h, w = 300, 400
    a = np.zeros((h, w), np.float32)
    a[:, :200] = 1
    b = np.zeros((h, w), np.float32)
    b[:, 200:] = 1
    b[100:130, 60:80] = 1
    walls = [scan.ScanSurface("wall-1", "wall", "Wall 1", None, (0.0, 0.0), a),
             scan.ScanSurface("wall-2", "wall", "Wall 2", None, (0.0, 0.0), b)]
    return scan.RoomScan("ok", walls, None), np.full((h, w, 3), 128, np.uint8)


def test_the_room_is_drawn_with_every_wall_whole(monkeypatch):
    from app.services import drawing

    room, photo = _two_walls_with_a_sliver()
    monkeypatch.delenv("MARBLE_WALL_PIECES", raising=False)
    out = drawing.drawn_room(room, room.surfaces, photo, None, {}, None).outlines
    assert out["wall-2"][100:130, 60:80].max() == 0 and out["wall-2"][:, 205:].min() == 1
    order = [(x.id, out[x.id]) for x in room.surfaces]
    assert pieces.scattered(order, {"wall-1", "wall-2"})["apart"] == 0
    # one wall laid alone is whole too: its outline does not wait for its neighbour's tile (but
    # for the crack between the two, closed only when both are laid)
    alone = drawing.drawn_room(room, room.surfaces[1:], photo, None, {}, None).outlines
    assert set(alone) == {"wall-2"} and alone["wall-2"][100:130, 60:80].max() == 0
    assert np.array_equal(alone["wall-2"][:, 210:], out["wall-2"][:, 210:])
    monkeypatch.setenv("MARBLE_WALL_PIECES", "off")
    off = drawing.drawn_room(room, room.surfaces, photo, None, {}, None).outlines
    assert off["wall-2"][105:125, 65:75].min() == 1


def test_a_wall_a_person_made_is_drawn_as_they_made_it(monkeypatch):
    from app.services import drawing

    room, photo = _two_walls_with_a_sliver()
    room.surfaces[1].source = "hand"
    monkeypatch.delenv("MARBLE_WALL_PIECES", raising=False)
    out = drawing.drawn_room(room, room.surfaces, photo, None, {}, None).outlines
    assert out["wall-2"][105:125, 65:75].min() == 1


def test_the_surface_map_has_every_wall_whole():
    from app.services import drawing

    room, photo = _two_walls_with_a_sliver()
    seen = drawing.surface_map(room, photo, None, {}, None)
    assert set(np.unique(seen[100:130, 60:80])) == {drawing.MAP_STEP}  # the first wall's, under the sliver


def test_straightening_opens_no_crack_between_two_walls(monkeypatch):
    """Each outline is straightened on its own, a pixel or two inside the line it finds: where
    two walls met in the scan, that left a hairline of photo between their tiles. What the scan
    gave a wall, in a crack between tile and tile, is the wall's still."""
    from app.services import drawing

    h, w = 300, 400
    a = np.zeros((h, w), np.float32)
    a[:, :199] = 1
    a[:, 199] = 0.6  # the scan's seam: one soft pixel, shared
    b = np.zeros((h, w), np.float32)
    b[:, 200:] = 1
    b[:, 199] = 0.4
    b[:, 300:304] = 0  # a strip the scan itself left bare (an object's margin): not a crack to close
    room = scan.RoomScan("ok", [scan.ScanSurface("wall-1", "wall", "Wall 1", None, (0.0, 0.0), a),
                                scan.ScanSurface("wall-2", "wall", "Wall 2", None, (0.0, 0.0), b)], None)

    def pulled_in(alpha, *args, **kwargs):  # each wall ends 2 px short of x = 200, on a soft edge
        out = alpha.copy()
        out[:, 198:202] = 0
        out[:, 197] = np.minimum(out[:, 197], 0.5)
        out[:, 202] = np.minimum(out[:, 202], 0.5)
        return out

    monkeypatch.setattr(drawing.straighten, "straighten_alpha", pulled_in)
    out = drawing.drawn_room(room, room.surfaces, np.full((h, w, 3), 128, np.uint8), None, {}, None).outlines
    assert np.maximum(out["wall-1"], out["wall-2"])[:, 190:210].min() == 1
    # watertight: the wall drawn first reaches under the next one's soft edge, no photo between
    assert ((1 - out["wall-1"]) * (1 - out["wall-2"]))[:, 190:210].max() < 0.01
    assert out["wall-1"][:, 202:].max() == 0 and out["wall-2"][:, :198].max() == 0  # each its own side
    assert np.maximum(out["wall-1"], out["wall-2"])[:, 300:304].max() == 0
    # an edge with nothing tiled beyond it stays where the straightening put it
    lone = drawing.drawn_room(room, room.surfaces[:1], np.full((h, w, 3), 128, np.uint8), None, {}, None).outlines
    assert lone["wall-1"][:, 198:].max() == 0 and lone["wall-1"][:, 197].max() == 0.5


def test_the_floor_is_the_one_under_a_closed_crack(monkeypatch):
    """The floor is drawn before the walls whatever the layers' order says: where a crack between
    them is closed, the floor reaches under the wall's edge, not the wall under the floor's."""
    from app.services import drawing

    h, w = 300, 400
    wall = np.zeros((h, w), np.float32)
    wall[:199] = 1
    wall[199] = 0.5
    floor = np.zeros((h, w), np.float32)
    floor[200:] = 1
    floor[199] = 0.5
    room = scan.RoomScan("ok", [scan.ScanSurface("wall-1", "wall", "Wall 1", None, (0.0, 0.0), wall),
                                scan.ScanSurface("floor", "floor", "Floor", None, (0.0, 0.0), floor)], None)

    def pulled_in(alpha, *args, **kwargs):
        out = alpha.copy()
        out[198:202] = 0
        return out

    monkeypatch.setattr(drawing.straighten, "straighten_alpha", pulled_in)
    order = sorted(room.surfaces, key=drawing.render_key)
    out = drawing.drawn_room(room, order, np.full((h, w, 3), 128, np.uint8), None, {}, None).outlines
    assert out["floor"][199].min() == 1 and out["wall-1"][199].max() == 0.5
    assert out["floor"][:197].max() == 0 and out["wall-1"][202:].max() == 0


def test_two_soft_edges_that_only_meet_are_a_crack_too(monkeypatch):
    """On a real corner the straightened walls ended side by side at 0.5 and 0.75, where the scan
    had them share the seam's pixel: no pixel was bare, and half the photo showed through one
    column, a quarter through the next, for 150 rows."""
    from app.services import drawing

    h, w = 300, 400
    a = np.zeros((h, w), np.float32)
    a[:, :199] = 1
    a[:, 199] = 0.6
    b = np.zeros((h, w), np.float32)
    b[:, 200:] = 1
    b[:, 199] = 0.4
    room = scan.RoomScan("ok", [scan.ScanSurface("wall-1", "wall", "Wall 1", None, (0.0, 0.0), a),
                                scan.ScanSurface("wall-2", "wall", "Wall 2", None, (0.0, 0.0), b)], None)

    def pulled_in(alpha, *args, **kwargs):
        out = alpha.copy()
        if alpha[0, 0] == 1:  # the left wall: the seam's pixel at a half
            out[:, 199] = 0.5
        else:  # the right wall: none of the seam's pixel, its first whole one at three quarters
            out[:, 199], out[:, 200] = 0, 0.75
        return out

    monkeypatch.setattr(drawing.straighten, "straighten_alpha", pulled_in)
    photo = np.full((h, w, 3), 128, np.uint8)
    out = drawing.drawn_room(room, room.surfaces, photo, None, {}, None).outlines
    assert ((1 - out["wall-1"]) * (1 - out["wall-2"]))[:, 190:210].max() < 0.01
    assert out["wall-1"][:, 201:].max() == 0 and out["wall-2"][:, :199].max() == 0
    before = pulled_in(a), pulled_in(b)  # no pixel bare, and photo through two columns
    assert np.maximum(*before)[:, 190:210].min() >= 0.5 and ((1 - before[0]) * (1 - before[1])).max() == 0.5
    lone = drawing.drawn_room(room, room.surfaces[:1], photo, None, {}, None).outlines
    assert np.array_equal(lone["wall-1"], pulled_in(a))  # nothing beyond it: as straightened
    monkeypatch.setenv("MARBLE_CLEAN_SEAMS", "off")
    off = drawing.drawn_room(room, room.surfaces, photo, None, {}, None).outlines
    assert np.array_equal(off["wall-1"], before[0]) and np.array_equal(off["wall-2"], before[1])
