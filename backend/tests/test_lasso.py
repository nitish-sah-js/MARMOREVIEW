"""Loop edits of a hand selection (pipeline/lasso.py) against Scene ground truth.

Loops are drawn the way a user does: roughly, a few percent outside the thing they mean."""
import time

import cv2
import numpy as np
import pytest

from app.pipeline import lasso
from app.pipeline.labels import FLOOR, OBJECT, WALL

from .synthetic import Scene

BOX = (-1200.0, -400.0, 3000.0, 3600.0, 600.0)  # a cabinet on the floor, against the wall


def rough_loop(target: np.ndarray, grow_frac: float = 0.03, seed: int = 0) -> list[tuple[float, float]]:
    """A freehand loop around `target`: its outline grown by ~`grow_frac` of the short side,
    wobbling in and out, clipped to the photo, as a polygon of ~2 px steps."""
    h, w = target.shape
    r = max(2, int(grow_frac * min(h, w)))
    grown = cv2.dilate(target.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1,) * 2))
    contours, _ = cv2.findContours(grown, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(contours, key=cv2.contourArea)[:, 0, :].astype(np.float64)
    rng = np.random.default_rng(seed)
    wobble = np.convolve(rng.normal(0, r / 3, len(c)), np.ones(15) / 15, mode="same")
    centre = c.mean(0)
    out = c + (c - centre) / np.linalg.norm(c - centre, axis=1, keepdims=True) * wobble[:, None]
    out[:, 0] = np.clip(out[:, 0], 0, w - 1)
    out[:, 1] = np.clip(out[:, 1], 0, h - 1)
    return [tuple(p) for p in out[::2]]


def drawn(shape, poly) -> np.ndarray:
    """The loop as the edit uses it (points near the photo's edge snapped onto it)."""
    return lasso.loop_mask(shape, lasso.snap_to_border(poly, shape))


def iou(a: np.ndarray, b: np.ndarray) -> float:
    return float((a & b).sum() / max((a | b).sum(), 1))


class _BoxSam:
    """Stands in for SAM 2: for a box prompt, three candidates — a sliver, the true
    target inside the box, the whole box (as SAM's tile / surface / everything)."""

    def __init__(self, truth):
        self.truth, self.calls = truth, []

    def predict_boxes(self, room_id, image_bgr, boxes, points, point_labels=None):
        h, w = self.truth.shape
        out = []
        for (x0, y0, x1, y1), pts in zip(np.asarray(boxes).astype(int), np.asarray(points)):
            self.calls.append((room_id, (x0, y0, x1, y1), pts.tolist(),
                               None if point_labels is None else np.asarray(point_labels).tolist()))
            inside = np.zeros((h, w), bool)
            inside[y0:y1 + 1, x0:x1 + 1] = True
            sliver = np.zeros((h, w), bool)
            sliver[y0:y0 + 3, x0:x1 + 1] = True
            out.append(np.stack([sliver, self.truth & inside, inside]))
        return out


class _FailingSam:
    def predict_boxes(self, *a, **k):
        return None  # SAM ran out of memory: the classical path takes over


# ------------------------------------------------------------------ basics


def test_loop_mask_fills_polygon():
    m = lasso.loop_mask((100, 200), [(10, 10), (110, 10), (110, 60), (10, 60)])
    assert m.dtype == bool and m.shape == (100, 200)
    assert m[30, 50] and not m[80, 50] and not m[30, 150]
    assert abs(int(m.sum()) - 101 * 51) < 200


@pytest.mark.parametrize("poly", [[(1, 1), (5, 5)], [(1, 1), (3, 1), (3, 3), (1, 3)], [(-50, -50), (-10, -50), (-10, -10)]])
def test_rejects_degenerate_loops(poly):
    img = np.zeros((100, 200, 3), np.uint8)
    with pytest.raises(ValueError):
        lasso.apply_loop(img, poly, "redraw")


def test_add_and_cut_need_a_selection():
    img = np.zeros((100, 200, 3), np.uint8)
    poly = [(10, 10), (110, 10), (110, 60), (10, 60)]
    for mode in ("add", "cut"):
        with pytest.raises(ValueError):
            lasso.apply_loop(img, poly, mode, base=None)
    with pytest.raises(ValueError):
        lasso.apply_loop(img, poly, "grow")


# ------------------------------------------------------------------ redraw


def test_redraw_takes_the_surface_inside_a_rough_loop():
    s = Scene()
    truth = s.floor
    poly = rough_loop(truth)
    loop = drawn(truth.shape, poly)
    out = lasso.apply_loop(s.image, poly, "redraw")
    assert not (out & ~loop).any()  # never outside the loop
    assert iou(out, truth) > 0.97, iou(out, truth)


def test_redraw_leaves_furniture_out_using_the_labels():
    s = Scene(obj=BOX)
    truth = s.floor
    poly = rough_loop(truth | (s.labels == OBJECT))  # loop drawn around floor and cabinet
    out = lasso.apply_loop(s.image, poly, "redraw", labels=s.labels)
    assert iou(out, truth) > 0.95, iou(out, truth)
    obj = s.labels == OBJECT
    assert (out & obj).sum() < 0.02 * obj.sum()


def test_redraw_with_sam_prefers_the_candidate_matching_the_loop():
    s = Scene(obj=BOX)
    truth = s.floor
    sam = _BoxSam(truth)
    poly = rough_loop(truth | (s.labels == OBJECT))
    out = lasso.apply_loop(s.image, poly, "redraw", segmenter=sam, room_id="r1")
    assert len(sam.calls) == 1 and sam.calls[0][0] == "r1"
    assert iou(out, truth) > 0.97, iou(out, truth)


def test_redraw_when_sam_fails_falls_back():
    s = Scene()
    out = lasso.apply_loop(s.image, rough_loop(s.floor), "redraw", segmenter=_FailingSam())
    assert iou(out, s.floor) > 0.97


# ------------------------------------------------------------------ add


def _missing_blob(s: Scene) -> np.ndarray:
    """A blob of floor the selection missed (an area the scan called an object)."""
    h, w = s.floor.shape
    blob = np.zeros((h, w), np.uint8)
    cv2.ellipse(blob, (int(0.3 * w), int(0.8 * h)), (int(0.08 * w), int(0.06 * h)), 0, 0, 360, 1, -1)
    return blob.astype(bool) & s.floor


@pytest.mark.parametrize("sam", [False, True])
def test_add_recovers_a_missed_part(sam):
    s = Scene()
    truth = s.floor
    missing = _missing_blob(s)
    base = truth & ~missing
    poly = rough_loop(missing, 0.02)
    loop = drawn(truth.shape, poly)
    seg = _BoxSam(truth) if sam else None
    out = lasso.apply_loop(s.image, poly, "add", base=base, segmenter=seg)
    assert not (base & ~out).any()  # adding never removes
    assert not ((out & ~base) & ~loop).any()  # ...and only adds inside the loop
    assert (out & missing).sum() > 0.97 * missing.sum()
    assert iou(out, truth) > 0.99


def test_add_does_not_take_the_wall_inside_the_loop():
    s = Scene()
    truth = s.floor
    h, w = truth.shape
    # The selection missed a strip of floor along the wall base; the loop around it
    # also covers some wall.
    ys = np.nonzero(truth.any(1))[0]
    top = ys.min()
    missing = truth & (np.arange(h)[:, None] < top + 30)
    base = truth & ~missing
    poly = [(0.2 * w, top - 40), (0.8 * w, top - 40), (0.8 * w, top + 45), (0.2 * w, top + 45)]
    loop = drawn(truth.shape, poly)
    out = lasso.apply_loop(s.image, poly, "add", base=base)
    gained = out & ~base
    assert (gained & ~truth).sum() < 0.03 * loop.sum()  # hardly any wall
    assert (gained & missing & loop).sum() > 0.9 * (missing & loop).sum()


# ------------------------------------------------------------------ cut


@pytest.mark.parametrize("sam", [False, True])
def test_cut_removes_furniture_the_selection_bled_onto(sam):
    s = Scene(obj=BOX)
    obj = s.labels == OBJECT
    truth = s.floor
    base = truth | obj  # the selection bled onto the cabinet
    poly = rough_loop(obj, 0.03)
    loop = drawn(truth.shape, poly)
    seg = _BoxSam(obj) if sam else None
    out = lasso.apply_loop(s.image, poly, "cut", base=base, segmenter=seg)
    assert not (out & ~base).any()  # cutting never adds
    assert not ((base & ~out) & ~loop).any()  # ...and only cuts inside the loop
    assert (out & obj).sum() < 0.03 * obj.sum()
    kept = truth & loop
    assert (out & kept).sum() > 0.9 * kept.sum()


def test_cut_without_anything_left_is_empty_not_an_error():
    s = Scene()
    base = np.zeros(s.floor.shape, bool)
    base[300:340, 300:360] = True
    out = lasso.apply_loop(s.image, [(280, 280), (380, 280), (380, 360), (280, 360)], "cut", base=base)
    assert out.dtype == bool and not out.any()


# ------------------------------------------------------------------ objects in the loop: circled or crossed

RUG = (-600.0, 600.0, 1800.0, 2400.0)
LEG = (-1200.0, -1170.0, 3000.0, 3030.0, 700.0)


class _InstanceSam:
    """Stands in for SAM 2's point prompts: for a point, a few-pixel blob, the true
    object under it (from `instances`, an int map, 0 = none; the most confident) and
    the whole photo."""

    def __init__(self, instances):
        self.instances, self.points = instances, []

    def predict_points(self, room_id, image_bgr, points):
        out = []
        for x, y in np.asarray(points).astype(int):
            self.points.append((x, y))
            blob = np.zeros(self.instances.shape, bool)
            blob[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3] = True
            k = self.instances[y, x]
            inst = self.instances == k if k else blob
            out.append((np.stack([blob, inst, np.ones_like(blob)]), np.array([0.5, 0.9, 0.3], np.float32)))
        return out


def test_add_takes_an_object_circled_whole():
    # The user circles the whole rug: they want the floor tiled over it, though it looks nothing like the floor.
    s = Scene(rug=RUG)
    rug = s.labels == OBJECT
    base = s.floor
    poly = rough_loop(rug, 0.02)
    out = lasso.apply_loop(s.image, poly, "add", base=base, labels=s.labels)
    assert not (base & ~out).any()
    assert (out & rug).sum() > 0.97 * rug.sum()


def test_add_keeps_out_an_object_the_loop_only_crosses():
    # A strip of floor in front of the cabinet was missed; the loop around it also covers
    # the cabinet's lower part, which must not be added.
    s = Scene(obj=BOX)
    cab = s.labels == OBJECT
    h, w = cab.shape
    ys, xs = np.nonzero(cab)
    strip = s.floor & (np.arange(h)[:, None] > ys.max()) & (np.arange(h)[:, None] < ys.max() + 40) \
        & (np.arange(w)[None] > xs.min()) & (np.arange(w)[None] < xs.max())
    base = s.floor & ~strip
    y_mid = int(ys.min() + 0.6 * (ys.max() - ys.min()))
    poly = [(xs.min() - 20, y_mid), (xs.max() + 20, y_mid), (xs.max() + 20, ys.max() + 50), (xs.min() - 20, ys.max() + 50)]
    out = lasso.apply_loop(s.image, poly, "add", base=base, labels=s.labels)
    assert (out & cab).sum() < 0.01 * cab.sum()
    assert (out & strip).sum() > 0.9 * strip.sum()


def test_cut_keeps_the_surface_around_a_thin_object():
    # A loose loop around a thin leg: the floor inside the loop must stay.
    s = Scene(obj=LEG)
    leg = s.labels == OBJECT
    base = s.floor | leg
    poly = rough_loop(leg, 0.05)
    loop = drawn(leg.shape, poly)
    out = lasso.apply_loop(s.image, poly, "cut", base=base, labels=s.labels)
    assert (out & leg).sum() < 0.03 * leg.sum()
    kept = s.floor & loop
    assert (out & kept).sum() > 0.95 * kept.sum()


def test_sam_tells_apart_objects_the_labels_merged():
    # The labels join the rug to the cabinet (touching furniture). By the labels alone the
    # rug is part of an object the loop crosses; SAM sees the rug on its own, circled whole.
    s = Scene(obj=BOX, rug=RUG)
    obj = s.labels == OBJECT
    n, inst = cv2.connectedComponents(obj.astype(np.uint8))
    assert n == 3  # rug and cabinet, apart
    rug = inst == inst[np.nonzero(obj)[0].max(), np.nonzero(obj)[1][np.nonzero(obj)[0].argmax()]]
    merged = s.labels.copy()
    ys, xs = np.nonzero(rug)
    cab = obj & ~rug
    cy, cx = np.nonzero(cab)
    bridge = np.zeros(obj.shape, np.uint8)
    cv2.line(bridge, (int(xs.mean()), int(ys.mean())), (int(cx.mean()), int(cy.mean())), 1, 9)
    merged[bridge.astype(bool) & ~obj] = OBJECT  # a labelled bridge between the two
    assert cv2.connectedComponents((merged == OBJECT).astype(np.uint8))[0] == 2
    base = s.floor & (merged != OBJECT)
    poly = rough_loop(rug, 0.02)
    classic = lasso.apply_loop(s.image, poly, "add", base=base, labels=merged)
    assert (classic & rug).sum() < 0.5 * rug.sum()  # crossed by the labels' account
    sam = _InstanceSam(inst)
    out = lasso.apply_loop(s.image, poly, "add", base=base, labels=merged, segmenter=sam)
    assert sam.points
    assert (out & rug).sum() > 0.97 * rug.sum()
    assert (out & cab).sum() == 0


def test_redraw_ignores_labels_that_call_the_surface_an_object():
    # The labeller called the floor an object; the user circles it: labels are ignored.
    s = Scene()
    wrong = s.labels.copy()
    wrong[s.floor] = OBJECT
    out = lasso.apply_loop(s.image, rough_loop(s.floor), "redraw", labels=wrong)
    assert iou(out, s.floor) > 0.97, iou(out, s.floor)


# ------------------------------------------------------------------ the photo's edge


def _short_of_the_edge(poly, shape, px=8.0):
    """The loop as a hand draws it along the photo's edge: a few px short of it."""
    h, w = shape
    return [(min(max(x, px), w - 1 - px), min(max(y, px), h - 1 - px)) for x, y in poly]


def test_loop_drawn_short_of_the_photo_edge_reaches_it():
    s = Scene()
    shape = s.floor.shape
    edge = np.zeros(shape, bool)
    edge[-12:], edge[:, :12], edge[:, -12:] = True, True, True
    poly = _short_of_the_edge(rough_loop(s.floor), shape)
    out = lasso.apply_loop(s.image, poly, "redraw")
    strip = s.floor & edge
    assert (out & strip).sum() > 0.97 * strip.sum()
    assert iou(out, s.floor) > 0.98, iou(out, s.floor)


def test_loop_far_from_the_edge_is_not_moved():
    m = lasso.loop_mask((200, 300), lasso.snap_to_border([(40, 40), (200, 40), (200, 150), (40, 150)], (200, 300)))
    assert m[100, 100] and not m[20, 20] and not m[190, 290]
    snapped = lasso.snap_to_border([(5, 100), (150, 196), (297, 3)], (200, 300))
    assert snapped == [(0.0, 100.0), (150.0, 199.0), (299.0, 0.0)]


# ------------------------------------------------------------------ depth


def _wall_coloured_cabinet():
    """The cabinet painted with the wall's own texture and labelled wall (like a window
    reveal in the wall's tiles): colour and labels both say wall, only depth says not."""
    s = Scene(obj=BOX)
    cab = s.labels == OBJECT
    ys = np.nonzero(cab)[0]
    shifted = np.roll(s.image, int(ys.max() - ys.min()) + 10, axis=0)  # the wall above, moved down
    image = s.image.copy()
    image[cab] = shifted[cab]
    labels = s.labels.copy()
    labels[cab] = WALL
    return s, cab, image, labels


def test_redraw_drops_what_is_off_the_wall_plane():
    s, cab, image, labels = _wall_coloured_cabinet()
    poly = rough_loop(s.wall | cab)
    loop = drawn(cab.shape, poly)
    flat = lasso.apply_loop(image, poly, "redraw", labels=labels)
    assert (flat & cab & loop).sum() > 0.5 * (cab & loop).sum()  # colour alone takes it
    out = lasso.apply_loop(image, poly, "redraw", labels=labels, geo=s.geometry(stride=4))
    assert (out & cab).sum() < 0.03 * (cab & loop).sum()
    assert iou(out, s.wall) > 0.97, iou(out, s.wall)


def test_add_is_not_depth_gated():
    # Add is the user saying "this is surface": what it adds stays even off the plane
    # (MoGe's points bend at the photo's edges; a gate there undid the user's adds).
    s = Scene()
    h, w = s.floor.shape
    strip = s.floor & (np.arange(w)[None] < 30)
    base = s.floor & ~strip
    geo = s.geometry(stride=4)
    geo.points[:, :10] *= 1.3  # the points bend along the photo's left edge
    poly = [(0, 0.6 * h), (60, 0.6 * h), (60, h - 1), (0, h - 1)]
    out = lasso.apply_loop(s.image, poly, "add", base=base, geo=geo)
    assert (out & strip & drawn(strip.shape, poly)).sum() > 0.95 * (strip & drawn(strip.shape, poly)).sum()


@pytest.mark.parametrize("mode", ["redraw", "add", "cut"])
def test_exact_shape_is_applied_as_drawn(mode):
    # Manual correction: no model, no gate, no snapping to the photo.
    s = Scene(obj=BOX)
    base = s.floor.copy()
    poly = [(100, 400), (500, 380), (520, 600), (90, 620)]
    shape_mask = drawn(base.shape, poly)
    out = lasso.apply_loop(s.image, poly, mode, base=None if mode == "redraw" else base,
                           labels=s.labels, geo=s.geometry(stride=4), snap=False)
    want = {"redraw": shape_mask, "add": base | shape_mask, "cut": base & ~shape_mask}[mode]
    assert (out == want).all()


def test_depth_gate_without_a_plane_changes_nothing():
    s = Scene()
    mask = s.floor.copy()
    geo = s.geometry(stride=4)
    geo.valid[:] = False  # MoGe gave nothing usable
    assert (lasso.gate_by_depth(s.image, mask, mask, geo) == mask).all()


# ------------------------------------------------------------------ straight edge

H, W = 400, 600  # band: trim 6 % of 400 = 24 px, fill 3 % = 12 px


def _wavy_top(top: int, amp: int, x0: int = 0, x1: int = W) -> np.ndarray:
    """A selection below a wavy top edge (y = top +- amp), between columns x0..x1."""
    m = np.zeros((H, W), bool)
    for x in range(x0, x1):
        m[top + int(round(amp * np.sin(x / 9.0))):, x] = True
    return m


def test_edge_trims_overflow_and_fills_gaps_up_to_the_line():
    base = _wavy_top(200, 6)  # the top edge wobbles 194..206
    out = lasso.apply_edge(base, (100, 200, 500, 200))
    cols = slice(110, 491)  # along the drawn line (ends excluded: pixel rounding)
    assert not out[:200, cols].any()  # overflow above the line trimmed
    assert out[200:, cols].all()  # gaps below it filled
    # beyond the drawn line's ends nothing changes
    assert (out[:, :95] == base[:, :95]).all() and (out[:, 506:] == base[:, 506:]).all()


def test_edge_keeps_the_bigger_side():
    base = _wavy_top(200, 6)
    flipped = base[::-1]  # the selection is above the line now
    out = lasso.apply_edge(flipped, (100, 199, 500, 199))
    assert out[:199, 110:491].all() and not out[200:, 110:491].any()
    # the line's direction does not matter
    assert (lasso.apply_edge(flipped, (500, 199, 100, 199)) == out).all()


def test_edge_reaches_only_its_bands():
    base = np.zeros((H, W), bool)
    base[200:, :] = True
    base[150:170, 200:260] = True  # a piece 30..50 px past the line: beyond the trim band
    base[185:200, 300:360] = True  # overflow 1..15 px past it: trimmed
    out = lasso.apply_edge(base, (100, 200, 500, 200))
    assert out[150:170, 200:260].all()
    assert not out[185:200, 300:360].any()
    gap = np.zeros((H, W), bool)
    gap[230:, :] = True  # the selection stops 30 px short of the line: more than the fill band
    out = lasso.apply_edge(gap, (100, 200, 500, 200))
    assert (out == gap).all()  # not a gap to close (a doorway, a step): left alone


def test_edge_fill_stops_at_the_selection_not_beyond():
    base = np.zeros((H, W), bool)
    base[205:, :] = True  # 5 px short of the line
    base[205:260, 300:340] = False  # a hole in the selection (an object cut out) just inside
    out = lasso.apply_edge(base, (100, 200, 500, 200))
    assert out[200:205, 110:291].all()  # the gap is closed...
    assert not out[205:260, 300:340].any()  # ...but the hole further in stays a hole


def test_edge_on_a_slanted_line():
    base = np.zeros((H, W), bool)
    yy, xx = np.mgrid[:H, :W]
    base[yy > 0.3 * xx + 150 + 4 * np.sin(xx / 7.0)] = True
    out = lasso.apply_edge(base, (100, 180, 500, 300))
    d = (yy - (0.3 * xx + 150)) / np.hypot(0.3, 1)  # signed distance to the drawn line
    along = (xx > 115) & (xx < 485)
    assert not out[along & (d < -0.75)].any()
    assert out[along & (d > 0.75) & (d < 12)].all()


def test_edge_line_to_the_photo_border_reaches_it():
    base = _wavy_top(200, 6)
    out = lasso.apply_edge(base, (4, 200, W - 5, 200))  # stopped a few px short of both sides
    assert not out[:200, :].any() and out[200:, :].all()


def test_edge_rejects_unusable_lines():
    base = _wavy_top(200, 6)
    with pytest.raises(ValueError):
        lasso.apply_edge(base, (100, 200, 104, 201))  # a slip of the finger
    with pytest.raises(ValueError):
        lasso.apply_edge(base, (100, 40, 500, 40))  # nowhere near the selection
    with pytest.raises(ValueError):
        lasso.apply_edge(base, (100, 200, float("nan"), 200))


# ------------------------------------------------------------------ speed


def test_large_loop_is_interactive():
    s = Scene(f=1200.0, size=(1600, 1200), obj=BOX)
    poly = rough_loop(s.floor | (s.labels == OBJECT))
    t = time.perf_counter()
    out = lasso.apply_loop(s.image, poly, "redraw", labels=s.labels)
    dt = time.perf_counter() - t
    print(f"\nredraw 1600x1200: {dt:.2f} s")
    assert iou(out, s.floor) > 0.95, iou(out, s.floor)
    assert dt < 2.0  # typically well under a second; the limit only catches a blow-up
