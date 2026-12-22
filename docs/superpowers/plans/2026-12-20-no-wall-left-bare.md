# No Wall Left Bare Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A wall the label model found is tiled, or the scan says by name why it is not, and the benchmark counts what is left bare.

**Architecture:** Three parts, each behind its own switch. (1) A wall's "on the plane" tolerance gets a floor in millimetres, set once where the wall is fitted. (2) After the surfaces are made, every solid bare piece of wall-labelled photo is judged; a piece with planar faces becomes a clad group through the box splitter the editor already uses, the rest keep a named reason. (3) The benchmark and a census script report the bare share and the reasons, and a gate on the tuning rooms decides the defaults.

**Tech Stack:** Python 3.12, NumPy, OpenCV, pytest. No new dependency. No table changes, no route changes, no frontend changes.

**Spec:** the "Findings" section below (there is no separate spec; the measurements were made read-only on 2026-12-20).

## Findings (what was measured, room `f60834ae8c494696`, 1600 x 1200, 103 deg wide)

The label model was right: the pillar and the right wall are class "wall", and the scan's final labels keep them WALL. Both were lost after it.

| | Right wall | Pillar |
|---|---|---|
| What the scan had | `wall-3`: plane 181 mm from the camera (the photographer stood beside it) | no plane: 4.2 % of the wall points, under `MIN_WALL_FRACTION` (5 %) |
| Why it was dropped | support and depth-gate tolerance are a share of the plane's distance: 3.75 % x 181 mm = **7 mm**. The bare strip's points are a median 14 mm behind the plane (p10 24 mm) | front face 392 mm proud of `wall-1`: over `PILASTER_REACH_MM` (300), and two faces, so not "flat" |
| Read-only experiment | band never under 40 mm: the wall's tiled share (x >= 1400) goes 0.787 -> 0.965, clean edge | `faces.split_faces` on the piece: 2 faces, "front" 3.5 deg from `wall-1`, "side" 2.1 deg from `wall-2` |

`coverage.py` states the assumption: "a point's residual / distance is its relative depth error along the ray". That holds for error along the ray only. The depth model also bends surfaces, and that error does not shrink with the plane's distance. `faces.band_mm` and `PILASTER_FLAT_MM` already carry a millimetre floor for the same reason; the wall fit does not.

A rough count over the 116 stored first scans (`storage/training/*/auto`): 87 leave a solid bare piece of wall-labelled photo (>= 0.2 % of the photo after a 7 px erosion). Some are right (a room beyond a doorway). Nothing in the scan says which.

## Global Constraints

- No `git commit`, no branch: the owner commits. Skip every commit step.
- Every new rule is behind a `MARBLE_*` switch read per call in `pipeline/config.py` (`flag(name, default)`), **off by default until Task 8's gate**.
- With both switches off, no pixel of any scan or render moves: `scripts/freeze_reference.py --check` and `tests/test_compose_reference.py` pass unchanged.
- The pipeline never imports `fastapi` or `app.services` (`tests/test_layers.py`). No unused import in `app/services` (`tests/test_names.py`).
- Fits are made on the model's millimetres, unscaled (`Room.scale` enters only at compose).
- The scan errs towards objects: nothing here may tile an OBJECT-labelled pixel.
- Never tune on the 12 holdout rooms (`scripts/benchmark_holdout.json`); run them once, at the gate.
- Run tests from `backend`: `.venv/Scripts/python -m pytest -q -p no:warnings <file>`; no tests while a benchmark is timing (one 6 GB GPU).
- A worker (`app/worker.py`) reads the switches from its own environment: set them there too.

## Review Focus

1. **A tall cupboard or door the label model calls wall** (flat, upright, over 1 m, in the room) is geometrically a pillar and will be clad. Expected: the gate's "wall extra" and "tile on object" do not get worse on any tuning room; the seller removes a wrong box with its chip's cross. Test: Task 6 (the cross removes every face of a scan-made box).
2. **A wall whose plane passes within 40 mm of the camera**: the floor would exceed the whole distance and let every point through. Expected: the band is capped. Test: Task 1.
3. **A photo with no floor** (a close-up of a wall): heights cannot be told. Expected: nothing is clad, no error, reason `no_floor`. Test: Task 4.
4. **A bare piece behind a wall's plane** (the room beyond a doorway, a recess). Expected: left bare, reason `beyond`. Test: Task 4.
5. **A cluttered room with many leftover pieces**. Expected: at most `MAX_BOXES` (3) are clad, largest first, the rest `too_many`; the upload is no more than 0.5 s slower at the median. Test: Task 5 (the cap), Task 8 (`--timing`).

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/app/pipeline/config.py` (modify) | two switches: `wall_min_band_enabled`, `wall_leftovers_enabled` |
| `backend/app/pipeline/layout.py` (modify) | the millimetre floor on a wall's band, in `_fit_walls` |
| `backend/app/pipeline/clad.py` (create) | the pure core of cladding, moved down from the service: faces -> quads and grid origins -> surfaces of one group |
| `backend/app/services/cladding.py` (modify) | keeps `group_light`, and thin `clad_faces` / `save_clad` that load the room's files and answer HTTP |
| `backend/app/pipeline/leftover.py` (create) | the bare wall: measure it, judge each piece, clad what has faces |
| `backend/app/pipeline/scan.py` (modify) | `scan_room` calls the leftover step; `RoomScan.leftovers`; saved and loaded |
| `backend/scripts/benchmark.py` (modify) | `wall bare` and the reasons per room; in `--compare` |
| `backend/scripts/bare_walls.py` (create) | the census over stored scans; one room scanned fresh in memory |
| `backend/tests/test_layout.py`, `test_leftover.py` (create), `test_api.py`, `test_benchmark.py` (modify) | the tests below |
| `docs/acceptance-bare-walls.md` (create, Task 8) | the gate's numbers and the decision |

---

## Part 1: the tolerance

### Task 1: A wall's band is never under 40 mm

**Files:**
- Modify: `backend/app/pipeline/config.py` (after `pilasters_enabled`)
- Modify: `backend/app/pipeline/layout.py` (`_fit_walls`, and two constants beside `MAX_WALLS`)
- Test: `backend/tests/test_layout.py` (new section at the end)

**Interfaces:**
- Produces: `config.wall_min_band_enabled() -> bool` (`MARBLE_WALL_MIN_BAND`, default off); `layout.WALL_MIN_BAND_MM = 40.0`; `layout.WALL_MIN_BAND_CAP = 0.5`. Every wall `_Fit` that `_fit_walls` returns has `band >= min(WALL_MIN_BAND_MM / distance, WALL_MIN_BAND_CAP)` when the switch is on. Nothing downstream changes: `assign`, `_whole_walls`, `drop_furniture_walls`, `_proud_wall_pieces` and `coverage._gate_tol` already read `max(frac, plane.band) * distance`.

- [ ] **Step 1: Write the failing tests**

```python
# ---------------------------------------------------------------- a wall's band has a floor in mm
# (MARBLE_WALL_MIN_BAND: a share of the plane's distance is nothing for a wall the camera stands beside)


def _near_wall_room(behind_mm=15.0):
    """A side wall 180 mm from the camera whose far half lies `behind_mm` behind its plane (the depth
    model's bend): the scene, the geometry, the side wall's pixels."""
    s = syn.Scene(yaw_deg=0, pitch_deg=10, side_wall_x=-180.0, ceiling_y=-1200.0)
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
```

(`syn`, `RoomGeometry`, `coverage`, `pytest` are already imported in `test_layout.py`; add what is missing.)

- [ ] **Step 2: Run them, see them fail**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_layout.py -k "beside_the_camera or floor_off or capped"`
Expected: the first fails on `0.49 > 0.95`, the third on `AttributeError: _with_min_band`; the `off` cases pass.

- [ ] **Step 3: Implement**

`config.wall_min_band_enabled()` with a docstring in the file's style (what it does, the room it was seen on, default). In `layout.py`: `_with_min_band(fits: list[_Fit]) -> list[_Fit]` returns each fit with `band = max(band, min(WALL_MIN_BAND_MM / distance, WALL_MIN_BAND_CAP))` when the switch is on, the list itself when off; `_fit_walls` passes both of its return values through it. The planes are not refitted (the experiment did not, and a refit would move every wall).

- [ ] **Step 4: Run the file and the pixel nets**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_layout.py tests/test_coverage.py tests/test_reference.py tests/test_compose_reference.py`
Expected: all pass (the switch is off by default, so the reference images do not move).

---

## Part 2: no wall pixel is dropped without a reason

### Task 2: Move the pure core of cladding into the pipeline

A refactor with no behaviour change: the scan (pipeline) must be able to clad, and today the code sits in a service that needs a `Room`.

**Files:**
- Create: `backend/app/pipeline/clad.py`
- Modify: `backend/app/services/cladding.py`
- Test: none new. The nets are `tests/test_api.py -k clad or box`, `tests/test_compose_reference.py`, `tests/test_layers.py`, `tests/test_names.py`, `tests/test_script_imports.py`.

**Interfaces:**
- Produces, in `pipeline/clad.py` (moved verbatim unless noted):
  - `@dataclass Clad` (`sel`, `faces`), `face_plane(...)`, `plane_point(...)`, `close_gaps(surfaces, sel)`, `GAP_FRAC`, `MIN_GAP_PX`.
  - `lay_faces(img, sel, found: list[faces.Face], focal_px: float, down, floor: layout.ScanPlane | None) -> Clad | None`: the body of today's `clad_faces` from `sp = [...]` to the end (quads, grid origins). Works for one face too.
  - `clad_faces(img, mask, geo, down, floor, lines) -> Clad | None`: straighten `mask`, `faces.split_faces(...)`, then `lay_faces`; `None` when the split finds no faces.
  - `next_group(surfaces) -> str`: the first free `box-N`.
  - `add_clad(surfaces: list, clad: Clad, group: str, source: str) -> None`: today's `save_clad` from `box_label = ...` to the last `surfaces.append(...)`, with `source=source` on each `ScanSurface`. It does not sort.
- `services/cladding.py` keeps the same three public names with the same signatures: `group_light` (untouched); `clad_faces(room, img, mask, geo)` = `geometry_cache.room_down` + `drawing.photo_lines(room.image)` + `clad.clad_faces`; `save_clad(room_scan, body, c)` = the `replaces` handling and its HTTP 400, `clad.next_group`, `clad.add_clad(..., source="hand")`, the final sort by `drawing.render_key`. `cladding.GROUP_GAIN` stays (a test reads it).
- `clad.py` imports `scan` (for `ScanSurface`, `_mask_coords`, `_plane_coords`, `_meet`); `scan.py` must not import `clad` at module level (Task 5 imports inside the function).

- [ ] **Step 1: Run the nets before touching anything, keep the output**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_api.py -k "clad or box" tests/test_compose_reference.py tests/test_layers.py tests/test_names.py tests/test_script_imports.py`
Expected: all pass. Note the count.

- [ ] **Step 2: Move the code as the Interfaces block says**

- [ ] **Step 3: Run the same command**

Expected: the same count passes. `tests/test_compose_reference.py` compares pixel by pixel: a clad box that moved a pixel means the move changed behaviour.

### Task 3: Measure the bare wall

**Files:**
- Create: `backend/app/pipeline/leftover.py`
- Test: `backend/tests/test_leftover.py`

**Interfaces:**
- Produces:
  - `OPEN_PX = 7`, `MIN_PIECE_FRAC = 0.002`.
  - `bare_wall(labels: np.ndarray, surfaces: list) -> np.ndarray` (bool, photo size): WALL-labelled pixels under no surface's alpha >= 0.5 (any kind), opened with a disk of radius `OPEN_PX` (the safety margin beside an object is not a piece), keeping the connected pieces of at least `MIN_PIECE_FRAC` of the photo.
  - `bare_wall_share(labels, surfaces) -> float`: those pixels over the WALL-labelled pixels; `0.0` when there are none.

- [ ] **Step 1: Write the failing tests**

```python
import numpy as np

from app.pipeline import leftover
from app.pipeline.labels import FLOOR, OBJECT, WALL
from app.pipeline.scan import ScanSurface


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
```

- [ ] **Step 2: Run, see `ModuleNotFoundError: app.pipeline.leftover`**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_leftover.py`

- [ ] **Step 3: Implement the two functions**

- [ ] **Step 4: Run again: 3 passed**

### Task 4: Judge each bare piece

**Files:**
- Modify: `backend/app/pipeline/leftover.py`
- Test: `backend/tests/test_leftover.py`

**Interfaces:**
- Consumes: `bare_wall` (Task 3); `faces.split_faces`, `faces.band_mm`; `layout._PixelPoints`, `layout._ransac`, `layout._vertical`, `layout.PILASTER_MIN_POINTS` (60), `layout.PILASTER_MIN_HEIGHT_MM` (1000), `layout.SUPPORT_TOL_FRAC`.
- Produces:
  - `FLAT = 0.8`.
  - `@dataclass Piece`: `mask: np.ndarray`, `reason: str`, `faces: list` (default empty), `group: str | None = None`.
  - `judge(image_bgr, labels, planes: list[ScanPlane], surfaces: list, geo) -> list[Piece]`, largest piece first. One reason per piece, the first that holds:

| Order | Reason | When |
|---|---|---|
| 1 | `no_floor` | `planes` has no floor (every piece) |
| 2 | `no_depth` | fewer than 60 valid points under the piece, or under half of the piece's grid cells have a valid point (a rim of good points around a hole in the depth is not the piece's depth) |
| 3 | `low` | the 2nd to 98th percentile of its points' heights above the floor's plane spans under 1000 mm |
| 4 | `beyond` | its points' median lies behind any wall's plane by more than that wall's band (`max(SUPPORT_TOL_FRAC, band) * distance`) |
| 5 | `clad` | `faces.split_faces(mask, geo, floor.normal, image_bgr=image_bgr)` gives two or more faces: `faces` holds them |
| 6 | `on_wall` | one upright plane (`_ransac` with `_vertical(floor.normal)`) holds `FLAT` of its points within `faces.band_mm`, and that plane's points are within a wall's band of that wall: the depth check cut it, and its judgement stands |
| 7 | `clad` | the same one plane, proud of every wall: `faces` holds one `faces.Face` with role `"front"` |
| 8 | `not_flat` | none of the above (a round column, clutter) |

- [ ] **Step 1: Write the failing tests**

The pillar room (checked on 2026-12-20: today 11 % of the pillar is tiled, and the splitter finds a front of about 22 200 px and a side of about 21 700 px):

```python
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
    return leftover.judge(s.image, labels, planes, surfaces, geo), planes, surfaces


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
```

- [ ] **Step 2: Run, see `AttributeError: judge`**

- [ ] **Step 3: Implement `Piece` and `judge` by the table**

Read `faces.Face`'s fields before building the one-face case by hand; its `alpha` is the piece's own mask as float32.

- [ ] **Step 4: Run the file: all pass**

### Task 5: Clad the pieces that have faces, in the scan

**Files:**
- Modify: `backend/app/pipeline/config.py`, `backend/app/pipeline/leftover.py`, `backend/app/pipeline/scan.py`
- Test: `backend/tests/test_leftover.py`

**Interfaces:**
- Consumes: `clad.lay_faces`, `clad.next_group`, `clad.add_clad` (Task 2); `judge` (Task 4); `straighten.photo_lines`, `straighten.straighten_alpha`.
- Produces:
  - `config.wall_leftovers_enabled() -> bool` (`MARBLE_WALL_LEFTOVERS`, default off).
  - `leftover.MAX_BOXES = 3`.
  - `leftover.tile_leftovers(image_bgr, labels, planes, surfaces, geo) -> list[Piece]`: judges; for each `clad` piece, largest first, up to `MAX_BOXES` (the rest become `too_many`): `clad.lay_faces(...)` with the piece's mask straightened as `clad.clad_faces` does, `down` and `floor` from the scan's own floor plane; `None` from it makes the piece `no_quad`; else `clad.add_clad(surfaces, c, group, source="scan")` and `piece.group = group`. `surfaces` is changed in place and stays in the order `_surfaces` made, with each group's faces placed after the last plain wall and before the countertops (a stable sort; `drawing.render_key` is in the services and cannot be imported here: `(rank of the kind in the list as `_surfaces` left it, 1 if the surface has a group else 0)` gives the same order).
  - `RoomScan.leftovers: list[dict]` (default empty), one per piece: `{"reason": str, "px": int, "box": [x, y, w, h], "group": str | None}`. `save_scan` writes it as `"leftovers"` in `scan.json`; `load_scan` reads it (absent: empty). If `services/gpu._checked` rebuilds `scan.json` from known keys, let this one through.
  - `scan.scan_room`: after `_surfaces(...)`, always `leftovers = [...]` from `leftover.judge` when the switch is off (reasons only, `clad` pieces reported as `"untiled"`), from `leftover.tile_leftovers` when on. `from . import leftover` goes inside the function (`clad` imports `scan`). The log line gains `bare wall %.1f%% (%s)` with the reasons' counts. **The step never fails a scan**: `services.scanning.scan_room` answers "unavailable" on any exception, so an exception inside the leftover step is logged (`log.exception`) and the scan goes on with the surfaces `_surfaces` made and `leftovers` empty.

- [ ] **Step 1: Write the failing tests**

```python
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
    front = next(x for x in box if x.label.endswith("front"))
    assert ((front.alpha >= 0.5) & (s.obj_axis == 2)).sum() > 0.95 * ((s.obj_axis == 2) & pillar).sum()
    assert [d for d in out.leftovers if d["group"] == "box-1"][0]["reason"] == "clad"
    assert leftover.bare_wall_share(out.labels, out.surfaces) < 0.01
    assert _tiled(out, s.part == s.BACK) > 0.99 and _tiled(out, s.part == s.FLOOR_, "floor") > 0.99  # the room around it is as it was


@pytest.mark.parametrize("value", ["off", "0", "false", "no"])
def test_with_the_switch_off_the_pillar_is_bare_and_reported(monkeypatch, value):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", value)
    s, labels, geo = _room(PILLAR)
    out = _scan(s, labels, geo)
    assert not [x for x in out.surfaces if x.group]
    assert _tiled(out, s.part == s.OBJ) < 0.2
    assert "untiled" in {d["reason"] for d in out.leftovers}


def test_a_low_box_is_never_clad(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(LOW_BOX)
    out = _scan(s, labels, geo)
    assert not [x for x in out.surfaces if x.group] and "low" in {d["reason"] for d in out.leftovers}


def test_no_more_than_three_boxes(monkeypatch):
    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on")
    s, labels, geo = _room(PILLAR)
    real = leftover.judge
    monkeypatch.setattr(leftover, "judge", lambda *a, **k: [p for p in real(*a, **k) if p.reason == "clad"] * 5)
    out = _scan(s, labels, geo)
    assert len({x.group for x in out.surfaces if x.group}) <= leftover.MAX_BOXES
    assert "too_many" in {d["reason"] for d in out.leftovers}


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
```

- [ ] **Step 2: Run, see the first fail on no `box-1`, the save test on `leftovers`**

- [ ] **Step 3: Implement as the Interfaces block says**

- [ ] **Step 4: Run the new file and the nets**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_leftover.py tests/test_layers.py tests/test_names.py tests/test_reference.py tests/test_compose_reference.py tests/test_workers.py`
Expected: all pass; the reference images do not move (switch off by default).

### Task 6: Through the app

**Files:**
- Test: `backend/tests/test_api.py` (beside `_box_room`)

**Interfaces:**
- Consumes: the upload route, `POST /api/rooms/{id}/compose`, `DELETE /api/rooms/{id}/scan/surfaces/{sid}`, `scanning.scan_summary`. No app code should need to change; if a test fails, the fix belongs to the task that owns the code.

- [ ] **Step 1: Write the tests**

`_pillar_room(client, monkeypatch)`: like `_box_room`, with Task 4's `_room(PILLAR)` scene and its relabelled labels, and `MARBLE_WALL_LEFTOVERS=on`.

```python
def test_an_uploaded_room_with_a_deep_pillar_offers_it_as_a_box(client, monkeypatch):
    s, room = _pillar_room(client, monkeypatch)
    faces_ = [x for x in room["scan"]["surfaces"] if x["group"] == "box-1"]
    assert sorted(x["label"] for x in faces_) == ["Box 1 front", "Box 1 side"]
    from app.services import scanning
    assert scanning.scan_summary(room["id"])["hand_surfaces"] == 0  # the scan made it: a rescan may replace it


def test_the_pillar_is_drawn_with_the_walls_tile(client, monkeypatch):
    # compose with one wall layer for "all walls": the pillar's pixels are no longer the photo's
    ...


def test_the_cross_removes_every_face_of_a_scan_made_box(client, monkeypatch):
    s, room = _pillar_room(client, monkeypatch)
    sid = next(x["id"] for x in room["scan"]["surfaces"] if x["group"] == "box-1")
    r = client.delete(f"/api/rooms/{room['id']}/scan/surfaces/{sid}")
    assert r.status_code == 200
    assert not [x for x in r.json()["scan"]["surfaces"] if x["group"]]
```

Write the compose test in the style of the existing clad compose test in this file (same product fixture, same request body); assert the mean absolute difference between the render and the photo over the pillar's pixels is over 10 grey levels.

- [ ] **Step 2: Run them**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_api.py -k "pillar or scan_made_box"`
Expected: pass. Then the tenancy and route nets: `tests/test_tenancy.py tests/test_routes_fixture.py` pass unchanged (no route changed).

---

## Part 3: measure it, then decide the defaults

### Task 7: The benchmark and the census report the bare wall

**Files:**
- Modify: `backend/scripts/benchmark.py` (`run`, `summarise`, `table`, `room_values`, `TOLERANCE`)
- Create: `backend/scripts/bare_walls.py`
- Test: `backend/tests/test_benchmark.py`

**Interfaces:**
- Consumes: `leftover.bare_wall_share`, `RoomScan.leftovers`.
- Produces:
  - `run`: `per[room]["wall_bare"] = bare_wall_share(result.labels, result.surfaces)` and `per[room]["leftovers"] = result.leftovers` without the boxes.
  - `summarise`: `out["wall_bare"]` (median over the rooms) and `out["leftovers"]` (reason -> count over all rooms). `table`: one line, `wall left bare: median 4.2 % of the wall-labelled pixels; clad 3, low 11, beyond 6, ...`.
  - `room_values`: four more names, taken from the room's top level: `"wall bare"`, `"wall missed"` (`kinds.wall.missed`), `"wall extra"` (`kinds.wall.extra`), `"tile on object"`. `TOLERANCE` gains `"wall bare": 0.01, "wall missed": 0.01, "wall extra": 0.002, "tile on object": 0.002`; lower is better for all four (none is in `HIGHER_IS_BETTER`).
  - `scripts/bare_walls.py`: with no argument, reads every `storage/scans/*/scan.json` and prints the rooms by bare share, with each room's reasons (nothing written, no model). `--fresh <room>` scans that stored room in memory with today's switches through `benchmark.app_scan` and prints its share, its reasons and, per stored wall surface id, the tiled share of that wall's old pixels. `--out <png>` with `--fresh` writes the photo with the bare pieces in red and the clad faces coloured.

- [ ] **Step 1: Write the failing tests** in `test_benchmark.py`, in the style of its existing `room_values` / `compare` tests:

```python
def test_compare_counts_a_room_whose_wall_went_bare_as_worse():
    a = {"rooms": {"r": {"kinds": {"wall": {"missed": 0.02, "extra": 0.001}}, "tile_on_object": 0.0, "wall_bare": 0.03}}}
    b = {"rooms": {"r": {"kinds": {"wall": {"missed": 0.02, "extra": 0.001}}, "tile_on_object": 0.0, "wall_bare": 0.12}}}
    m = benchmark.moved(a, b)
    assert m["wall bare"]["worse"] == 1 and m["wall missed"]["same"] == 1 and m["tile on object"]["same"] == 1


def test_the_summary_counts_the_reasons():
    rooms = {"r1": {**_scored_room(), "wall_bare": 0.1, "leftovers": [{"reason": "low", "px": 9}, {"reason": "clad", "px": 5}]},
             "r2": {**_scored_room(), "wall_bare": 0.0, "leftovers": [{"reason": "low", "px": 4}]}}
    s = benchmark.summarise(rooms)
    assert s["wall_bare"] == pytest.approx(0.05) and s["leftovers"] == {"low": 2, "clad": 1}
```

(`_scored_room()`: whatever helper the file already uses for a room's `score_room` dict; make one from `score_room` on two small masks if there is none.)

- [ ] **Step 2: Run, see `KeyError: 'wall bare'`**

- [ ] **Step 3: Implement both scripts' changes**

- [ ] **Step 4: Run**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_benchmark.py tests/test_script_imports.py`
Expected: pass. Then `.venv/Scripts/python scripts/bare_walls.py | head -20` prints a table without error (stored scans from before Task 5 have no reasons: shown as `-`).

### Task 8: The gate, the defaults, the record

Needs the GPU and no test running. Nothing here is a unit test: each step is a command and a number.

**Files:**
- Create: `docs/acceptance-bare-walls.md`
- Modify (only if the gate passes): `backend/app/pipeline/config.py` (two defaults), `backend/app/pipeline/scan.py` (`SCAN_VERSION = 4` and its comment), `CLAUDE.md` (Architecture: `layout.py`, new `leftover.py` and `clad.py` paragraphs; Gotchas: the env-var list), `README.md` (the two switches, beside `MARBLE_PILASTERS`)

- [ ] **Step 1: The baseline**

Run: `.venv/Scripts/python scripts/benchmark.py --run --split tuning --timing` with both switches off. Keep the result's path as `A.json`.

- [ ] **Step 2: Each switch alone, then both**

Three more runs with `MARBLE_WALL_MIN_BAND=on`, with `MARBLE_WALL_LEFTOVERS=on`, with both: `B1.json`, `B2.json`, `B12.json`. Then `--compare A.json B1.json`, `A B2`, `A B12`.

- [ ] **Step 3: Judge each switch by these, in this order**

| Measure | Passes when |
|---|---|
| `wall extra`, `tile on object` | no room worse |
| `wall missed`, `wall bare` | no room worse; at least one better |
| `drawn wall outline 2px`, `drawn seam gap` | not worse on more rooms than better |
| timing, `scan` median | at most 0.5 s over `A` |

A room that is worse on the first row fails the switch unless looking at it (`bare_walls.py --fresh <room> --out ...`) shows the truth is what is wrong; write down which room and why. A switch that fails stays off and its reason goes in the doc.

- [ ] **Step 4: The room this started from**

Run: `.venv/Scripts/python scripts/bare_walls.py --fresh f60834ae8c494696 --out storage/diag/bare-walls/f608.png` with the switches that passed.
Expected with both: `wall-3`'s old pixels and the bare strip beside them (x >= 1400) tiled at 0.95 or more (today 0.787); the pillar (x 603-678, y 412-839) tiled at 0.9 or more (today 0), as `box-1` with a front and a side; no new tile on the windows or the sack.

- [ ] **Step 5: The holdout, once**

Run the 12 holdout rooms off and with the switches that passed; the same table. A failure here turns the switch off again: do not tune and rerun.

- [ ] **Step 6: Turn on what passed**

Change the defaults in `config.py` and the docstrings' last sentence. Run `scripts/freeze_reference.py --check` and `tests/test_compose_reference.py`: if a pixel moved, look at the difference, re-freeze (`--update`, `FREEZE_COMPOSE=1`) and say so in the doc. Set `SCAN_VERSION = 4`, fix the tests that pin 3, run the whole backend suite. Run `scripts/rescan_rooms.py` as a dry run and put its count in the doc: the owner decides on `--run`.

- [ ] **Step 7: In the browser**

Restart the server. In headless Edge (`playwright-core`, `channel: "msedge"`): sign in, upload the room's photo, wait for `.scan-overlay` to go, check the wall chips show `Box 1`, lay a wall tile on *All walls*, save a screenshot; select the `Box 1` chip, lay another tile, screenshot; press the chip's cross, confirm, screenshot. The work is not done until these three pictures exist and show the pillar and the right wall tiled, the pillar alone re-tiled, and the pillar bare again.

- [ ] **Step 8: Write `docs/acceptance-bare-walls.md`**

The four runs' compare tables, the holdout's, the room's before and after numbers and pictures, the summary's reasons count, what failed and stays off, the rescan's dry-run count, and the known limits (below).

---

## Not in this plan

- Retiring `join_pilasters` / `_proud_wall_pieces`: they stay; the leftover step only sees what they leave. Decide after the gate shows whether it covers their rooms.
- Refitting a wall's plane with the wider band, and a millimetre floor for the floor, the ceiling or a countertop: not measured as needed.
- Joining an `on_wall` piece back to its wall: the depth check's judgement stands until the count of such pieces says otherwise.
- A reason shown to the seller or the admin in the UI: the reasons are in `scan.json` and the scripts; a page for them is a later decision.
- Telling a cupboard from a pillar when the label model calls both wall: only the label model can; the gate measures how often it happens.
