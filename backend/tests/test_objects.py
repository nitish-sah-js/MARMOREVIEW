"""Object outlines refined at full resolution: coarse (SegFormer-like) labels in, surface
edges that follow the object to the pixel out."""
import time

import cv2
import numpy as np
import pytest

from app.pipeline import layout, objects, scan, segment
from app.pipeline.labels import FLOOR, OBJECT, WALL

from .synthetic import Scene

BOX = (-1200.0, -400.0, 3000.0, 3600.0, 600.0)  # a cabinet standing on the floor, against the wall in view
LEG = (-1200.0, -1170.0, 3000.0, 3030.0, 700.0)  # a thin leg: ~11 px wide


def coarsen(labels: np.ndarray, amp: float = 7.0, seed: int = 0) -> np.ndarray:
    """OBJECT outline moved in and out by up to `amp` px along its length, smoothly, as
    a labeller working at a third of the resolution does; uncovered pixels get the label
    of the nearest non-object pixel."""
    obj = (labels == OBJECT).astype(np.uint8)
    sd = cv2.distanceTransform(obj, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - obj, cv2.DIST_L2, 5)
    rng = np.random.default_rng(seed)
    field = cv2.resize(rng.uniform(-1, 1, (6, 8)), labels.shape[::-1], interpolation=cv2.INTER_CUBIC)
    coarse = sd > amp * np.clip(field / np.abs(field).max(), -1, 1)
    out = labels.copy()
    best = np.full(labels.shape, np.inf, np.float32)
    for code in np.unique(labels[obj == 0]):
        d = cv2.distanceTransform((labels != code).astype(np.uint8), cv2.DIST_L2, 5)
        take = obj.astype(bool) & ~coarse & (d < best)
        out[take], best[take] = code, d[take]
    out[coarse] = OBJECT
    return out


def refine(s: Scene, labels: np.ndarray, refiner, image=None) -> np.ndarray:
    """refine_objects as the scan calls it: with the room's points and fitted planes."""
    geo = s.geometry(stride=4)
    return objects.refine_objects(s.image if image is None else image, labels, refiner, geo,
                                  layout.fit_room_planes(labels, geo))


def refine_traced(s: Scene, labels: np.ndarray, refiner, image, trace: list) -> np.ndarray:
    geo = s.geometry(stride=4)
    return objects.refine_objects(image, labels, refiner, geo, layout.fit_room_planes(labels, geo), trace=trace)


def floor_textured(s: Scene, dl: int = 0) -> np.ndarray:
    """The scene with its object painted with the floor's own texture (shifted 90 px
    sideways, `dl` lighter): colour alone cannot tell it from the floor around it."""
    obj = s.labels == OBJECT
    shifted = np.clip(np.roll(s.image, (90, 0), (0, 1)).astype(np.int16) + dl, 0, 255).astype(np.uint8)
    image = s.image.copy()
    image[obj] = shifted[obj]
    return image


def _check_edges(s: Scene, alphas: dict[str, np.ndarray]):
    """Around the true object, on each surface: no tile on it, alpha 0.5 within 1.5 px of
    its edge, full tile from 2.5 px on."""
    obj = s.labels == OBJECT
    d = cv2.distanceTransform((~obj).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    checked = 0
    for id_, code in (("floor", FLOOR), ("wall-1", WALL)):
        a = alphas[id_]
        assert a[obj].max() == 0, id_
        truth = s.labels == code
        other = ~truth & ~obj  # stay clear of the floor / wall seam
        d_other = cv2.distanceTransform((~other).astype(np.uint8), cv2.DIST_L2, 3)
        zone = truth & (d_other > 4) & (d <= 15)
        half = zone & (d >= 2)  # pixel centre >= 2 from the object's: >= 1.5 px from its edge
        full = zone & (d >= 3)
        bad = half & (a < 0.5)
        assert not bad.any(), (id_, int(bad.sum()), float(d[bad].max()))
        assert (a[full] > 0.99).all(), (id_, int((full & (a <= 0.99)).sum()))
        checked += int(half.sum())
    assert checked > 300


@pytest.mark.parametrize("obj", [BOX, LEG], ids=["box", "leg"])
def test_coarse_object_labels_are_refined(obj):
    s = Scene(obj=obj)
    labels = coarsen(s.labels)
    changed = (labels == OBJECT) != (s.labels == OBJECT)
    assert changed.sum() > 300
    result = scan.scan_room(s.image, labels, s.geometry(stride=4), s.f)
    _check_edges(s, {x.id: x.alpha for x in result.surfaces})
    # The stored labels carry the refined outline (manual surfaces cut along it too).
    assert ((result.labels == OBJECT) != (s.labels == OBJECT)).sum() < 0.05 * changed.sum()


def test_refined_outline_matches_truth():
    s = Scene(obj=BOX)
    out = refine(s, coarsen(s.labels), objects.ClassicRefiner())
    wrong = (out == OBJECT) != (s.labels == OBJECT)
    assert wrong.sum() < 40, int(wrong.sum())
    assert set(np.unique(out[s.labels == FLOOR])) <= {FLOOR, OBJECT}


class _FakeSam:
    """Stands in for SamRefiner: returns `masks(region)` for every region."""
    name = "sam2"

    def __init__(self, masks):
        self.masks, self.calls = masks, 0

    def refine(self, image_bgr, regions, band):
        self.calls += 1
        return [self.masks(r) for r in regions]


def _truth_crop(s):
    def crop(r):
        x0, y0, x1, y1 = r.roi
        return (s.labels == OBJECT)[y0:y1, x0:x1]
    return crop


def test_sam_outline_is_used_when_it_agrees():
    s = Scene(obj=BOX)
    sam = _FakeSam(_truth_crop(s))
    out = refine(s, coarsen(s.labels), sam)
    assert sam.calls == 1
    assert np.array_equal(out == OBJECT, s.labels == OBJECT)


def test_sam_outline_is_snapped_to_the_photo():
    """SAM's outlines are a pixel or two off, round the corners and can leave out a
    chunk of the labelled region (two touching objects): the snap step restores what
    looks like the object."""
    s = Scene(obj=BOX)
    truth = s.labels == OBJECT

    def sloppy(r):
        x0, y0, x1, y1 = r.roi
        m = cv2.erode(truth[y0:y1, x0:x1].astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)  # 2 px short
        ys, xs = np.nonzero(m)
        m[ys.max() - 25:, xs.max() - 25:] = False  # a corner chunk left out
        return m

    out = refine(s, coarsen(s.labels), _FakeSam(sloppy))
    wrong = (out == OBJECT) != truth
    assert wrong.sum() < 40, int(wrong.sum())


@pytest.mark.parametrize("bad", ["other_object", "raises", "none"])
def test_disagreeing_or_failing_sam_falls_back_to_classic(bad):
    s = Scene(obj=BOX)

    def other(r):  # SAM picked something else: a square in the corner of the box
        m = np.zeros_like(r.label)
        m[:20, :20] = True
        return m

    def boom(r):
        raise RuntimeError("CUDA out of memory")

    sam = _FakeSam({"other_object": other, "raises": boom, "none": lambda r: None}[bad])
    out = refine(s, coarsen(s.labels), sam)
    wrong = (out == OBJECT) != (s.labels == OBJECT)
    assert wrong.sum() < 40, int(wrong.sum())


@pytest.mark.parametrize("dl", [0, 3])
def test_floor_textured_box_with_exact_labels_is_kept(dl):
    """A box that looks like the floor, labelled exactly: GrabCut would cut it away on
    colour, but labelled pixels deeper than FREE_REMOVE_PX are only dropped where the
    points show surface (or just beyond, at a colour edge), so no tile reaches it."""
    s = Scene(obj=BOX)
    truth = s.labels == OBJECT
    image = floor_textured(s, dl)
    depth = cv2.distanceTransform(truth.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    for refiner in (objects.ClassicRefiner(), _FakeSam(lambda r: _short(r.label, 4))):
        lost = truth & (refine(s, s.labels, refiner, image) != OBJECT)
        assert (lost & (depth > objects.FREE_REMOVE_PX)).sum() <= 10, (refiner.name, int(lost.sum()))
        result = scan.scan_room(image, s.labels, s.geometry(stride=4), s.f, refiner)
        for x in result.surfaces:
            assert x.alpha[truth].max() == 0, (refiner.name, x.id)


@pytest.mark.parametrize("dl", [0, 3])
def test_floor_textured_leg_with_exact_labels_is_kept(dl):
    """The same for a thin leg (it lost 36 % before): the leg itself keeps all but its
    outer pixel ring (and a few isolated pixels) and gets no tile. Only its foot, where it meets the floor, is left
    to chance: its points are on the floor plane and its colour is the floor's."""
    s = Scene(obj=LEG)
    truth = s.labels == OBJECT
    image = floor_textured(s, dl)
    foot = truth & (np.arange(s.h)[:, None] > np.nonzero(truth)[0].max() - 12)
    body = truth & ~foot
    lost = truth & (refine(s, s.labels, objects.ClassicRefiner(), image) != OBJECT)
    depth = cv2.distanceTransform(truth.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    assert (lost & body & (depth > objects.FREE_REMOVE_PX)).sum() <= 10  # was 440 px of 1219 lost
    assert (lost & foot).sum() < 0.5 * foot.sum()
    result = scan.scan_room(image, s.labels, s.geometry(stride=4), s.f)
    for x in result.surfaces:
        assert x.alpha[body].max() == 0, x.id
        assert (x.alpha[foot] > 0).sum() <= 20, (x.id, int((x.alpha[foot] > 0).sum()))


@pytest.mark.parametrize("stride, dl", [(4, 10), (8, 0), (8, 3)])
def test_leg_narrower_than_the_point_grid_is_kept(stride, dl):
    """A 15 mm leg (3-5 px) labelled exactly, with the floor's texture: no grid point
    falls on it at stride 8, so the points around it "prove" floor, and it fits in the
    free ring. Narrow parts may only lose outer pixels off their centre ridge."""
    s = Scene(obj=(-1200.0, -1185.0, 3000.0, 3015.0, 700.0))
    truth = s.labels == OBJECT
    assert 2 <= truth.sum(1).max() <= 6
    image = floor_textured(s, dl)
    geo = s.geometry(stride=stride)
    out = objects.refine_objects(image, s.labels, objects.ClassicRefiner(), geo, layout.fit_room_planes(s.labels, geo))
    kept = (out == OBJECT) & truth
    rows = np.nonzero(truth.any(1))[0][1:-1]  # the 1-px end rows may go
    assert kept[rows].any(1).all()  # a cross-section survives in every row
    result = scan.scan_room(image, s.labels, geo, s.f)
    for x in result.surfaces:
        assert x.alpha[truth].max() == 0, (x.id, int((x.alpha[truth] > 0).sum()))


def _short(label: np.ndarray, px: int) -> np.ndarray:
    """A plausible model mask that is `px` short all round."""
    return cv2.erode(label.astype(np.uint8), np.ones((2 * px + 1,) * 2, np.uint8)).astype(bool)


def test_unrefinable_labels_are_kept_and_grown(monkeypatch):
    """When no outline is accepted the label stays, grown by COARSE_GROW_PX (when unsure
    the pixel is the object's)."""
    s = Scene(obj=BOX)
    labels = coarsen(s.labels)
    monkeypatch.setattr(objects.ClassicRefiner, "refine", lambda self, img, regions, band: [None] * len(regions))
    out = objects.refine_objects(s.image, labels, objects.ClassicRefiner())
    obj = labels == OBJECT
    grown = cv2.dilate(obj.astype(np.uint8), objects._disk(objects.COARSE_GROW_PX)).astype(bool)
    assert np.array_equal(out == OBJECT, grown)


def test_objects_away_from_surfaces_are_left_alone():
    s = Scene(obj=BOX)
    labels = s.labels.copy()
    labels[np.isin(labels, (FLOOR, WALL))] = 0  # OTHER all around: nothing to tile next to it
    out = objects.refine_objects(s.image, coarsen(labels), objects.ClassicRefiner())
    assert np.array_equal(out, coarsen(labels))


def test_get_refiner_never_loads_sam_when_disabled(monkeypatch):
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setattr(segment, "_segmenter", None)
    assert isinstance(objects.get_refiner("r1"), objects.ClassicRefiner)


def test_refinement_speed_full_resolution():
    counter = (-1500.0, 1500.0, 2600.0, 3200.0, 500.0)
    s = Scene(f=1200.0, size=(1600, 1200), pitch_deg=10, yaw_deg=30, side_wall_x=-2000.0, ceiling_y=-1300.0,
              counter=counter, obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0), rug=(-600.0, 600.0, 1800.0, 2400.0))
    labels = coarsen(s.labels)
    t0 = time.perf_counter()
    objects.refine_objects(s.image, labels, objects.ClassicRefiner())
    dt = time.perf_counter() - t0
    print(f"\nrefine_objects (classic) 1600x1200: {dt:.3f} s")
    assert dt < 5.0  # typically ~0.6 s; the limit only catches a blow-up


class _BoxSam:
    """Stands in for the SAM 2 segmenter: for each box prompt, the true object inside
    the box; for a box over more than `max_frac` of the photo, a wrong part of it (its
    top-left quarter: SAM on one region of touching furniture spanning the photo)."""

    def __init__(self, truth, max_frac=0.1):
        self.truth, self.max_frac, self.boxes = truth, max_frac, []

    def predict_boxes(self, room_id, image_bgr, boxes, points, point_labels=None):
        h, w = self.truth.shape
        out = []
        for x0, y0, x1, y1 in np.asarray(boxes).astype(int):
            self.boxes.append((x0, y0, x1, y1))
            m = np.zeros((h, w), bool)
            if (x1 - x0) * (y1 - y0) > self.max_frac * h * w:
                m[y0:(y0 + y1) // 2, x0:(x0 + x1) // 2] = True
            else:
                m[y0:y1 + 1, x0:x1 + 1] = self.truth[y0:y1 + 1, x0:x1 + 1]
            out.append(np.stack([m, m, m]))
        return out


def test_region_too_big_for_one_sam_box_is_refined_in_tiles():
    # One large object region (touching furniture): SAM fails on its whole box, so it is
    # prompted tile by tile along the outline instead of falling back to GrabCut.
    s = Scene(obj=(-1500.0, 300.0, 2600.0, 3400.0, 200.0))
    truth = s.labels == OBJECT
    assert truth.mean() > 0.1
    sam = _BoxSam(truth)
    out = refine(s, coarsen(s.labels), objects.SamRefiner(sam, "tiles"))
    small = [b for b in sam.boxes if (b[2] - b[0]) * (b[3] - b[1]) <= 0.1 * truth.size]
    assert len(small) >= 4  # tiles were prompted
    wrong = (out == OBJECT) != truth
    assert wrong.sum() < 60, int(wrong.sum())


def test_the_refinement_says_what_it_did():
    s = Scene(obj=BOX)
    labels = coarsen(s.labels)
    geo = s.geometry(stride=4)
    trace = []
    out = objects.refine_objects(s.image, labels, objects.ClassicRefiner(), geo,
                                 layout.fit_room_planes(labels, geo), trace=trace)
    assert trace
    t = max(trace, key=lambda t: t["label_px"])  # the box (coarse labels may leave a speck beside it)
    assert t["via"] == "classic" and 0 < t["label_px"] <= int((labels == OBJECT).sum())
    assert set(t) == {"roi", "label_px", "via", "proposed_px", "cut_px", "dropped_px", "released_px",
                      "blocked_px", "added_px"}
    assert t["dropped_px"] + t["blocked_px"] == t["cut_px"] > 0
    assert t["released_px"] == 0
    # and nothing about the result depends on asking
    assert np.array_equal(out, objects.refine_objects(s.image, labels, objects.ClassicRefiner(), geo,
                                                      layout.fit_room_planes(labels, geo)))


def reflective(s: Scene, dark: int = 60) -> np.ndarray:
    """The scene's object as a mirror-like fixture: every third column of it shows the surface
    behind it (the photo with the object painted out), the rest is `dark` levels darker. So next
    to any pixel of a halo there is an object pixel that looks just like it, as on chrome."""
    obj = s.labels == OBJECT
    behind = cv2.inpaint(s.image, obj.astype(np.uint8), 5, cv2.INPAINT_TELEA)
    image = s.image.copy()
    image[obj] = np.clip(behind[obj].astype(np.int16) - dark, 0, 255).astype(np.uint8)
    cols = (np.arange(s.w)[None, :] % 3 == 0) & obj
    image[cols] = behind[cols]
    return image


def fatten(labels: np.ndarray, px: int) -> np.ndarray:
    """OBJECT grown by `px` all round: a label model's blob."""
    out = labels.copy()
    out[cv2.dilate((labels == OBJECT).astype(np.uint8), objects._disk(px)).astype(bool)] = OBJECT
    return out


@pytest.mark.xfail(strict=True, reason="the photo's colour does not prove a halo on a mirror-like fixture: "
                   "37 % of a box's and 43 % of a leg's label halo stays (docs/acceptance-edges.md); "
                   "a release rule was tried and parked, 2026-11-29")
@pytest.mark.parametrize("obj", [BOX, LEG], ids=["box", "leg"])
def test_a_mirror_like_fixture_loses_its_label_halo(obj):
    """A known gap. Chrome reflects the wall, so a halo pixel always looks like some object pixel
    nearby (the colour proof keeps it), and the depth grid has no point on a thin pipe (the depth
    proof cannot take it): 37 % of a box's label halo and 43 % of a leg's stay on the object."""
    s = Scene(obj=obj)
    truth = s.labels == OBJECT
    image, labels = reflective(s), fatten(s.labels, 3)
    halo = (labels == OBJECT) & ~truth
    depth = cv2.distanceTransform(truth.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    for refiner in (_FakeSam(_truth_crop(s)), objects.ClassicRefiner()):
        trace = []
        geo = s.geometry(stride=4)
        out = objects.refine_objects(image, labels, refiner, geo, layout.fit_room_planes(labels, geo), trace=trace)
        left = halo & (out == OBJECT)
        assert left.sum() <= 0.1 * halo.sum(), (refiner.name, int(left.sum()), int(halo.sum()))
        lost = truth & (out != OBJECT)
        assert (lost & (depth > objects.FREE_REMOVE_PX)).sum() <= 10, (refiner.name, int(lost.sum()))


def test_a_thin_fixture_under_a_very_fat_label_is_refined():
    """A leg 11 px wide under a label 23 px wide: its true outline overlaps the label by less
    than MIN_IOU and was rejected whole - all 1960 px of halo stayed, grown by two more."""
    s = Scene(obj=LEG)
    truth = s.labels == OBJECT
    labels = fatten(s.labels, 6)
    halo = (labels == OBJECT) & ~truth
    trace = []
    out = refine_traced(s, labels, _FakeSam(_truth_crop(s)), s.image, trace)
    assert trace[0]["via"] == "sam2"
    assert (halo & (out == OBJECT)).sum() <= 0.1 * halo.sum(), int((halo & (out == OBJECT)).sum())
    assert (truth & (out != OBJECT)).sum() <= 0.05 * truth.sum()


def test_a_model_that_kept_a_corner_of_the_object_still_disagrees():
    label = np.zeros((60, 60), bool)
    label[10:50, 10:50] = True
    corner = np.zeros_like(label)
    corner[10:20, 10:20] = True  # inside the label, but 6 % of it
    assert not objects._agrees(corner, label)
    assert not objects._agrees(None, label)
    assert not objects._agrees(np.zeros_like(label), label)
    inside = np.zeros_like(label)
    inside[10:50, 22:38] = True  # the thin object the fat label was drawn around: IoU 0.4
    assert objects._iou(inside, label) < objects.MIN_IOU and objects._agrees(inside, label)
