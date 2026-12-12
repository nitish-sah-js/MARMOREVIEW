"""The countertop bugs customers reported, each reproduced on a ray-cast scene.

- **Thickness**: a thicker slab must draw a taller face. It was capped at the
  photo's own edge (the scan's 40 mm strip): the object cut stopped the band at
  the cabinet labelled "object" below it, and the render-time straightening
  snapped a taller band back onto the photo's edge.
- **Overhang**: a bigger overhang must move the slab's front out. It only
  lengthened a shadow that was already at its cap for the default 20 mm.
- **Profile**: square, eased, bevel, half and full bullnose must look
  different. "Eased" was one row of pixels x 1.25 on a face drawn at x 0.8:
  0.8 x 1.25 = 1.0, so nothing showed.
- An object **in front of** the slab still keeps its pixels (by its depth).
"""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.pipeline import countertop, scan, slab_edge

from .render_cases import render_case
from .synthetic import Scene

COUNTER = (-1500.0, 1500.0, 2600.0, 3200.0, 500.0)


def _kitchen(**extra):
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, counter=COUNTER, size=(800, 600), **extra)
    geo = s.geometry(stride=4)
    result = scan.scan_room(s.image, s.labels, geo, s.f, refiner=None)
    face = next(x for x in result.surfaces if x.kind == "counter_edge")
    return s, geo, result, face


@pytest.fixture(scope="module")
def kitchen():
    return _kitchen()


def _rows(alpha: np.ndarray, col: int) -> np.ndarray:
    return np.nonzero(alpha[:, col] >= 0.5)[0]


def _mid_col(face) -> int:
    cols = slab_edge.columns_from_ranges(face.edge["col_ranges"])
    return int(cols[len(cols) // 2])


# ------------------------------------------------------------------ thickness


def test_a_thicker_slab_draws_a_taller_face(kitchen):
    """The face grows with the product's thickness - past the photo's own 40 mm
    edge, over the cabinet behind it."""
    s, geo, result, face = kitchen
    c = _mid_col(face)
    heights = {}
    for t in (20.0, 40.0, 60.0, 100.0):
        slab = countertop.build_slab(face, countertop.SlabSpec(t, 20.0, "square"), s.image, geo,
                                     result.labels)
        heights[t] = float(slab["band"][:, c].sum())
    assert heights[60.0] == pytest.approx(3 * heights[20.0], rel=0.1)
    assert heights[100.0] == pytest.approx(5 * heights[20.0], rel=0.1)
    # the 100 mm face lies on the cabinet (the photo's own slab is 40 mm)
    slab = countertop.build_slab(face, countertop.SlabSpec(100.0, 20.0, "square"), s.image, geo,
                                 result.labels)
    on_cabinet = (slab["band"] >= 0.5) & (s.part == s.C_FRONT)
    assert on_cabinet.sum() > 1000, "the thick slab stopped at the photo's edge"


def test_the_rendered_face_follows_the_thickness():
    """End to end, the way the room is composed: the band is not snapped back
    onto the photo's edge by the straightening."""
    thin, _ = render_case("kitchen", thickness_mm=20.0)
    thick, _ = render_case("kitchen", thickness_mm=60.0)
    _, _, _, face = _kitchen(obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0), ceiling_y=-1300.0)
    c = _mid_col(face)
    changed = np.nonzero(np.abs(thin[:, c].astype(int) - thick[:, c].astype(int)).max(axis=1) > 6)[0]
    # 40 mm more of face at ~3.6 mm a pixel: ~11 more rows of slab (plus its shadow moving)
    assert len(changed) >= 9, f"the thicker slab changed only {len(changed)} rows"


def test_an_object_in_front_of_the_slab_keeps_its_pixels():
    """Only what stands in front of the face cuts it: a stool in front keeps its
    pixels, the cabinet behind is covered."""
    s, geo, result, face = _kitchen(obj=(-200.0, 300.0, 2100.0, 2400.0, 450.0))
    stool = s.part == s.OBJ
    slab = countertop.build_slab(face, countertop.SlabSpec(100.0, 20.0, "square"), s.image, geo,
                                 result.labels)
    band = slab["band"]
    reach = slab_edge.slab_face(np.array(face.edge["top_normal"]), face.edge["top_distance"],
                                np.array(face.edge["face_normal"]), face.edge["face_distance"],
                                slab_edge.columns_from_ranges(face.edge["col_ranges"]), s.image.shape[:2],
                                face.edge["focal_px"], s.w / 2, s.h / 2, np.array(face.edge["down"]),
                                100.0)["band"]
    blocked = stool & (reach >= 0.5)
    assert blocked.sum() > 50, "the scene's stool does not stand in front of the slab"
    assert band[blocked].max() < 0.05, "the slab was drawn over the stool in front of it"
    assert ((band >= 0.5) & (s.part == s.C_FRONT)).sum() > 500, "the cabinet behind was not covered"


# ------------------------------------------------------------------ overhang


def test_a_bigger_overhang_moves_the_front_out(kitchen):
    """Beyond the photo's 20 mm the front moves out: the face lower, and the top
    fills the strip in front of the photo's edge."""
    s, geo, result, face = kitchen
    c = _mid_col(face)
    std = countertop.build_slab(face, countertop.SlabSpec(20.0, 20.0, "square"), s.image, geo, result.labels)
    far = countertop.build_slab(face, countertop.SlabSpec(20.0, 40.0, "square"), s.image, geo, result.labels)
    assert std["ext"].max() == 0.0, "the photo's own overhang moved the edge"
    assert far["ext"].sum() > 100, "no top in front of the photo's edge"
    g = face.edge
    w = s.image.shape[1]
    old = slab_edge.seam_rows(np.array(g["top_normal"]), g["top_distance"], np.array(g["face_normal"]),
                              g["face_distance"], g["focal_px"], w / 2, s.h / 2, w)[c]
    new = slab_edge.seam_rows(np.array(g["top_normal"]), g["top_distance"], np.array(g["face_normal"]),
                              g["face_distance"] - 20.0, g["focal_px"], w / 2, s.h / 2, w)[c]
    assert new > old
    assert float((far["band"][:, c] * np.arange(s.h)).sum() / far["band"][:, c].sum()) == pytest.approx(
        float((std["band"][:, c] * np.arange(s.h)).sum() / std["band"][:, c].sum()) + (new - old), abs=0.6)


def test_overhang_changes_the_render():
    """20, 40 and 0 mm all render differently (20 to 40 were identical)."""
    base, _ = render_case("kitchen", overhang_mm=20.0)
    far, _ = render_case("kitchen", overhang_mm=40.0)
    none, _ = render_case("kitchen", overhang_mm=0.0)
    assert (np.abs(base.astype(int) - far.astype(int)).max(axis=2) > 6).sum() > 300
    assert (np.abs(base.astype(int) - none.astype(int)).max(axis=2) > 3).sum() > 100


def test_a_smaller_overhang_keeps_the_photos_edge(kitchen):
    """Below 20 mm the slab cannot go behind the photo's edge (the photo has no
    view under it): the face stays, only the shadow under it is shorter."""
    s, geo, result, face = kitchen
    std = countertop.build_slab(face, countertop.SlabSpec(20.0, 20.0, "square"), s.image, geo, result.labels)
    none = countertop.build_slab(face, countertop.SlabSpec(20.0, 0.0, "square"), s.image, geo, result.labels)
    assert np.array_equal(std["band"], none["band"])
    assert none["ext"].max() == 0.0


# ------------------------------------------------------------------ profiles


def _band_region(face, thickness=40.0):
    s, geo, result, _ = _kitchen(obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0), ceiling_y=-1300.0)
    slab = countertop.build_slab(face, countertop.SlabSpec(thickness, 20.0, "square"), s.image, geo,
                                 result.labels)
    return cv2.dilate((slab["band"] >= 0.5).astype(np.uint8), np.ones((5, 1), np.uint8)).astype(bool)


@pytest.mark.parametrize("profile", ["bevel", "half_bullnose", "full_bullnose"])
def test_every_profile_reads_on_the_slab(profile):
    """A rounded or chamfered corner changes the slab's light visibly."""
    square, _ = render_case("kitchen", edge_profile="square", thickness_mm=40.0)
    other, _ = render_case("kitchen", edge_profile=profile, thickness_mm=40.0)
    _, _, _, face = _kitchen(obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0), ceiling_y=-1300.0)
    region = _band_region(face)
    diff = np.abs(cv2.cvtColor(square, cv2.COLOR_BGR2GRAY).astype(float)
                  - cv2.cvtColor(other, cv2.COLOR_BGR2GRAY).astype(float))
    assert float(diff[region].mean()) > 3.0, f"{profile} looks like square"


def test_the_profiles_are_all_different():
    imgs = {p: render_case("kitchen", edge_profile=p, thickness_mm=40.0)[0] for p in slab_edge.PROFILES}
    for i, a in enumerate(slab_edge.PROFILES):
        for b in slab_edge.PROFILES[i + 1:]:
            assert not np.array_equal(imgs[a], imgs[b]), f"{a} and {b} render the same"


def test_the_full_bullnose_curves_its_underside(kitchen):
    """The full bullnose's lower half turns away: its outline is higher than square's."""
    s, geo, result, face = kitchen
    sq = countertop.build_slab(face, countertop.SlabSpec(40.0, 20.0, "square"), s.image, geo, result.labels)
    bn = countertop.build_slab(face, countertop.SlabSpec(40.0, 20.0, "full_bullnose"), s.image, geo,
                               result.labels)
    assert bn["band"].sum() < sq["band"].sum()
    # and its underside is darker than its face
    c = _mid_col(face)
    rows = _rows(bn["band"], c)
    assert bn["tone"][rows[-1], c] < bn["tone"][rows[len(rows) // 2], c]


def test_square_is_flat(kitchen):
    """Square: the face's own tone, no light added or taken."""
    s, geo, result, face = kitchen
    sq = countertop.build_slab(face, countertop.SlabSpec(40.0, 20.0, "square"), s.image, geo, result.labels)
    assert np.all(sq["tone"] == 1.0)


# ------------------------------------------------------------------ L-shaped worktops

ARM2 = (900.0, 1500.0, 1400.0, 2600.0, 500.0)  # a second arm coming towards the camera


def _l_kitchen(yaw: float):
    s = Scene(yaw_deg=yaw, side_wall_x=-2000.0, counter=COUNTER, counter2=ARM2, size=(800, 600))
    geo = s.geometry(stride=4)
    result = scan.scan_room(s.image, s.labels, geo, s.f, refiner=None)
    room = s.points @ s.R  # the room frame
    x, z = room[..., 0], room[..., 2]
    top = s.part == s.C_TOP
    arm2 = top & (x >= ARM2[0]) & (x <= ARM2[1]) & (z < ARM2[3])
    return s, geo, result, top & ~arm2, arm2


@pytest.mark.parametrize("yaw", [0.0, -20.0])
def test_both_arms_of_an_l_shaped_worktop_are_tiled(yaw):
    """The second arm's top was handed to the first arm's face (its plane, taken
    as infinite, was the farthest hit) and then to nobody: it stayed bare."""
    s, geo, result, arm1, arm2 = _l_kitchen(yaw)
    tops = [x for x in result.surfaces if x.kind == "countertop"]
    assert len(tops) == 1, [x.id for x in result.surfaces]
    top = tops[0].alpha >= 0.5
    assert arm2.sum() > 2000, "the scene's second arm is not in view"
    for name, arm in (("first", arm1), ("second", arm2)):
        covered = (top & arm).sum() / arm.sum()
        assert covered >= 0.9, f"the {name} arm's top is {covered:.0%} tiled"


@pytest.mark.parametrize("yaw", [0.0, -20.0])
def test_the_faces_of_an_l_stay_on_their_own_arm(yaw):
    """Every face keeps to its arm: no face's band on a top, no two faces on the
    same pixels, and each face's texture starts on its own seam (the second
    face's grid origin was kilometres away)."""
    s, geo, result, arm1, arm2 = _l_kitchen(yaw)
    top = next(x for x in result.surfaces if x.kind == "countertop")
    faces = [x for x in result.surfaces if x.kind == "counter_edge"]
    assert len(faces) >= 2, [x.id for x in result.surfaces]
    for face in faces:
        assert countertop.top_id_of(face.id) == top.id
        slab = countertop.build_slab(face, countertop.SlabSpec(20.0, 20.0, "square"), s.image, geo,
                                     result.labels)
        band = slab["band"] >= 0.5
        on_top = (band & (s.part == s.C_TOP)).sum()
        assert on_top <= 0.05 * band.sum(), f"{face.id}: {on_top} px of its band on a top"
        assert max(abs(v) for v in face.offset_mm) < 10000, f"{face.id}: offset {face.offset_mm}"
    for i in range(len(faces)):
        for j in range(i + 1, len(faces)):
            a = countertop.build_slab(faces[i], countertop.SlabSpec(), s.image, geo, result.labels)["band"]
            b = countertop.build_slab(faces[j], countertop.SlabSpec(), s.image, geo, result.labels)["band"]
            both = ((a >= 0.5) & (b >= 0.5)).sum()
            assert both <= 20, f"{faces[i].id} and {faces[j].id} share {both} px"


def test_a_new_scan_says_its_version_and_keeps_it(tmp_path, monkeypatch):
    """The scan's version is the scan's: a re-save keeps it (every save wrote 2)."""
    from app import storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    s, geo, result, _, _ = _l_kitchen(0.0)
    assert result.version == scan.SCAN_VERSION >= 3
    scan.save_scan("room", result)
    assert scan.load_scan("room").version == scan.SCAN_VERSION
    old = scan.RoomScan("ok", result.surfaces, result.labels)  # a scan from before
    scan.save_scan("old", old)
    assert scan.load_scan("old").version == 1


# ------------------------------------------------------------------ basins, toilets

BOX = (-500.0, 500.0, 2400.0, 3000.0, 600.0)  # a level object at 800 mm, 1000 x 600 mm
ADE = {10: "cabinet", 24: "shelf", 47: "sink", 65: "toilet", 0: "wall", 3: "floor"}


def _box_room(name: str | None):
    from app.pipeline import labels as lab

    s = Scene(yaw_deg=15, side_wall_x=-2000.0, obj=BOX, size=(800, 600))
    hints = None
    if name is not None:
        classes = np.zeros(s.labels.shape, np.uint8)
        classes[s.part == s.OBJ] = next(i for i, n in ADE.items() if n == name)
        hints = lab.class_hints(classes, ADE)
    return s, scan.scan_room(s.image, s.labels, s.geometry(stride=4), s.f, refiner=None, hints=hints)


def test_a_level_object_without_classes_is_still_looked_at():
    """Without the label model's classes, the worktop finder works as it did
    (a worktop the labeller called "object" is still found)."""
    _, result = _box_room(None)
    assert any(x.kind == "countertop" for x in result.surfaces)


@pytest.mark.parametrize("fixture", ["sink", "toilet"])
def test_a_basin_or_a_toilet_is_never_a_countertop(fixture):
    """The labeller said "sink" / "toilet": a level object at counter height is
    then not a worktop, and its pixels stay objects (they were relabelled
    countertop and tiled)."""
    from app.pipeline.labels import OBJECT

    s, result = _box_room(fixture)
    assert not any(x.kind in ("countertop", "counter_edge") for x in result.surfaces), \
        [x.id for x in result.surfaces]
    assert (result.labels[s.part == s.OBJ] == OBJECT).mean() > 0.95


def test_a_shelf_at_counter_height_is_still_a_worktop():
    """A worktop the labeller called "shelf" (a concrete worktop on open shelving)
    is found, as before."""
    _, result = _box_room("shelf")
    assert any(x.kind == "countertop" for x in result.surfaces)


# ------------------------------------------------------------------ the rooms scanned before


def test_a_rescan_refreshes_the_training_copy_only_without_fixes(tmp_path, monkeypatch):
    """The training log keeps the models' own output once; a newer scan replaces an
    older one's copy - but never under a hand fix (its labels were built on it)."""
    import json

    from app import storage, training

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setenv("MARBLE_TRAINING_LOG", "on")
    s, geo, result, _, _ = _l_kitchen(0.0)
    auto = tmp_path / "training" / "room" / "auto" / "scan.json"

    old = scan.RoomScan("ok", result.surfaces[:2], result.labels)  # an old scan (version 1)
    scan.save_scan("room", old)
    training.save_auto("room")
    assert json.loads(auto.read_text(encoding="utf-8"))["scan_version"] == 1
    scan.save_scan("room", result)
    training.save_auto("room")  # written once: no refresh asked
    assert json.loads(auto.read_text(encoding="utf-8"))["scan_version"] == 1
    training.save_auto("room", refresh=True)
    assert json.loads(auto.read_text(encoding="utf-8"))["scan_version"] == scan.SCAN_VERSION

    (tmp_path / "training" / "other" / "fixes" / "f1").mkdir(parents=True)
    scan.save_scan("other", old)
    training.save_auto("other")
    scan.save_scan("other", result)
    training.save_auto("other", refresh=True)  # a fix refers to the old copy: kept
    other = tmp_path / "training" / "other" / "auto" / "scan.json"
    assert json.loads(other.read_text(encoding="utf-8"))["scan_version"] == 1


def test_a_rescan_leaves_the_customers_rooms_alone():
    """A room with a surface drawn by hand or split lines is not scanned again."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "rescan_rooms", Path(__file__).resolve().parents[1] / "scripts" / "rescan_rooms.py")
    rescan = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rescan)
    s, geo, result, _, _ = _l_kitchen(0.0)
    assert rescan.customer_work("nowhere", result) == []
    result.surfaces[0].splits = [[0.0, 0.0, 10.0, 10.0]]
    assert rescan.customer_work("nowhere", result)
    result.surfaces[0].splits = []
    result.surfaces[1].source = "hand"
    assert rescan.customer_work("nowhere", result)


# ------------------------------------------------------------------ an arm the labeller missed

def _l_arm_called(name: str):
    """The L-kitchen with its second arm's top labelled an object of class `name`
    (OneFormer calls a white worktop seen edge-on "cabinet", next to "sink")."""
    from app.pipeline import labels as lab
    from app.pipeline.labels import OBJECT

    s = Scene(yaw_deg=0.0, side_wall_x=-2000.0, counter=COUNTER, counter2=ARM2, size=(800, 600))
    room = s.points @ s.R
    x, z = room[..., 0], room[..., 2]
    arm2 = (s.part == s.C_TOP) & (x >= ARM2[0]) & (x <= ARM2[1]) & (z < ARM2[3])
    labels = s.labels.copy()
    labels[arm2] = OBJECT
    classes = np.zeros(labels.shape, np.uint8)
    classes[arm2] = next(i for i, n in ADE.items() if n == name)
    hints = lab.class_hints(classes, ADE)
    result = scan.scan_room(s.image, labels, s.geometry(stride=4), s.f, refiner=None, hints=hints)
    return arm2, result


def test_an_arm_called_cabinet_joins_its_worktop():
    """The labelled arm's plane runs on into the arm the labeller called "cabinet":
    the pixels on that plane, joined to the countertop, are the worktop too."""
    arm2, result = _l_arm_called("cabinet")
    tops = [x for x in result.surfaces if x.kind == "countertop"]
    assert tops, [x.id for x in result.surfaces]
    covered = max(((t.alpha >= 0.5) & arm2).sum() for t in tops) / arm2.sum()
    assert covered >= 0.9, f"the second arm's top is {covered:.0%} tiled"


def test_a_sink_next_to_the_worktop_is_not_grown_into():
    """A sink is level with the worktop, but it is a fixture: it stays an object."""
    from app.pipeline.labels import OBJECT

    arm2, result = _l_arm_called("sink")
    for t in (x for x in result.surfaces if x.kind == "countertop"):
        assert ((t.alpha >= 0.5) & arm2).sum() <= 0.02 * arm2.sum()
    assert (result.labels[arm2] == OBJECT).mean() > 0.95
