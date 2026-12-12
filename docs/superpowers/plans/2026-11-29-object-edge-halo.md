# The Halo Around Objects Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tile runs up to the photo's real edge of an object wherever the photo shows that edge clearly, so the rim of old surface around fixtures is gone, and nothing changes where the photo does not show it.

**Architecture:** One new measure, `pipeline/edges.py`: which pixels of an outline lie on a step in the photo. The object refinement (`objects.py`) uses it as a third proof for taking a labelled halo off, and stops rejecting a thin object's outline for being thin. The coverage (`coverage.py`) uses it to drop the safety ring next to a trusted outline. A real-room script measures the rim before and after.

**Tech Stack:** Python 3.12, NumPy, OpenCV (`cv2`), pytest. No new dependency. No model is loaded in a test.

**Spec:** `docs/superpowers/specs/2026-11-29-object-edge-halo-design.md` (the measurements every threshold below comes from; read it first).

## Global Constraints

- Run from `backend/`: tests `.venv/Scripts/python -m pytest -q -p no:warnings`; one test `... tests/test_objects.py::test_name`.
- The working tree has uncommitted work in many files. Commit **only the files a task names**, by path. Never `git add -A`, never `git add .`.
- Python files are CRLF. Edit with a tool that keeps line endings; a patch that matches on `\n` misses.
- **No tile on an object:** every surface alpha is exactly 0 on every pixel labelled OBJECT. No task may weaken this.
- "An unsure pixel is the object's" stays the rule wherever the outline is not supported by the photo.
- The camouflage tests pass **unchanged**: `test_floor_textured_box_with_exact_labels_is_kept`, `test_floor_textured_leg_with_exact_labels_is_kept`, `test_leg_narrower_than_the_point_grid_is_kept`. A task that needs to edit them has gone wrong: stop and report.
- Constants live at the top of their module with a comment that says what they are for and where the number came from, as `objects.py` and `coverage.py` do.
- A new `MARBLE_*` switch is read per call (`os.environ.get` inside the function) and named in `README.md`; `tests/test_readme.py::test_every_setting_is_mentioned` fails otherwise.
- The fits and the depth points stay in the model's millimetres; nothing here touches `roomscale.py`.
- Tests never load SAM 2, MoGe or the label model. The real-room script does: run it with no test running (one 6 GB card).
- A changed pixel in `tests/reference/*.png` is re-frozen deliberately (`scripts/freeze_reference.py --update`) and said in the commit message.
- Do not run `scripts/rescan_rooms.py --run`: it rewrites the customers' scans and needs the owner's word.

## Review Focus

1. **A fixture the photo cuts off at its border** (a pipe leaving the frame): the measure must not crash or claim support where one side has no pixels. Test in Task 1.
2. **Furniture the colour of the floor with a thin line near its edge** (a moulding, a grout joint in a tiled plinth): a line is not a step; nothing is taken off. Test in Task 3.
3. **A dim, low-contrast photo** where no outline reaches the step threshold: the result is today's, pixel for pixel. Test in Task 3.
4. **A thin fixture under a very fat label** (a towel rail the label model drew three times its width): its true outline is accepted and its halo goes. Test in Task 4.
5. **A surface the customer fixed by hand** next to a fixture: it is cut by the same rule as a scanned one, not left with the plain margin. Test in Task 5.

---

### Task 1: The measure - which outline pixels lie on a step in the photo

**Files:**
- Create: `backend/app/pipeline/edges.py`
- Test: `backend/tests/test_edges.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `edges.STEP_REACH_PX = 4`, `edges.STEP_CONTRAST = 15.0`, `edges.SUPPORT_WINDOW_PX = 4`, `edges.SUPPORT_FRAC = 0.6`
  - `edges.outline(mask: np.ndarray) -> np.ndarray` - bool, the mask's pixels with a 4-neighbour outside it (`mask & ~erode(mask, 3x3)`).
  - `edges.step_contrast(image_bgr: np.ndarray, mask: np.ndarray, reach: int = STEP_REACH_PX) -> np.ndarray` - float32 `(h, w)`: the 8-bit Lab distance between the mean colour of the mask's pixels and of the pixels outside it within `reach` px, the mask's outermost ring left out of the inside and the ring around it left out of the outside; 0 where either side has fewer than 3 pixels in reach.
  - `edges.supported_outline(image_bgr: np.ndarray, mask: np.ndarray) -> np.ndarray` - bool `(h, w)`, a subset of `outline(mask)`: the outline pixels around which at least `SUPPORT_FRAC` of the outline pixels within `SUPPORT_WINDOW_PX` have `step_contrast >= STEP_CONTRAST`.
  - `edges.edge_trust_enabled() -> bool` - `os.environ.get("MARBLE_EDGE_TRUST", "on") != "off"`.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_edges.py`

```python
"""Which pixels of an outline lie on a step in the photo (`pipeline/edges.py`)."""
import cv2
import numpy as np

from app.pipeline import edges
from app.pipeline.labels import OBJECT

from .synthetic import Scene
from .test_objects import BOX, floor_textured


def _two_greys():
    img = np.full((80, 80, 3), 100, np.uint8)
    img[:, 40:] = 160
    return img


def test_the_side_on_a_step_is_supported_and_the_others_are_not():
    mask = np.zeros((80, 80), bool)
    mask[20:60, 40:70] = True  # its left side runs along the step, the rest lies in flat grey
    sup = edges.supported_outline(_two_greys(), mask)
    assert sup.dtype == bool and sup.shape == mask.shape
    assert sup[26:54, 40].all()
    assert not sup[26:54, 69].any()
    assert not (sup & ~edges.outline(mask)).any()


def test_a_thin_line_is_not_a_step():
    img = np.full((80, 80, 3), 130, np.uint8)
    img[:, 40] = 20  # a joint: the same grey either side of it
    mask = np.zeros((80, 80), bool)
    mask[20:60, 40:70] = True
    assert not edges.supported_outline(img, mask)[26:54, 40].any()


def test_an_outline_on_the_photos_border_has_no_support_and_no_error():
    mask = np.zeros((60, 60), bool)
    mask[0:30, 0:30] = True
    flat = np.full((60, 60, 3), 128, np.uint8)
    assert not edges.supported_outline(flat, mask).any()
    assert edges.step_contrast(_two_greys()[:60, :60], mask).shape == (60, 60)


def test_a_cut_through_a_camouflaged_object_has_no_support():
    """The spec's measurement: a model mask 4 px short on a box with the floor's own texture
    has a step contrast of 0.8 (median), 3 % of it at 15 or more."""
    s = Scene(obj=BOX)
    short = cv2.erode((s.labels == OBJECT).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    sup = edges.supported_outline(floor_textured(s, 0), short)
    assert sup.sum() <= 0.05 * edges.outline(short).sum()


def test_the_true_outline_of_a_plain_object_is_supported():
    s = Scene(obj=BOX)
    obj = s.labels == OBJECT
    assert edges.supported_outline(s.image, obj).sum() >= 0.8 * edges.outline(obj).sum()


def test_the_switch(monkeypatch):
    assert edges.edge_trust_enabled()
    monkeypatch.setenv("MARBLE_EDGE_TRUST", "off")
    assert not edges.edge_trust_enabled()
```

The 0.8 in `test_the_true_outline_of_a_plain_object_is_supported` is expected, not measured (the spec measured 100 % on the stretch GrabCut moved, not the whole outline). If it fails on a correct implementation, print the fraction and which side is unsupported, and stop: do not lower it silently.

- [ ] **Step 2: Run them, see them fail**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_edges.py`
Expected: an import error, `cannot import name 'edges'`.

- [ ] **Step 3: Implement `edges.py`**

The module docstring says what a step is and why the outline's own ring is left out (a joint is a line, an object's edge is a step). The means are normalised box filters, as the spec's trace did:

```python
def step_contrast(image_bgr, mask, reach=STEP_REACH_PX):
    lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    k = (2 * reach + 1, 2 * reach + 1)
    k3 = np.ones((3, 3), np.uint8)
    inner = cv2.erode(mask.astype(np.uint8), k3).astype(np.float32)
    outer = 1.0 - cv2.dilate(mask.astype(np.uint8), k3).astype(np.float32)

    def mean(w):
        n = cv2.boxFilter(w, -1, k, normalize=False)
        return cv2.boxFilter(lab * w[..., None], -1, k, normalize=False) / np.maximum(n, 1e-6)[..., None], n

    (mi, ni), (mo, no) = mean(inner), mean(outer)
    c = np.linalg.norm(mi - mo, axis=-1)
    c[(ni < 3) | (no < 3)] = 0.0
    return c.astype(np.float32)
```

`supported_outline` is the same normalised box filter over the outline pixels: the share of `step_contrast >= STEP_CONTRAST` among outline pixels in a `(2 * SUPPORT_WINDOW_PX + 1)` square, kept where it is at least `SUPPORT_FRAC`, and only on the outline. `cv2.erode` of a mask on the photo's border: use `borderType=cv2.BORDER_CONSTANT, borderValue=0` in `outline` so the frame itself counts as outside.

- [ ] **Step 4: Run the tests, see them pass**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_edges.py`
Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add backend/app/pipeline/edges.py backend/tests/test_edges.py
git commit -m "the photo's own edge under an outline: step contrast and supported stretches"
```

---

### Task 2: The trace and the real-room measurement

Nothing changes behaviour here. It makes the refinement say what it did per object, and writes the baseline every later task is judged against.

**Files:**
- Modify: `backend/app/pipeline/objects.py` (`refine_objects`)
- Modify: `backend/app/pipeline/scan.py` (`scan_room`)
- Create: `backend/scripts/edge_acceptance.py`
- Create: `docs/acceptance-edges.md`
- Test: `backend/tests/test_objects.py`

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces:
  - `objects.refine_objects(image_bgr, labels, refiner=None, geo=None, planes=None, protect=None, trace: list[dict] | None = None) -> np.ndarray`. With a list, one dict is appended per refined region, in region order, with the keys `roi` (x0, y0, x1, y1), `label_px`, `via` (`"sam2"` / `"classic"` / `None`), `proposed_px`, `cut_px` (label pixels the accepted outline leaves out), `dropped_px`, `released_px` (0 until Task 3), `blocked_px`, `added_px`. Always `dropped_px + blocked_px == cut_px`; a region with no accepted outline has `via` None and zeros after `label_px`.
  - `scan.scan_room(image_bgr, labels, geo, focal_px, refiner=None, hints=None, trace: list[dict] | None = None) -> RoomScan`, the list handed on to `refine_objects`.
  - `scripts/edge_acceptance.py --rooms <id> [<id> ...] --out <dir> [--json <file>]`: per room a table to stdout and one image per region to `--out`; `--json` writes `{room_id: [region rows]}`.

- [ ] **Step 1: Write the failing test** in `backend/tests/test_objects.py`

```python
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
```

- [ ] **Step 2: Run it, see it fail**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_objects.py::test_the_refinement_says_what_it_did`
Expected: `TypeError: refine_objects() got an unexpected keyword argument 'trace'`.

- [ ] **Step 3: Add `trace` to `refine_objects` and `scan_room`**

In the per-region loop of `refine_objects` the counts are the ones already computed there: `cut`, the final `droppable`, `a & ~r.label`. `dropped_px` is `droppable.sum()` of the region (before `removed &= ~added`, which only resolves overlaps between regions). `scan_room` passes its `trace` through.

- [ ] **Step 4: Run the object and scan tests**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_objects.py tests/test_scan.py`
Expected: all pass, one more than before in `test_objects.py`.

- [ ] **Step 5: Write `scripts/edge_acceptance.py`**

Follow `scripts/clad_acceptance.py` for the frame (the `BACKEND` path insert, argparse, in memory, nothing written under `storage/`) and `scripts/rescan_rooms.py` for the scan (`storage.load_image("rooms", room.image)`, `_load_geometry`, `labels.get_labeler()`, `label_full` when the labeller has it, `scan.scan_room(photo, codes, geo, geo.focal_px, objects.get_refiner(f"edges-{room.id}"), hints=hints, trace=trace)`).

Per region it prints the trace's counts and two measures taken from the scan's result, so they do not depend on how the cut is implemented:

- `untiled_weight`: the sum of `1 - (sum of the floor / wall / countertop surfaces' alphas)` over the pixels within 4 px outside the region's final OBJECT pixels that are labelled FLOOR, WALL or COUNTERTOP;
- `halo`: `blocked_px + untiled_weight`.

Then the room's totals. The image per region is the photo's crop at 4x with the label's outline before refinement in green and the final OBJECT outline in red, named `<room>-<index>.png`.

- [ ] **Step 6: Take the baseline on real rooms**

No test running, the server idle. Run:

```bash
.venv/Scripts/python scripts/benchmark.py --run
.venv/Scripts/python scripts/edge_acceptance.py --rooms d26d3ac523a645e6 5b7e4710efc6424c 6f51c4ccafe0482c f5b8f0d19a02474e 385d5ceff95e4dfa --out storage/diag/edges-before --json storage/diag/edges-before.json
```

Expected for the shower of `d26d3ac523a645e6` (the region whose box covers x 100-340, y 80-230), from the spec's trace: `blocked_px` about 540, `untiled_weight` about 800. The trace rebuilt its labels from `classes.png`, so a difference of a few tens is normal; a blocked count under 200 is not, and means the script is not measuring what the trace did: stop and compare.

Keep the benchmark's report file the run names; Task 6 compares against it.

- [ ] **Step 7: Write `docs/acceptance-edges.md`**

What the script measures and why (three sentences), the command, and the baseline table: per room the totals, and the shower's row in full. One section, "Before"; Task 6 adds "After".

- [ ] **Step 8: Commit**

```bash
git add backend/app/pipeline/objects.py backend/app/pipeline/scan.py backend/scripts/edge_acceptance.py backend/tests/test_objects.py docs/acceptance-edges.md
git commit -m "the rim around objects, measured: what the refinement did per object, on real rooms"
```

---

### Task 3: A halo is taken off where the photo shows the edge

**Files:**
- Modify: `backend/app/pipeline/objects.py`
- Modify: `README.md` (the switch list, next to `MARBLE_EDGE_REFINE`)
- Test: `backend/tests/test_objects.py`

**Interfaces:**
- Consumes: `edges.supported_outline(image_bgr, mask) -> np.ndarray`, `edges.edge_trust_enabled() -> bool` (Task 1); the `trace` of Task 2.
- Produces:
  - `objects.SURFACE_LIKE = 20.0`
  - `objects._edge_released(crop: np.ndarray, label: np.ndarray, accepted: np.ndarray, blocked: np.ndarray, wide: np.ndarray, obj: np.ndarray) -> np.ndarray` - bool, a subset of `blocked`.
  - `trace[i]["released_px"]` counts what this rule dropped; those pixels are part of `dropped_px`.
  - test helpers in `tests/test_objects.py`: `reflective(s: Scene, dark: int = 60) -> np.ndarray`, `fatten(labels: np.ndarray, px: int) -> np.ndarray`.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_objects.py`

```python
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


@pytest.mark.parametrize("obj", [BOX, LEG], ids=["box", "leg"])
def test_a_mirror_like_fixture_loses_its_label_halo(obj):
    """Chrome reflects the wall, so a halo pixel always looks like some object pixel nearby and
    the depth grid has no point on a thin pipe: 37 % of a box's halo and 43 % of a leg's stayed.
    The photo's own edge under the proposed outline is the proof."""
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
        assert trace[0]["released_px"] > 0


def test_the_switch_restores_the_halo(monkeypatch):
    monkeypatch.setenv("MARBLE_EDGE_TRUST", "off")
    s = Scene(obj=BOX)
    labels = fatten(s.labels, 3)
    halo = (labels == OBJECT) & (s.labels != OBJECT)
    trace = []
    out = refine_traced(s, labels, _FakeSam(_truth_crop(s)), reflective(s), trace)
    assert (halo & (out == OBJECT)).sum() > 0.3 * halo.sum()  # 830 of 2250 before this rule
    assert trace[0]["released_px"] == 0


def test_a_line_near_the_edge_of_a_camouflaged_box_is_not_an_edge():
    """A moulding 4 px inside a box the colour of the floor, and a model mask that stops on it:
    a line is not a step, the box keeps its pixels."""
    s = Scene(obj=BOX)
    truth = s.labels == OBJECT
    image = floor_textured(s, 0)
    short = _short(truth, 4)
    image[edges.outline(short)] = 20
    depth = cv2.distanceTransform(truth.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    sam = _FakeSam(lambda r: short[r.roi[1]:r.roi[3], r.roi[0]:r.roi[2]])
    lost = truth & (refine(s, s.labels, sam, image) != OBJECT)
    assert (lost & (depth > objects.FREE_REMOVE_PX)).sum() <= 10, int(lost.sum())


def test_a_dim_photo_is_refined_as_before(monkeypatch):
    """Nothing reaches the step threshold in a photo at a fifth of its contrast: the rule adds nothing."""
    s = Scene(obj=BOX)
    dim = (reflective(s).astype(np.float32) * 0.2 + 100).astype(np.uint8)
    labels = fatten(s.labels, 3)
    on = refine_traced(s, labels, _FakeSam(_truth_crop(s)), dim, [])
    monkeypatch.setenv("MARBLE_EDGE_TRUST", "off")
    assert np.array_equal(on, refine_traced(s, labels, _FakeSam(_truth_crop(s)), dim, []))
```

with the helper beside `refine`:

```python
def refine_traced(s: Scene, labels: np.ndarray, refiner, image, trace: list) -> np.ndarray:
    geo = s.geometry(stride=4)
    return objects.refine_objects(image, labels, refiner, geo, layout.fit_room_planes(labels, geo), trace=trace)
```

and `from app.pipeline import edges` added to the file's imports.

- [ ] **Step 2: Run them, see the right ones fail**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_objects.py -k "mirror_like or switch_restores or line_near or dim_photo"`
Expected: `test_a_mirror_like_fixture_loses_its_label_halo[box]` fails with `('sam2', 830, 2250)`, `[leg]` with about `('sam2', 405, 952)` (the spec's numbers). The other three pass already: they pin what must not change.

- [ ] **Step 3: Implement `_edge_released` and call it**

`_edge_released` returns the `blocked` pixels, on `wide` parts only, that meet both:

1. **the proposed outline behind them is on a step**: the nearest pixel of `edges.outline(accepted)` is in `edges.supported_outline(crop, accepted)`;
2. **they look like the surface just outside the label**: the 8-bit Lab distance between the pixel (3 x 3 mean) and the nearest pixel that is not `obj` (3 x 3 mean) is at most `SURFACE_LIKE`.

Nearest pixels come from `cv2.distanceTransformWithLabels(..., labelType=cv2.DIST_LABEL_PIXEL)` and a lookup by label, as `coverage` does for the nearest surface; no Python loop over pixels.

In `refine_objects`, after `droppable |= _edge_steps(...)`:

```python
            released = np.zeros_like(cut)
            if edges.edge_trust_enabled():
                released = _edge_released(image_bgr[y0:y1, x0:x1], r.label, a, cut & ~droppable, wide,
                                          obj[y0:y1, x0:x1])
                droppable |= released
```

and `released_px` in the trace. The module docstring's paragraph on asymmetric shrinking gains the third proof, with the spec's two numbers (544 blocked on a real pipe; a camouflaged box's proposal has a step contrast of 4). `SURFACE_LIKE`'s comment names its source: of 544 blocked pixels 320 are within 16 and 445 within 24.

- [ ] **Step 4: Run the whole object, coverage and scan tests**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_objects.py tests/test_coverage.py tests/test_scan.py tests/test_edges.py`
Expected: all pass, the three camouflage tests among them, unedited.

If a camouflage test fails: do not change it and do not raise a tolerance. Print, for the failing scene, the lost pixels' `step_contrast` and their distance to the surface outside, add them to the report, and stop.

- [ ] **Step 5: Name the switch in `README.md`**

One line under `MARBLE_EDGE_REFINE` in the switch list: `MARBLE_EDGE_TRUST=off` - an object's outline is not moved onto the photo's edge without depth proof, and keeps its safety ring everywhere (the behaviour before 2026-11-29).

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_readme.py`
Expected: pass.

- [ ] **Step 6: Commit**

```bash
git add backend/app/pipeline/objects.py backend/tests/test_objects.py README.md
git commit -m "a labelled halo goes where the photo shows the object's edge: chrome kept 40 % of it"
```

---

### Task 4: A thin object's outline is not rejected for being thin

**Files:**
- Modify: `backend/app/pipeline/objects.py`
- Test: `backend/tests/test_objects.py`

**Interfaces:**
- Consumes: `reflective`, `fatten`, `refine_traced` (Task 3).
- Produces:
  - `objects.MIN_INSIDE = 0.9`, `objects.MIN_KEPT = 0.3`
  - `objects._agrees(refined: np.ndarray | None, label: np.ndarray) -> bool` - True when `_iou(refined, label) >= MIN_IOU`, or when at least `MIN_INSIDE` of `refined` lies in `label` and `refined` keeps at least `MIN_KEPT` of the label's pixels. False for None or an empty mask.
  - `_accept` and the two `_iou(...) >= MIN_IOU` / `< MIN_IOU` tests in `refine_objects` (the tiled retry, the snap) use `_agrees`. `SamRefiner` keeps choosing its candidate by IoU.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run them, see them fail**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_objects.py -k "very_fat_label or kept_a_corner"`
Expected: the first fails on `trace[0]["via"] == "sam2"` (it is None today: 1960 of 1960 px stay); the second with `AttributeError: ... has no attribute '_agrees'`.

- [ ] **Step 3: Implement `_agrees` and use it in the three places**

`MIN_KEPT`'s comment: a third of the label is a thin object under a label three times its width; a corner of it is some other thing.

- [ ] **Step 4: Run the object tests**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_objects.py`
Expected: all pass, `test_disagreeing_or_failing_sam_falls_back_to_classic` (all three cases) and `test_sam_outline_is_snapped_to_the_photo` among them.

- [ ] **Step 5: Commit**

```bash
git add backend/app/pipeline/objects.py backend/tests/test_objects.py
git commit -m "a thin object's true outline is not rejected for overlapping its fat label too little"
```

---

### Task 5: A trusted outline has no safety ring, for scanned and hand-made surfaces alike

**Files:**
- Modify: `backend/app/pipeline/coverage.py` (`refined_object_alpha`, `surface_alphas`; new `object_cut`)
- Modify: `backend/app/main.py` (`add_scan_surface`: the one `coverage.object_alpha(img, room_scan.labels, codes)` there)
- Test: `backend/tests/test_coverage.py`, `backend/tests/test_api.py`

**Interfaces:**
- Consumes: `edges.supported_outline`, `edges.edge_trust_enabled` (Task 1).
- Produces:
  - `coverage.TRUSTED_RING_COVER = 0.5`
  - `coverage.refined_object_alpha(image_bgr, labels) -> np.ndarray`, as before, but next to a supported stretch of the OBJECT outline the cut is the guided value of the first ring capped at `TRUSTED_RING_COVER`, and 0 from the second ring on. "Next to": within 2 px (a 5 x 5 dilation) of a pixel of `edges.supported_outline(image_bgr, labels == OBJECT)`. On OBJECT pixels it stays exactly 1. With `MARBLE_EDGE_TRUST=off` it is byte for byte what it was.
  - `coverage.object_cut(image_bgr: np.ndarray, labels: np.ndarray, codes: set[int]) -> np.ndarray` - float32 0..1: for OBJECT in `codes`, `refined_object_alpha` when `edge_refine_enabled()` else `object_alpha(..., {OBJECT})`; maximum with `object_alpha` of the other codes. `surface_alphas`' shell branch calls it in place of its own `if refine: ... else: ...`.
  - `main.add_scan_surface` cuts with `coverage.object_cut`. The other two callers of `object_alpha` (`main.compose`'s `blocked`, `countertop.py`) stay as they are.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_coverage.py`

```python
def test_a_trusted_outline_has_no_safety_ring(monkeypatch):
    """A plain object, labelled exactly, its edge clear in the photo: the tile runs up to it.
    The ring was 94 % untiled on a real fixture (708 of 754 px) plus a soft edge beyond it."""
    s = Scene(obj=EDGE_OBJ)
    obj = s.labels == OBJECT
    cut = coverage.refined_object_alpha(s.image, s.labels)
    assert (cut[obj] == 1).all()
    trusted = cv2.dilate(edges.supported_outline(s.image, obj).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    ring1 = _ring(obj, 1) & trusted
    beyond = trusted & ~obj & ~_ring(obj, 1)
    assert ring1.sum() > 100 and beyond.sum() > 100
    assert (cut[ring1] <= coverage.TRUSTED_RING_COVER + 1e-6).all()
    assert cut[beyond].max() == 0
    # and in the surfaces themselves: no tile on the object, less than half the old loss around it
    planes = _truth_planes(s)
    new = _shell_total(coverage.surface_alphas(s.image, s.labels, planes, s.f))
    assert new[obj].max() == 0
    monkeypatch.setenv("MARBLE_EDGE_TRUST", "off")
    old = _shell_total(coverage.surface_alphas(s.image, s.labels, planes, s.f))
    ring = _ring(obj, 2) & trusted
    assert float((1 - new[ring]).sum()) < 0.5 * float((1 - old[ring]).sum())


def test_an_untrusted_outline_keeps_its_ring():
    """Where the photo shows no step under the outline (an object with the floor's texture, cut
    4 px short), the pixel next to it stays the object's."""
    s = Scene(obj=EDGE_OBJ)
    short = cv2.erode((s.labels == OBJECT).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    labels = s.labels.copy()
    labels[(s.labels == OBJECT) & ~short] = FLOOR
    image = floor_textured(s, 0)
    cut = coverage.refined_object_alpha(image, labels)
    plain = coverage.object_alpha(image, labels, {OBJECT})
    untrusted = _ring(short, 1) & ~cv2.dilate(edges.supported_outline(image, short).astype(np.uint8),
                                               np.ones((5, 5), np.uint8)).astype(bool)
    assert untrusted.sum() > 100
    assert (cut[untrusted] >= 0.5).all() and (cut <= plain + 1e-6).all()


def test_the_switch_restores_the_ring(monkeypatch):
    s = Scene(obj=EDGE_OBJ)
    on = coverage.refined_object_alpha(s.image, s.labels)
    monkeypatch.setenv("MARBLE_EDGE_TRUST", "off")
    off = coverage.refined_object_alpha(s.image, s.labels)
    assert (on <= off + 1e-6).all() and (on < off - 0.3).sum() > 100
    ring1 = _ring(s.labels == OBJECT, 1)
    assert (off[ring1] >= coverage.EDGE_MIN_COVER).all()


def test_object_cut_is_what_the_scan_cuts_with(monkeypatch):
    s = Scene(obj=EDGE_OBJ)
    assert np.array_equal(coverage.object_cut(s.image, s.labels, {OBJECT}),
                          coverage.refined_object_alpha(s.image, s.labels))
    monkeypatch.setenv("MARBLE_EDGE_REFINE", "off")
    assert np.array_equal(coverage.object_cut(s.image, s.labels, {OBJECT, COUNTERTOP}),
                          coverage.object_alpha(s.image, s.labels, {OBJECT, COUNTERTOP}))
```

`floor_textured` is imported from `tests/test_objects.py`, `edges` and `FLOOR` / `COUNTERTOP` from the app; `EDGE_OBJ`, `_truth_planes`, `_shell_total`, `_ring` are already in `test_coverage.py`.

And in `backend/tests/test_api.py`, next to the other `add_scan_surface` tests. `_scene_room(client, monkeypatch)` is that file's room; `_fix(client, rid, sid, kind)` is `tests/test_room_scale.py`'s "fix a surface as the editor does" (a selection, then `POST /scan/surfaces`):

```python
def test_a_hand_made_surface_is_cut_like_a_scanned_one(client, monkeypatch):
    """A wall fixed by hand got the plain margin round every object, whatever the photo showed."""
    from app import main
    from app.pipeline.labels import COUNTERTOP, OBJECT

    from .test_room_scale import _fix

    _, room = _scene_room(client, monkeypatch)
    seen = []
    real = main.coverage.object_cut
    monkeypatch.setattr(main.coverage, "object_cut",
                        lambda img, lab, codes: seen.append(set(codes)) or real(img, lab, codes))
    saved, _ = _fix(client, room["id"], "wall-1", "wall")
    assert saved.status_code == 200, saved.text
    assert {OBJECT, COUNTERTOP} in seen
```

- [ ] **Step 2: Run them, see them fail**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_coverage.py -k "trusted or untrusted or restores_the_ring or object_cut" tests/test_api.py -k hand_made_surface_is_cut`
Expected: `AttributeError` on `TRUSTED_RING_COVER` / `object_cut`; `test_an_untrusted_outline_keeps_its_ring` passes already (it pins what must not change).

- [ ] **Step 3: Implement**

In `refined_object_alpha`, after the existing `out` is complete and before `out[mask] = 1.0`:

```python
    if edges.edge_trust_enabled():
        k5 = np.ones((5, 5), np.uint8)
        trusted = cv2.dilate(edges.supported_outline(image_bgr, mask).astype(np.uint8), k5).astype(bool) & ~mask
        guided = np.clip(soft / EDGE_FULL, 0.0, 1.0)
        out[trusted & ring1] = np.minimum(guided[trusted & ring1], TRUSTED_RING_COVER)
        out[trusted & ~ring1] = 0.0
```

The docstring's sentence "The first ring stays 1 ... unless" gains the trusted case and the spec's number (the ring was 94 % untiled on a real fixture). `remove_slivers` is untouched.

- [ ] **Step 4: Run the coverage, object, scan and API tests**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_coverage.py tests/test_objects.py tests/test_scan.py tests/test_api.py tests/test_room_scale.py`
Expected: all pass. `test_coarse_object_labels_are_refined` (`_check_edges`: alpha at least 0.5 from 1.5 px, full from 2.5 px) is a looser bound than the new one and passes.

- [ ] **Step 5: Commit**

```bash
git add backend/app/pipeline/coverage.py backend/app/main.py backend/tests/test_coverage.py backend/tests/test_api.py
git commit -m "no safety ring where the photo shows the object's edge; hand-made surfaces cut the same way"
```

---

### Task 6: The acceptance on real rooms, the scan's version, the reference images, the docs

**Files:**
- Modify: `backend/app/pipeline/scan.py` (`SCAN_VERSION = 4`)
- Modify: `backend/tests/reference/` (only what `--check` shows moved)
- Modify: `docs/acceptance-edges.md`, `CLAUDE.md`, `README.md`
- Test: `backend/tests/test_reference.py`, the whole suite

**Interfaces:**
- Consumes: everything above; the benchmark report and `storage/diag/edges-before.json` of Task 2.
- Produces: `scan.SCAN_VERSION == 4` (so `rescan_rooms.py` lists the stored rooms as made by an older scan); the "After" section of `docs/acceptance-edges.md`.

- [ ] **Step 1: The reference images**

Run: `.venv/Scripts/python scripts/freeze_reference.py --check`
Expected: the scenes with an object next to a surface differ, the others do not. Open each differing pair: the only change may be tile reaching closer to an object. A change anywhere else is a bug: stop.

Then: `.venv/Scripts/python scripts/freeze_reference.py --update`

- [ ] **Step 2: Bump the scan's version**

`SCAN_VERSION = 4` in `scan.py`, its comment saying what 4 is (outlines on the photo's edge, no ring where it is trusted). Any test that pins 3 for a *new* scan is updated to 4; a test that pins an *old* scan's version is not.

- [ ] **Step 3: The whole suite**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings`
Expected: all pass (481 passed, 8 skipped before this plan, plus its new tests). Then `cd ../frontend && npm run test && npm run build`: unchanged, 99 passed and a clean build.

- [ ] **Step 4: The real rooms, after**

No test running, the server idle:

```bash
.venv/Scripts/python scripts/benchmark.py --run
.venv/Scripts/python scripts/benchmark.py --compare <the report of Task 2> <this report>
.venv/Scripts/python scripts/edge_acceptance.py --rooms d26d3ac523a645e6 5b7e4710efc6424c 6f51c4ccafe0482c f5b8f0d19a02474e 385d5ceff95e4dfa --out storage/diag/edges-after --json storage/diag/edges-after.json
```

Pass, all four:

1. the shower of `d26d3ac523a645e6`: `blocked_px` at most half its baseline, `untiled_weight` at most half its baseline;
2. no room's total `halo` is higher than its baseline;
3. `--compare`: no room and no kind worse;
4. in every `edges-after/*.png`, looked at one by one: the red outline is on or outside the object's visible edge, never inside it.

If any fails: write the numbers into `docs/acceptance-edges.md` under "After (failed)", do not change a constant to make it pass, and stop with the report. The constants came from one fixture; a failure here is information about them, and what to do with it is the owner's decision.

- [ ] **Step 5: The customer's own picture**

Start a server on a spare port against a **copy** of the storage (`MARBLE_STORAGE=<copy>`, port 8010; never the live one), scan room `d26d3ac523a645e6` again in the copy (`scripts/rescan_rooms.py --run` with `MARBLE_STORAGE` pointing at the copy), compose it with the same tile as render `fabbbbdc2ec54707.jpg`, and crop 320 x 200 at (60, 60) from both renders at 4x. Put the two crops side by side in `docs/acceptance-edges.md`. This is the picture the work was asked for; the numbers do not replace looking at it.

- [ ] **Step 6: The docs**

- `docs/acceptance-edges.md`: the "After" table beside "Before", the two crops, and one paragraph on what is still there (chrome reflects the old wall; the one mixed pixel on the outline).
- `CLAUDE.md`: an `edges.py` bullet in the room-scan list; in the `objects.py` bullet the third proof and `_agrees`; in the `coverage.py` bullet the trusted ring and `object_cut`; `SCAN_VERSION` 4 where 3 is named; `edge_acceptance.py` among the commands; `MARBLE_EDGE_TRUST` in the switch list and under "read per call"; `test_edges.py` in the testing list.
- `README.md`: the command, if the README lists the acceptance scripts.

- [ ] **Step 7: Commit**

```bash
git add backend/app/pipeline/scan.py backend/tests/reference docs/acceptance-edges.md CLAUDE.md README.md
git commit -m "scan version 4: tile up to the photo's edge of an object; reference images re-frozen (tile reaches closer to objects), the acceptance on real rooms"
```

Add to that commit any test file Step 2 changed, by path.

---

## After this plan

- The stored rooms keep their old scans until `scripts/rescan_rooms.py --run` is run on the live storage. That is the owner's call; rooms a customer worked on are left alone by the script.
- Two things the spec sets aside, each its own plan if the "After" picture still asks for it: the old wall's colour in the one mixed pixel on the outline (the render path), and a larger working copy of the upload.
