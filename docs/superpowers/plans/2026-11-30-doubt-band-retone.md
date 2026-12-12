# Re-toning the Band of Doubt Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The rim of old surface around objects in the room view is shown re-toned to the new tile, so it no longer reads as a halo, without the scan having to decide where the object's edge is.

**Architecture:** One new pure module, `pipeline/band.py`: from the label map and the mask of what was laid it finds the band of doubt, and re-tones the composed image there from the old surface's local colour to the new tile's. `main.compose` calls it once, as its last step. The scan, the labels and every alpha stay as they are.

**Tech Stack:** Python 3.12, NumPy, OpenCV (`cv2`), pytest. No new dependency, no model.

**Spec:** `docs/superpowers/specs/2026-11-30-doubt-band-retone-design.md` (read it first: the formula, what the band is, what was measured, what it costs).

## Global Constraints

- Run from `backend/`: tests `.venv/Scripts/python -m pytest -q -p no:warnings`; one test `... tests/test_band.py::test_name`.
- This plan's history lives in the shadow repository: every git command is `sh .superpowers/g <args>` from the repository root, never bare `git`. Add files **by path**, only the files a task names.
- Python files and docs are CRLF. Edit with a tool that keeps line endings.
- **The pass changes pixels of the composed image only.** No task touches `scan.py`, `coverage.py`, `objects.py`, a label map or a surface's alpha. The camouflage tests in `tests/test_objects.py` and the alpha tests in `tests/test_coverage.py` are not edited and keep passing.
- With `MARBLE_BAND=off` the composed image is today's, pixel for pixel.
- Constants live at the top of `band.py` with a comment that says what they are for and where the number came from (the spec's prototype on render `fabbbbdc2ec54707.jpg`).
- A new `MARBLE_*` switch is a function in `pipeline/config.py` built on `flag(...)`, read per call, and named in `README.md` (`tests/test_readme.py::test_every_setting_is_mentioned`).
- Exact values: `RING_PX = 6`, `INSIDE_PX = 3.0`, `SIGMA_PX = 3.0`, `SIGMA_WIDE_PX = 8.0`, `MIN_SHARE = 0.05`, `MIN_SHARE_WIDE = 0.02`, `GAIN_FLOOR = 4.0`, `GAIN_MAX = 2.0`.
- Tests never load a model. The acceptance script composes stored rooms (no GPU) and leaves nothing behind in `storage/renders`.
- Do not run `scripts/rescan_rooms.py --run`. Do not stop or restart the server on port 8000.

## Review Focus

1. **Only some walls are laid** and a thin object stands between a laid wall and a bare one: the bare wall and the object's far side do not change. Test in Task 1.
2. **A worktop that is not laid, beside a wall that is:** its pixels do not change. Test in Task 1.
3. **A light tile on a black wall** (`old` near 0): no overflow, no NaN, the ring still becomes the tile. Test in Task 1.
4. **A room with no label map, or a compose that lays nothing next to an object:** the image comes back unchanged and nothing raises. Test in Task 1.
5. **A hand-made surface laid over an object** (the customer circled it in): the tile on the object is not re-toned back towards the photo. Test in Task 1.

---

### Task 1: The band and the re-toning

**Files:**
- Create: `backend/app/pipeline/band.py`
- Modify: `backend/app/pipeline/config.py` (one function)
- Modify: `README.md` (one line in the switch list, after `MARBLE_SLAB_EDGE`)
- Test: `backend/tests/test_band.py`

**Interfaces:**
- Consumes: `labels.FLOOR, WALL, COUNTERTOP, OBJECT`; `config.flag`.
- Produces:
  - `config.band_enabled() -> bool` - `flag("MARBLE_BAND", True)`.
  - `band.KIND_CODE: dict[str, int]` - `{"floor": FLOOR, "wall": WALL, "countertop": COUNTERTOP, "counter_edge": COUNTERTOP}`.
  - `band.doubt_band(labels: np.ndarray, tiled: np.ndarray, codes: set[int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]` - `(ring, weight, sure)`: `ring` bool, `weight` float32 0..1 (non-zero only on OBJECT pixels), `sure` bool (surely tiled).
  - `band.retone(render_bgr: np.ndarray, photo_bgr: np.ndarray, labels: np.ndarray | None, tiled: np.ndarray, codes: set[int]) -> np.ndarray` - uint8, the size of `render_bgr`; returns `render_bgr` itself when there is nothing to do (no labels, nothing tiled, no codes, no ring).

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_band.py`

```python
"""The band of doubt around objects, re-toned from the old surface to the new tile (`pipeline/band.py`)."""
import cv2
import numpy as np

from app.pipeline import band, config
from app.pipeline.labels import COUNTERTOP, OBJECT, WALL


def world(old=180, tile=30, obj=60, ring=2, light=None):
    """A wall of `old` with a 40 x 30 object of `obj`; the wall is laid in `tile` up to `ring` px from the
    object, as the scan's safety ring leaves it. Returns photo, render, labels, tiled."""
    h, w = 120, 160
    labels = np.full((h, w), WALL, np.uint8)
    labels[40:70, 60:100] = OBJECT
    light = np.ones((h, w), np.float32) if light is None else light
    photo = np.clip(np.full((h, w, 3), old, np.float32) * light[..., None], 0, 255)
    photo[labels == OBJECT] = obj
    near = cv2.dilate((labels == OBJECT).astype(np.uint8), np.ones((2 * ring + 1,) * 2, np.uint8)).astype(bool)
    tiled = ~near
    render = photo.copy()
    render[tiled] = np.clip(tile * light[tiled], 0, 255)[..., None]
    return photo.astype(np.uint8), render.astype(np.uint8), labels, tiled


def _depth(labels):
    return cv2.distanceTransform((labels == OBJECT).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)


def test_the_rim_of_old_surface_becomes_the_tile():
    photo, render, labels, tiled = world()
    out = band.retone(render, photo, labels, tiled, {WALL})
    obj = labels == OBJECT
    rim = ~obj & ~tiled
    assert int(render[rim].mean()) == 180  # the old wall, before
    assert np.abs(out[rim].astype(int) - 30).max() <= 2
    d = _depth(labels)
    core = obj & (d > band.INSIDE_PX + 0.5)
    assert np.array_equal(out[core], render[core])  # the object itself is not touched
    far = cv2.erode(tiled.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    assert np.array_equal(out[far], render[far])  # nor the tile away from it
    assert 5 < out[obj & (d <= 1.0)].mean() < 25  # its outer pixel sits in the tile's tone (60 -> about 17)


def test_the_light_of_the_room_is_kept():
    xx = np.mgrid[0:120, 0:160][1]
    light = (0.6 + 0.4 * xx / 159).astype(np.float32)
    photo, render, labels, tiled = world(light=light)
    out = band.retone(render, photo, labels, tiled, {WALL})
    rim = (labels != OBJECT) & ~tiled
    assert np.abs(out[rim][:, 0] - 30 * light[rim]).max() <= 3


def test_nothing_to_do_returns_the_image_itself():
    photo, render, labels, tiled = world()
    assert band.retone(render, photo, None, tiled, {WALL}) is render
    assert band.retone(render, photo, labels, np.zeros_like(tiled), {WALL}) is render
    assert band.retone(render, photo, labels, tiled, set()) is render
    no_object = np.full_like(labels, WALL)
    assert band.retone(render, photo, no_object, np.ones_like(tiled), {WALL}) is render


def test_a_worktop_that_is_not_laid_keeps_its_photo():
    photo, render, labels, tiled = world()
    labels[90:120] = COUNTERTOP
    photo[90:120] = 120
    render[90:120] = 120
    tiled[88:120] = False  # the wall stays 2 px clear of the worktop
    out = band.retone(render, photo, labels, tiled, {WALL})
    assert np.array_equal(out[90:120], render[90:120])


def test_a_thin_object_between_a_laid_wall_and_a_bare_one():
    h, w = 80, 120
    labels = np.full((h, w), WALL, np.uint8)
    labels[:, 58:63] = OBJECT
    photo = np.full((h, w, 3), 180, np.uint8)
    photo[:, 58:63] = 60
    tiled = np.zeros((h, w), bool)
    tiled[:, :56] = True  # only the wall on the left is laid
    render = photo.copy()
    render[tiled] = 30
    out = band.retone(render, photo, labels, tiled, {WALL})
    assert np.array_equal(out[:, 63:], render[:, 63:])  # the bare wall
    assert np.abs(out[5:-5, 56:58].astype(int) - 30).max() <= 2  # the rim on the laid side
    across = [int(v) for v in out[40, 58:63, 0]]
    assert across[0] < across[1] < across[2] < 60 and across[3:] == [60, 60]  # fades from the laid side only


def test_a_light_tile_on_a_dark_wall_and_on_a_black_one():
    photo, render, labels, tiled = world(old=40, tile=230, obj=200)
    out = band.retone(render, photo, labels, tiled, {WALL})
    rim = (labels != OBJECT) & ~tiled
    assert np.abs(out[rim].astype(int) - 230).max() <= 6
    photo, render, labels, tiled = world(old=0, tile=200, obj=90)
    out = band.retone(render, photo, labels, tiled, {WALL})
    assert out.dtype == np.uint8 and out.shape == render.shape
    assert np.abs(out[(labels != OBJECT) & ~tiled].astype(int) - 200).max() <= 6


def test_tile_laid_over_the_object_is_left_alone():
    """The customer drew the surface over the object: it is tiled on both sides of its outline, there is
    no rim, and the tile on it is not re-toned back towards the photo."""
    photo, render, labels, _ = world()
    render[:] = 30
    assert band.retone(render, photo, labels, np.ones(labels.shape, bool), {WALL}) is render


def test_the_band_itself():
    photo, render, labels, tiled = world()
    ring, weight, sure = band.doubt_band(labels, tiled, {WALL})
    obj = labels == OBJECT
    assert ring.dtype == bool and weight.dtype == np.float32 and sure.dtype == bool
    assert not (ring & obj).any() and not (ring & sure).any() and not (sure & obj).any()
    assert ((~obj & ~tiled) <= ring).all()  # the whole rim is in the ring
    assert weight[~obj].max() == 0 and 0 < weight[obj].max() <= 1
    assert weight[obj & (_depth(labels) > band.INSIDE_PX + 0.5)].max() == 0


def test_the_switch(monkeypatch):
    assert config.band_enabled()
    monkeypatch.setenv("MARBLE_BAND", "off")
    assert not config.band_enabled()
```

Every number in these tests was produced by the spec's prototype (the rim 0 levels off, the light within 1 level, the outer pixel 17, the thin object 17 / 34 / 51 / 60 / 60, the black wall's rim 200).

- [ ] **Step 2: Run them, see them fail**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_band.py`
Expected: an import error, `cannot import name 'band'`.

- [ ] **Step 3: Implement `band.py` and the switch**

The module docstring says, in the project's plain style, why the band is re-toned instead of decided (the spec's table in two sentences) and gives the formula. The algorithm is the prototype's, which the tests do not determine on their own:

```python
def _local(img, mask, sigma):
    """The image's local mean over `mask` only, and the share of `mask` in that neighbourhood."""
    m = mask.astype(np.float32)
    n = cv2.GaussianBlur(m, (0, 0), sigma)
    return cv2.GaussianBlur(img * m[..., None], (0, 0), sigma) / np.maximum(n, 1e-4)[..., None], n


def doubt_band(labels, tiled, codes):
    obj = labels == OBJECT
    k3 = np.ones((3, 3), np.uint8)
    sure = cv2.erode(tiled.astype(np.uint8), k3).astype(bool) & ~obj
    open_ = ~obj & np.isin(labels, list(codes))
    reach = sure.copy()
    for _ in range(RING_PX + 2):  # from the tile towards the object, never across it
        reach = (cv2.dilate(reach.astype(np.uint8), k3).astype(bool) & open_) | reach
    d_out = cv2.distanceTransform((~obj).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    ring = reach & ~sure & (d_out <= RING_PX)
    weight = np.zeros(labels.shape, np.float32)
    if ring.any():  # into the object from the laid side only: by the distance to the ring, not to any outline
        d_ring = cv2.distanceTransform((~ring).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        inner = obj & (d_ring <= INSIDE_PX + 0.5)
        weight[inner] = np.clip(1.0 - (d_ring[inner] - 0.5) / INSIDE_PX, 0.0, 1.0)
    return ring, weight, sure


def retone(render_bgr, photo_bgr, labels, tiled, codes):
    if labels is None or not codes or not tiled.any():
        return render_bgr
    ring, weight, sure = doubt_band(labels, tiled, codes)
    if not ring.any():
        return render_bgr
    photo, render = photo_bgr.astype(np.float32), render_bgr.astype(np.float32)
    old, n = _local(photo, sure, SIGMA_PX)
    new, _ = _local(render, sure, SIGMA_PX)
    old_wide, n_wide = _local(photo, sure, SIGMA_WIDE_PX)
    new_wide, _ = _local(render, sure, SIGMA_WIDE_PX)
    thin = n < MIN_SHARE  # too little sure tile close by: look further
    old[thin], new[thin] = old_wide[thin], new_wide[thin]
    known = (n >= MIN_SHARE) | (n_wide >= MIN_SHARE_WIDE)
    gain = np.clip((new + GAIN_FLOOR) / (old + GAIN_FLOOR), 0.0, GAIN_MAX)
    toned = np.clip(new + (photo - old) * gain, 0, 255)
    out = render.copy()
    r = ring & known
    out[r] = toned[r]
    i = (weight > 0) & known
    out[i] = (1 - weight[i, None]) * render[i] + weight[i, None] * toned[i]
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)
```

Type hints and docstrings as the interface block gives them. `config.band_enabled` sits beside `slab_edge_enabled`, with a docstring that calls it a rollback switch. The README line: `MARBLE_BAND` - the rim of old surface around objects in the room view is re-toned to the new tile (default on; `off` shows the old photo there, as before 2026-11-30).

- [ ] **Step 4: Run the tests, see them pass**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_band.py tests/test_readme.py`
Expected: all pass (9 in `test_band.py`).

- [ ] **Step 5: Commit**

```bash
sh .superpowers/g add backend/app/pipeline/band.py backend/app/pipeline/config.py backend/tests/test_band.py README.md
sh .superpowers/g commit -m "the band of doubt around an object, re-toned from the old surface to the tile"
```

---

### Task 2: The room view uses it

**Files:**
- Modify: `backend/app/main.py` (`compose` only)
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: `band.retone(render_bgr, photo_bgr, labels, tiled, codes)`, `band.KIND_CODE`, `config.band_enabled()` (Task 1).
- Produces: `POST /api/rooms/{id}/compose` returns the re-toned image when the switch is on. Nothing else changes: same request, same response shape.

In `compose`, after the loop that draws the jobs and before the image is saved, the one call:

```python
    if config.band_enabled():
        codes = {band.KIND_CODE[surf.kind] for _, surf in jobs if surf.kind in band.KIND_CODE and not surf.group}
        out = band.retone(out, photo, room_scan.labels, tiled, codes)
```

`photo`, `tiled`, `jobs` and `room_scan` are already there (`tiled` is the bool mask every branch of the loop and `countertop.render_worktop` update). A clad object's faces (`surf.group`) are surfaces laid on the object itself: they add no code. Import `band` and `config` the way `main.py` imports its other pipeline modules.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_api.py`, next to the other compose tests

`_scene_room(client, monkeypatch, **scene_kw)` is that file's room; `_dark_marble(client)` and `_layer(marble_id, surface_ids)` are `tests/test_room_scale.py`'s product and compose layer. The composed image is saved as a JPEG, so the tests look at what `band.retone` was given and gave back, not at the file:

```python
def _spy_on_the_band(monkeypatch):
    from app import main

    calls = []
    real = main.band.retone

    def spy(render, photo, label_map, tiled, codes):
        out = real(render, photo, label_map, tiled, codes)
        calls.append({"render": render.copy(), "out": out.copy(), "labels": label_map, "tiled": tiled.copy(),
                      "codes": set(codes)})
        return out

    monkeypatch.setattr(main.band, "retone", spy)
    return calls


def test_the_room_view_re_tones_the_rim_around_objects(client, monkeypatch):
    """The last step of the room view: the rim of old surface around an object is re-toned, and nothing
    away from objects changes."""
    from app.pipeline import band
    from app.pipeline.labels import FLOOR, OBJECT, WALL

    from .test_room_scale import _dark_marble, _layer

    _, room = _scene_room(client, monkeypatch, obj=(-1200.0, -400.0, 3000.0, 3600.0, 600.0))
    calls = _spy_on_the_band(monkeypatch)
    r = client.post(f"/api/rooms/{room['id']}/compose",
                    json={"layers": [_layer(_dark_marble(client)["id"], ["floor", "wall-1", "wall-2"])]})
    assert r.status_code == 200, r.text
    assert len(calls) == 1 and calls[0]["codes"] == {FLOOR, WALL}
    c = calls[0]
    obj = c["labels"] == OBJECT
    changed = (c["out"] != c["render"]).any(-1)
    assert changed.sum() > 200
    d_out = cv2.distanceTransform((~obj).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    d_in = cv2.distanceTransform(obj.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    assert (d_out[changed & ~obj] <= band.RING_PX).all()
    assert (d_in[changed & obj] <= band.INSIDE_PX + 1).all()


def test_the_switch_leaves_the_room_view_as_it_was(client, monkeypatch):
    from .test_room_scale import _dark_marble, _layer

    _, room = _scene_room(client, monkeypatch, obj=(-1200.0, -400.0, 3000.0, 3600.0, 600.0))
    calls = _spy_on_the_band(monkeypatch)
    monkeypatch.setenv("MARBLE_BAND", "off")
    r = client.post(f"/api/rooms/{room['id']}/compose",
                    json={"layers": [_layer(_dark_marble(client)["id"], ["floor", "wall-1", "wall-2"])]})
    assert r.status_code == 200, r.text
    assert calls == []
```

If `_scene_room` with `obj=` does not give the surfaces `floor`, `wall-1`, `wall-2` (the scene also has a counter), use the ids its scan block lists for the floor and the walls, and say so in the report.

- [ ] **Step 2: Run them, see them fail**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_api.py -k "re_tones_the_rim or leaves_the_room_view"`
Expected: both fail with `AttributeError: module 'app.main' has no attribute 'band'`.

- [ ] **Step 3: Add the call to `compose`**

- [ ] **Step 4: Run the API, room-scale, reference and band tests**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_api.py tests/test_room_scale.py tests/test_band.py tests/test_reference.py tests/test_countertop_bugs.py tests/test_level.py`
Expected: all pass. The reference images do not move: `tests/render_cases.py` draws through the render functions, not through `compose`. If one moves, stop and report which.

- [ ] **Step 5: Commit**

```bash
sh .superpowers/g add backend/app/main.py backend/tests/test_api.py
sh .superpowers/g commit -m "the room view re-tones the rim around objects"
```

---

### Task 3: The real rooms, the docs

**Files:**
- Create: `backend/scripts/band_acceptance.py`
- Modify: `docs/acceptance-edges.md`, `CLAUDE.md`, `README.md`
- Test: the whole suite

**Interfaces:**
- Consumes: `main.compose`, `band.doubt_band`, `band._local`, `config.band_enabled`.
- Produces: `scripts/band_acceptance.py --rooms <id> [<id> ...] --marble <wall product id> [--floor-marble <id>] --out <dir>`: per room `<room>-off.jpg`, `<room>-on.jpg`, a 4x crop pair per object next to a laid surface (`<room>-<n>-off.png`, `-on.png`), and one line of numbers.

- [ ] **Step 1: Write `scripts/band_acceptance.py`**

Frame as `scripts/countertop_acceptance.py` (the `BACKEND` path insert, argparse, a docstring with the command). For each room it composes twice through `main.compose` itself, once with `MARBLE_BAND=off` and once with it on (set `os.environ` around the call), with one layer: the wall product on every wall surface of the scan (and the floor product on the floor, when given). `compose` wants a signed-in user who may see the product and a request: pass the admin's `User` row read from the database and `starlette.requests.Request({"type": "http", "headers": []})`. Each call saves a render under `storage/renders`: read it, copy it to `--out`, and delete that one file again, so the storage is as it was.

The number per room, **old surface left in the ring**: with `ring, _, sure = band.doubt_band(labels, tiled, codes)` (`tiled` = any laid surface's alpha >= 0.5), `old` = `band._local(photo, sure, 3)` and `new` = `band._local(render_on, sure, 3)`, the mean over the ring of `clip(|image - new| / max(|old - new|, 8), 0, 1)` (norms over the three channels), for the off image and for the on image. 1 is the old photo, 0 is the tile.

- [ ] **Step 2: Run it on the five rooms**

Pick a wall product whose tone is far from these rooms' own walls (list the products with the admin's catalogue; name the one you used in the doc). Run:

```bash
.venv/Scripts/python scripts/band_acceptance.py --rooms d26d3ac523a645e6 5b7e4710efc6424c 6f51c4ccafe0482c f5b8f0d19a02474e 385d5ceff95e4dfa --marble <id> --out storage/diag/band
```

Pass: in every room the number falls from above 0.5 (off) to under 0.1 (on); `sh .superpowers/g status --short` shows no file under `backend/storage` (it is ignored) and `storage/renders` has the same file count as before the run.

Then look at every `-on.png` crop beside its `-off.png`, one by one, and write down per room what you see: the rim gone or not, and any edge that reads as a defect (a dark or bright line on an object, a broken grout joint, a patch of old surface left). This is the acceptance; the number only guards regressions. Do not tune a constant on what you see: record it.

- [ ] **Step 3: The whole suite**

Run: `.venv/Scripts/python -m pytest -q -p no:warnings`
Expected: all pass (the count before this plan plus `test_band.py`'s 9 and Task 2's 2; 2 xfailed stay). If the run is cut off by the tool's time limit, run it in two halves by file list and report both result lines.

- [ ] **Step 4: The docs**

- `docs/acceptance-edges.md`: a section "The rim re-toned in the room view": the command, the product used, the table (room, old surface left off / on), and the per-room notes of Step 2, defects included.
- `CLAUDE.md`: a `band.py` bullet in the architecture list (after `render.py`: what the band is, the formula in words, that it is the last step of `main.compose` and touches no alpha); `MARBLE_BAND` under the switches and under "read per call"; `band_acceptance.py` among the commands; `test_band.py` in the testing list; one gotcha: the tile under the band is a local mean of the laid tile, not its pattern.
- `README.md`: the acceptance command where the other acceptance scripts are listed, if they are.

- [ ] **Step 5: Commit**

```bash
sh .superpowers/g add backend/scripts/band_acceptance.py docs/acceptance-edges.md CLAUDE.md README.md
sh .superpowers/g commit -m "the rim re-toned, on real rooms: the numbers and what a person sees"
```

---

## After this plan

- The owner's server on port 8000 runs the old code until it is restarted. Stored rooms need no rescan: the pass works on the scans as they are.
- `INSIDE_PX` (3.0) is the one number a person may want to change after looking at the crops: lower keeps object edges untouched and leaves more of the rim on thin fixtures. That is the owner's call, made on the pictures.
- Left for later, each its own piece of work: the tile's own pattern under the band (render the tile there instead of a local mean); the same pass in the editor's preview; removing the unused `pipeline/edges.py` and its reserved switch.
