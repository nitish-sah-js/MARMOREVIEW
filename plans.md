# Plan: "Clad an object" — tile every face of a box, not one flat patch

> **On approval, this session:** (1) saves this document as
> `C:\Users\NITISH\coding\projects\marbe_image\plans.md` (the record another model can read),
> then (2) implements it phase by phase (section 6), running the suite after each phase, and
> (3) runs the whole of section 9 before reporting done.
> The AI lighting pass (route B) is **out of scope** and comes later.

## 1. Context

A customer selects a masonry box (a concealed-cistern box, a ledge, a pillar) and asks for
tile on it. Today the whole selection becomes **one** hand-made surface on **one** plane, so
the tile grid runs flat across the box's corners and every side looks the same. The reference
picture the owner wants shows the box with a front, a side and a top, each tiled on its own
plane, with straight edges between them and a darker side.

The room's depth points (MoGe, `storage/geometry/{room_id}.npz`) already resolve those faces.
Measured on the real room `112a7c73c4c84b23`, selection mask `eb305c2503ff4f1d` (prototype
run in memory, nothing written):

| Face | Share of selection | Size on its plane | Angle to gravity |
|---|---|---|---|
| front | 53 % | 1175 × 715 mm | 88° |
| side | 29 % | 1182 × 240 mm | 89° |
| top | 6 % | 718 × 219 mm | 4° |

- The three faces are 85–87° to each other, each flat to 3–4 mm RMS.
- A fourth candidate plane (3 %, 8° from the front, 54 mm proud of it) is the flush plate and
  pipe fitting. It must **not** become a face.
- `coverage._ownership(planes, eligible, K, farthest=True)` partitions the selection exactly
  (sum of alphas = 1.0 over the mask) and agrees with the depth labels: IoU 0.96 / 0.98 / 0.80.
- The whole split takes 0.27 s.

**Intended outcome:** in "Fix a surface", the customer ticks "This is a box or pillar: tile
every side" and saves. The scan then holds one surface per face, grouped as one "Box N", each
on its own plane, with straight seams, tile joints that start at the box's corner, and light
that keeps the faces' relative brightness. The seller's real slab stays true (no generative
model).

## 2. Ideal state (what done means)

1. A clad save of a box selection yields **2–5 wall surfaces sharing a `group`**, each with
   its own plane fitted to the depth points; their alphas sum to the selection's alpha.
2. Seams between faces are the projected plane-intersection lines: straight and anti-aliased.
3. Fixtures on a face (a plate, a pipe) belong to that face, never a face of their own.
4. On both vertical faces a tile joint lies on their shared corner; horizontal joints sit at
   the same heights as the room's walls (the floor line) when the floor is known.
5. Faces of one group are lit relative to **one** reference, so a side in shade stays darker
   than the front. (Each surface is normalised to its own median today: that would flatten it.)
6. Without depth points, or when the selection is one plane, the save falls back to today's
   single surface and says so. Nothing errors.
7. The room view shows one chip per box ("Box 1"), and "All walls" includes it.
8. Every existing test and every reference image passes unchanged, except the one test that
   pins the scan block's key set.

Anti-criteria: no new HTTP route; no pixel moved in `tests/reference/`; no change to how
scanned (non-hand) surfaces are made; no model download; the tenancy rules untouched.

## 3. State of the working tree (read before touching anything)

- **108 files are modified and uncommitted.** Never run `git stash`, `git checkout --`,
  `git reset` or `git clean`. Compare behaviour by toggling a constant, not by stashing.
- Two fixes from this session are already in the tree and are prerequisites. Do not redo or
  revert them:
  - `backend/app/main.py`: `_Edits.kept` (what the editor showed survives the object cut).
  - `backend/app/pipeline/render.py`: `COVER_SELF_FRAC` and `render_surface(...,
    object_is_surface=True)`; every `draw` closure passes `surf.kind != "counter_edge"`
    (`main.py` ×2, `tests/render_cases.py`, `scripts/diagnose_top.py`,
    `scripts/countertop_acceptance.py`).
- The server (port 8000) runs without `--reload`: restart it after backend edits. Frontend
  changes need `npm run build`.
- Project rules live in `CLAUDE.md` (repo root). Read it first; its conventions bind this work.

## 4. Decisions taken (change here if the owner disagrees)

| Decision | Choice | Why |
|---|---|---|
| Trigger | explicit checkbox, default off (on when re-fixing a box) | a wrong automatic split of a plain wall is worse than one click |
| Kind | faces are `kind="wall"`; `clad` with floor / countertop → 400 | a box takes wall tile; the countertop has its own slab system |
| Identity | faces get ordinary ids `wall-N`; a new field `group="box-N"` ties them | everything keyed by id keeps working; no id-suffix convention |
| Scale | faces use the depth model's millimetres (`source="points"`) | same as every scanned surface; the yellow quad's width is ignored for a clad save |
| Other surfaces under the box | their alpha loses the box's pixels | the customer said an object stands there |
| Splits on a replaced surface | dropped when one surface becomes several faces | split lines cannot be assigned to faces |
| Split mode on a box chip | disabled in v1 | one chip targets several surfaces |
| Editor "Result" preview | still one flat plane in v1 (see Phase 6, optional) | the room view is the truth |

## 5. Design

### 5.1 New module `backend/app/pipeline/faces.py` (pure, no I/O, no labels)

```python
@dataclass
class Face:
    normal: np.ndarray    # (3,) unit, camera frame; {X : normal @ X == distance}
    distance: float       # mm, > 0  (so normal @ ray > 0 on the visible side)
    alpha: np.ndarray     # float32 (h, w), 0..1
    role: str             # "front" | "side" | "top"
    convex_with: set[int] # indices of the faces it shares a convex edge with

def split_faces(alpha: np.ndarray, geo: RoomGeometry, down: np.ndarray | None = None,
                usable=None) -> list[Face]:
    """The planar faces of the selected object, largest first; [] when the selection is
    one plane (or has too few points) - the caller then saves a single surface."""
```

`alpha` is the selection's soft alpha (float). `usable(normal, distance, mask) -> bool` lets
the caller reject a face that cannot get a valid quad (5.2); a rejected face is not a face and
its pixels go to the faces that remain.

Outcomes the function must reach (the numbers are the prototype's, as module constants):

- **Fit**: sequential RANSAC on the selection's valid depth samples (the strided grid:
  `points[i, j]` is pixel `(j*stride, i*stride)`), at most `MAX_FACES = 5` rounds, seeded
  (`np.random.default_rng(0)`), refit with `layout._refit`. The inlier band is **absolute**:
  `clip(0.006 × median depth, 6, 20)` mm.
- **Accept** a candidate when it holds ≥ `MIN_FACE_SHARE = 0.03` of the samples and ≥ 60
  samples, is ≥ `MIN_FACE_MM = 60` on its short side (5–95 % extents, as
  `layout._worktop_size`), and is ≥ `FACE_MIN_ANGLE_DEG = 25` from every accepted face.
  A candidate nearer than 25° to an accepted face is a protrusion: its samples leave the pool
  and are assigned later. Stop when the share drops below the minimum.
- **Fewer than two faces → `[]`.**
- **Label** every sample with its nearest face when the residual is < 2 × band; give the
  rest (protrusions, flying pixels at depth edges, invalid depth) the label of the nearest
  labelled sample in the image (`cv2.distanceTransformWithLabels`); remove speckle; upsample
  to full size (nearest) and fill mask pixels the grid does not reach the same way.
- **Convexity per touching pair** (i, j): convex when the median of `pts_i @ n_j - d_j` is
  positive **both ways** (on the real box: +69 … +514 mm). Otherwise concave.
- **Alphas**: build `layout.ScanPlane(id, "wall", normal, distance, support=label_k)` per
  face and call `coverage._ownership(planes, eligible, K, farthest=True)` with
  `K = geometry.intrinsics(geo.focal_px, w, h)` and
  `eligible_k = label_k | ⋃_{j convex with k} (coverage._near(label_k) & label_j)`.
  So a convex edge becomes the exact, supersampled intersection line, and a concave edge keeps
  the data's own boundary. A mask pixel nobody owns goes to its label's face. Finally multiply
  every face by the selection's `alpha`.
- **Roles**: level = angle to `down` < 20° (without `down`: `|n_y| ≥ cos 35°`) → `"top"`;
  the largest other face → `"front"`; the rest → `"side"`.

### 5.2 Save path — `backend/app/main.py`

- `ScanSurfaceIn.clad: bool = False`. `clad` with `kind != "wall"` → `HTTPException(400)`.
- New helper `_room_down(room_id, geo)` → `(down, floor_plane)`: refit the floor from the
  cached labels, `layout._fit_floor(layout._class_points(scan.load_labels(room_id),
  labels.FLOOR, geo), np.random.default_rng(0))`; its normal is gravity. `(None, None)` when
  there are no labels or no floor (then `plane_from_fit` falls back to vanishing points).
- New helper `_clad_faces(room, img, mask, geo) -> list[scan.ScanSurface] | None`, called
  inside `add_scan_surface` under `scan.room_lock`:
  1. `sel = straighten.straighten_alpha(GaussianBlur(mask, 0.8), img, _photo_lines(room.image))`
     — the object's outline is straightened **once, at save**.
  2. `faces = faces.split_faces(sel, geo, down, usable=...)`; `[]` → return `None`.
  3. A quad per face with `geometry.plane_from_fit(img, face.alpha >= 0.5, surface, f,
     normal, distance, ..., min_edge_px=geometry.MIN_EDGE_QUAD_PX, plausible=False)`,
     `f = geo.focal_px`: vertical faces as `"wall"` with `down=down`; the top as
     `"countertop"` with `grid_dir=front.normal`. A face is usable only when the plane is not
     `None`, the quad is on screen and `geometry.quad_is_valid(quad, MIN_EDGE_QUAD_PX)`
     (the checks of `scan._surfaces.fit`).
  4. The grid origin `offset_mm`, with `scan._plane_coords`, `scan._meet`, `scan._mask_coords`:
     - vertical face, **u**: the corner it shares with another vertical face it is convex
       with (`_meet(face, other)`); else the minimum u of its mask (as `scan._wall_offset`).
     - vertical face, **v**: the floor line `_meet(face, floor_plane)` when the floor is
       known; else its seam with the top; else the maximum v of its mask.
     - top, **(u, v)**: the corner `_meet(top, front, side)`; else a point of `_meet(top, front)`.
- In `add_scan_surface`, when `body.clad`:
  - no geometry, or `_clad_faces` is `None` → continue down today's single-surface path and
    add `"clad": {"faces": 1, "reason": "no_depth" | "one_plane"}` to the response;
  - otherwise skip the object cut entirely (the customer selected the object) and:
    - `replaces` given → remove that surface, or **every** surface of its group when it has
      one, and reuse that group id; else the group id is the first free `box-N`;
    - ids are the first free `wall-N`; labels `"Box N front"`, `"Box N side"`, `"Box N top"`
      (a second side: `"Box N side 2"`); `source="hand"`, `group=<id>`;
    - every **other** wall / floor surface: `alpha *= 1 - sel`;
    - one `training.log_fix` call for the whole selection (`surface_id` = the group id);
    - response: `scan.scan_block(...)` plus `"clad": {"group": "box-N", "faces": n}`.
- A **non-clad** replace of a grouped face keeps `old.group` (as it keeps `old.splits`).
- `surface_selection` (`POST .../scan/surfaces/{sid}/selection`): for a grouped surface the
  mask is the union of the group's alphas ≥ `scan.ALPHA_ON`.
- Render order: grouped faces after plain walls. One key for both sorts
  (`add_scan_surface`'s `surfaces.sort` and `compose`'s `jobs.sort`):
  `(_RENDER_ORDER[kind], 1 if group else 0)`.
- `compose`, for a surface with a group: no `straighten_alpha` (stored straightened),
  `covered=None` (the object is the surface), and `light_ref` = the union of the group's
  alphas ≥ 0.5 across the scan, passed through `draw` to `render_surface`.

### 5.3 Shared light reference — `backend/app/pipeline/render.py`

`render_surface(..., light_ref: np.ndarray | None = None)` → `_cached_shading_map` →
`decomposed_shading_map` and `shading_map`: when given, the "1.0" reference is the median
over `light_ref` instead of the surface's own pixels. The cache key includes the reference's
digest. Default `None` = today's behaviour, so no reference image moves.

### 5.4 Geometry — `backend/app/pipeline/geometry.py`

`plane_from_fit(..., plausible: bool = True)`: `False` skips the two "implausible for
`surface`" early returns (a wall steeper than 35°; a level plane tilted > 75° or outside
`CAMERA_HEIGHT_RANGE_MM`). The frame and quad code is unchanged.

### 5.5 Persistence — `backend/app/pipeline/scan.py`

`ScanSurface.group: str | None = None`; `save_scan` writes `"group"`; `load_scan` reads
`m.get("group")` (old scans load as `None`); `scan_block` returns `"group"`. `SCAN_VERSION`
stays 3 (hand-made surfaces, not a new scan).

### 5.6 Frontend

- `frontend/src/api.ts`: `ScanSurface.group: string | null`; `AddSurfaceParams.clad?: boolean`;
  `Scan.clad?: { group?: string; faces: number; reason?: string }`.
- `frontend/src/pages/Visualize.tsx`: state `clad`, a `label.check` checkbox directly above
  "Use this surface" (`fixMode && surface === "wall"` only), text "This is a box or pillar:
  tile every side". `saveSurface` sends `clad`. Initial value true when the replaced surface
  has a group (new optional prop from `App.tsx`, which already holds `fixing.surface`).
- New `frontend/src/surfaceGroups.ts` (pure): `surfaceTargets(surfaces)` →
  `[{ id, label, surfaceIds }]`; grouped faces collapse into one target `group:<gid>`,
  labelled from the id (`box-1` → "Box 1"); `targetIds(surfaces, target)` resolves a target
  (a surface id, a group target or `"all"`) to surface ids.
- `frontend/src/pages/RoomView.tsx`: chips, `composeLayers`, the fix chooser and `fixTarget`
  go through those two helpers (a group's fix target is its first face; Split is disabled for
  a group target). After a save whose `scan.clad.faces === 1` while `clad` was asked, show a
  one-line note: "No separate sides were found here, so it was saved as one surface."
- `frontend/src/restore.ts`: no change (`t` is a free string inside the JSON).

## 6. Phases (each ends with the whole backend suite green)

| # | Phase | Files |
|---|---|---|
| 1 | Test scene: `Scene.obj_axis` (the `_box_hit` axis per pixel where `part == OBJ`, else -1). **No colour, label or part-code change** — the reference images are rendered from these scenes. | `backend/tests/synthetic.py` |
| 2 | `faces.py` + its unit tests | `backend/app/pipeline/faces.py`, `backend/tests/test_faces.py` |
| 3 | `plausible` flag, `group` field, `light_ref` + their tests | `geometry.py`, `scan.py`, `render.py`, `tests/test_intrinsic.py`, `tests/test_api.py` (key-set test) |
| 4 | Save path, selection, compose + API tests | `backend/app/main.py`, `backend/tests/test_api.py` |
| 5 | Frontend + vitest | `api.ts`, `Visualize.tsx`, `RoomView.tsx`, `App.tsx`, `surfaceGroups.ts`, `__tests__/surfaceGroups.test.ts` |
| 6 | Acceptance script, docs. Optional: the editor preview draws the faces (`/api/render` takes `clad` and calls the same `_clad_faces`, so the two cannot drift) | `backend/scripts/clad_acceptance.py`, `CLAUDE.md`, `README.md` |

## 7. Tests

**`tests/test_faces.py` (new).** Scene: a box near the camera with three visible faces, e.g.
`syn.Scene(yaw_deg=30, obj=(-400.0, 500.0, 2400.0, 3000.0, 500.0))`; the helper asserts each
true face holds ≥ 3 % of the box before using it (move the box if not). Truth: `s.obj_axis`,
`s.R`, `s.down`, `s.geometry(stride=4)`.

1. Three faces; each normal within 3° of the truth; each alpha vs its true face IoU ≥ 0.95.
2. Partition: `sum(face.alpha)` equals the selection's alpha within 0.02 everywhere; no pixel > 1.
3. Seam: the boundary between two faces lies within 1 px of the projected true edge.
4. A flat wall selection → `[]`.
5. A plate 50 mm proud of the front (shift the points of a patch) → still three faces, the
   patch belongs to the front.
6. Noise (`s.geometry(stride=4, noise=0.002, smooth=0.01)`) → still three faces.
7. A hole in `valid` inside a face → the hole belongs to that face.
8. Same input twice → identical output.
9. A concave pair (a patch of floor plus the back wall above it) → two faces whose boundary
   matches the truth (not swapped by `farthest`).
10. `usable` rejecting the top → two faces that still sum to the selection.

**`tests/test_api.py`** (pattern: `_scene_room(client, monkeypatch, obj=...)` and the mask
save of `_hand_wall`):

- clad save → 200; N new `kind == "wall"` surfaces with one `group`, labels "Box 1 …",
  `clad == {"group": "box-1", "faces": N}`; `scan.json` round-trips `group`; alpha PNGs exist.
- the box's pixels are tiled though the labels say OBJECT (alpha > 0.95 inside each face).
- clad on a flat wall mask → one surface, `clad.faces == 1`, `reason == "one_plane"`;
  with the geometry file removed → `reason == "no_depth"`.
- `clad` with `kind` floor / countertop → 400.
- clad again with `replaces=<a face id>` → the old faces are gone, the group id is reused, no
  orphan `{id}.png` in `storage/scans/{room}/`.
- a non-clad replace of one face keeps its `group`.
- the wall behind loses the box's pixels.
- `/selection` of a grouped face returns the union of the group.
- grid origin: for both vertical faces, `scan._plane_coords(plane, corner, K)[0]` equals
  `offset_mm[0]` within 2 mm.
- compose with the face ids → 200, and a pixel inside the box differs from the wall-only
  compose (faces are drawn after walls).
- `test_scan_on_upload` (the exact key set of a scan block): add `"group"`.

**`tests/test_intrinsic.py`**: two faces with shading 1.0 and 0.4. Rendered with a shared
`light_ref`, the dark face is ≈ 0.4^(1/2.2) = 0.66 of the lit one (± 0.05); without it ≈ 1.
`light_ref` is part of the lighting cache key.

**Frontend** (`npm run test`): `surfaceGroups.test.ts` — grouping, `targetIds` for a surface,
a group and `"all"`, a target whose group is gone. A fix-mode test of the checkbox's request
body, following the canvas stubs of `canvasEditor.test.tsx` and the fetch recorder of
`sellerConsole.test.tsx`.

## 8. Known bugs and traps (each one is a requirement)

| # | Trap | What to do |
|---|---|---|
| 1 | Each surface's light is normalised to its own median: split faces come out equally bright | `light_ref` (5.3) |
| 2 | `layout._ransac` bands are a fraction of the plane's distance from the camera; an edge-on face has a tiny distance | own RANSAC with an absolute mm band (5.1) |
| 3 | `plane_from_fit` rejects a top less than 250 mm below the camera, and a face steeper than 35° | `plausible=False` (5.4) |
| 4 | Fixtures on a face fit a near-parallel plane (seen: 54 mm proud, 8°) | the 25° rule (5.1) |
| 5 | `farthest=True` is right only on convex edges; on a concave edge it swaps the faces | per-pair convexity limits eligibility (5.1) |
| 6 | Gravity is not stored for a room | `_room_down` (5.2), vanishing-point fallback |
| 7 | MoGe points only agree with MoGe's focal | `K` from `geo.focal_px`, never `room.focal_px`; principal point = image centre |
| 8 | A thin face has no valid quad | `min_edge_px=MIN_EDGE_QUAD_PX`; unusable → not a face |
| 9 | The scan's object cut and the compose's `covered` fill would erase the box | skipped for clad saves and grouped faces |
| 10 | Straightening each face on its own would open or overlap the seams | straighten the selection once at save; none at compose |
| 11 | Compose draws in the frontend's id order within a kind | the `(kind, group)` sort key |
| 12 | `scan._arm_origin` crashes on empty `columns` (existing bug) | do not call it; not fixed here |
| 13 | `Scene`'s default box is 0.7 % of the picture | use a big, near box in the tests |
| 14 | `_scene_room` always passes `counter=`; passing it again raises | build the `Scene` inline as `test_replace_the_only_wall` does when no counter is wanted |
| 15 | `main.py` has an endpoint named `render` | import functions, not the module |
| 16 | `Path.read_text()` is cp1252 here | pass `encoding="utf-8"` |
| 17 | A room link naming a replaced surface id is dropped | existing behaviour; unchanged |

## 9. Verification (the implementer runs all of it; the owner runs none)

From `backend/`:

1. `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_faces.py`
2. `.venv/Scripts/python -m pytest -q -p no:warnings` — everything green; baseline today is
   **412 passed, 8 skipped**; `tests/test_reference.py` must pass **without** re-freezing.
3. `.venv/Scripts/python scripts/freeze_reference.py --check`
4. `.venv/Scripts/python scripts/audit_isolation.py --run` (no new route, must stay clean).
5. `.venv/Scripts/python scripts/clad_acceptance.py --room 112a7c73c4c84b23 --mask
   eb305c2503ff4f1d --marble <id> --out <dir>`: in memory, writes nothing to the scan.
   Expected: 3 faces; angles 85–87°; sizes ≈ 1175×715, 1182×240, 718×219 mm (± 5 %);
   the flush plate inside the front face; the side face darker than the front in the image.

From `frontend/`: `npm run test`, then `npm run build`.

In the real app (restart the server; headless Edge via `playwright-core`, `channel:
"msedge"`, as CLAUDE.md describes): open the room, Fix a surface → Add a missing wall, select
the box, tick the checkbox, save; confirm one "Box 1" chip, tile on three planes, a joint on
the corner, and that unticking gives the old single surface. Compare side by side with the
owner's reference picture: that comparison is a human judgement, so attach the image.

## 10. Docs to update in the same change

- `CLAUDE.md`: `faces.py` in "Architecture in one pass"; the `group` field, the `(kind,
  group)` render order, `light_ref`, and "grouped faces are stored straightened" under
  "Conventions that must not break"; the checkbox and the box chip under "Frontend behaviour";
  `test_faces.py` and `clad_acceptance.py` under "Testing" / "Commands".
- `README.md`: the `clad` field of `POST /api/rooms/{id}/scan/surfaces`, the `group` field
  of a scan surface.

## 11. Out of scope

- The AI lighting pass (gloss, contact shadows): later, on top of this.
- Finding boxes automatically during the scan.
- Curved objects (a round pillar): planes only.
- Storing each face's normal and distance in `scan.json`.

## 12. After the first real stepped room (2026-11-29): what the plan got wrong

Room `5457fad84fce49f0` (a box with a ledge on each side, selected together with the wall
behind) came out messy. Measured causes and what replaced the plan's rule:

| Plan (sections 5 and 8) | What the real room showed | Now |
|---|---|---|
| A candidate within 25 deg of a face is a fixture (trap 4) | Two parallel faces 44 and 156 mm behind the front (a ledge, the wall) were merged into the front and laid out on the wrong plane | `faces._is_step`: a parallel plane is a fixture (surrounded by its face), a bend (no jump) or a **step** (a face of its own) |
| `MIN_FACE_SHARE = 0.03` | A top was 2.6 % of the selection and was dropped | real size (60 x 120 mm, with width), no share |
| free plane fits | a small top came out 14 deg off level, or was not found, with the draw | faces squared to gravity; tops also searched by height (`_level_fit`) |
| `coverage._ownership(farthest=True)`, concave edges keep the labels | inside corners (a ledge's top against the wall) were 3 px stair-steps | `faces._seam_shares`: convex and concave edges both on the planes' line, near that line only |
| `light_ref` = the union of the group | the front was drawn 1.4 x too bright between a dark side and a bright top; the box did not match the wall behind | `main._group_light`: the largest face is the reference, times a bounded gain against the wall behind |
| (not planned) | a glossy tile's mirror image bleached each face; a hairline of photo stayed between the box and the wall | `render_surface(reflect=False)` for faces; `main._close_gaps` |
