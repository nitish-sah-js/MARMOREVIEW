# Automatic Surfaces + Professional Finish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A customer picks a floor tile, wall tile or countertop slab, uploads or takes a
furnished-room photo, and within 10 s sees it installed automatically on the right
surfaces with straight seams and nothing drawn over furniture.

**Architecture:** At upload, a semantic labeller (SegFormer, ADE20K classes) plus the
existing MoGe-2 point map produce a *room scan*: one 3D plane per floor / wall /
ceiling / countertop top / countertop front edge, and one soft alpha mask per surface.
Seams between surfaces come from the planes (each pixel belongs to the plane its ray
hits first), so they are straight lines; object edges come from the labels refined by
an edge-aware (guided) filter, erring towards the object. A new compose endpoint
renders several surfaces into one image with the existing `render_surface`. A new
product-first frontend replaces the click-to-select page as the main customer page;
the old editor stays as "Fix a surface".

**Tech Stack:** FastAPI, SQLModel/SQLite, OpenCV, numpy, `transformers` SegFormer,
MoGe-2 (existing), React 18 + Vite + TypeScript.

**Spec:** `docs/superpowers/specs/2026-10-27-auto-surfaces-design.md`

## Global Constraints
- First result under 10 s from the server receiving the photo, on a warm GPU server.
- Anti-goals: no tile over furniture, rugs, wall-hung items or things on the counter;
  no jagged edges. When unsure, a pixel goes to the object, not the surface.
- Rugs stay on top of floor tiles (label `rug` is an object).
- Customer tiles: visible to that customer's browser session and the shop only; never in
  other customers' catalogue; not remembered across visits (`sessionStorage`).
- Own-tile size presets: 300×600, 600×600, 600×1200, 800×800, or custom mm; floor or wall.
- Standalone website; no auth; no paint; no ceiling products.
- Keep every `CLAUDE.md` convention: camera frame x right / y down / z forward in mm;
  quads `tl,tr,br,bl` clockwise; `homography.ts` mirrors `geometry.py`/`render.py`
  (including the new `offset_mm`); new columns get a `models._migrate` line; ML models
  imported lazily with a fallback (`get_labeler` like `get_estimator`); API tests never
  load GPU models.
- Room photos: the server already caps at `MAX_ROOM_SIDE = 1600`; the browser
  downscales to the same 1600 px long side before upload (the spec's "~2000 px" is
  superseded by the existing server cap).

## Review Focus
1. **Labeller misses part of a surface or labels a sofa as floor** → nothing may be
   drawn on object pixels; a missed strip stays untiled. Pinned in Task 4
   (`test_no_alpha_on_objects`, `test_rug_stays_on_top`).
2. **Only one wall visible, or no floor visible** → scan still succeeds with what it
   has; the UI says plainly which surface is missing and offers "Select it by hand".
   Pinned in Task 3 (`test_single_wall_room`) and Task 8 (missing-surface message).
3. **MoGe or the labeller not installed / no GPU** → `scan.status == "unavailable"`,
   customer is sent to the manual tools, nothing crashes. Pinned in Task 5
   (`test_scan_unavailable_without_labeler`).
4. **Portrait phone photos with EXIF rotation and 12 MP size** → downscaled in the
   browser, uploaded rotated correctly, scan works. Pinned in Task 7
   (`downscaleImage` uses `createImageBitmap(file, {imageOrientation: "from-image"})`)
   and Task 10's end-to-end run with a portrait photo.
5. **Switching tile repeatedly while a compose is in flight** → the shown result is
   always the latest request's. Pinned in Task 8 (request counter, stale responses
   dropped).

---

### Task 0: Environment and baseline

**Files:** none in the product.

- [ ] **Step 1: Rebuild `backend/.venv`** (it was partly deleted), using the README "Run
  (development)" commands, including torch cu124, transformers, huggingface_hub, SAM 2
  and MoGe.
- [ ] **Step 2: Run the suite.** Run: `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings`. Expected: 26 passed.
- [ ] **Step 3: Branch and baseline commit** (only with the user's OK; everything is
  untracked on `master` today): `git checkout -b feat/auto-surfaces`, then `git add -A`
  and `git commit -m "chore: baseline marble visualizer + auto-surfaces spec/plan"`.

### Task 1: Products with allowed surfaces and customer uploads

**Files:**
- Modify: `backend/app/models.py` (Marble columns, `_migrate`)
- Modify: `backend/app/main.py` (`create_marble`, `list_marbles`, `_marble_out`)
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Produces: `Marble.surfaces: str` (comma list from `floor|wall|countertop`, default
  `"floor,wall,countertop"`), `Marble.source: str` (`shop|customer`, default `shop`),
  `Marble.session_id: str | None`.
- `POST /api/marbles` adds form fields `surfaces` (comma list, non-empty subset, else
  400), `source` (default `shop`), `session_id` (required when `source=customer`, else 400).
- `GET /api/marbles?session_id=<id>` → shop products + customer products of that
  session. `GET /api/marbles?all=true` → everything (shop tab).
- JSON adds `"surfaces": list[str]`, `"source": str`.

- [ ] **Step 1: Write failing tests** `test_marble_surfaces_and_sources`:
  create shop marble with `surfaces="floor"`, customer marble with `session_id="s1"`,
  another customer marble with `session_id="s2"`;
  assert `GET ?session_id=s1` ids == {shop, s1-customer}; `GET ?all=true` has 3;
  shop marble JSON `surfaces == ["floor"]`, `source == "shop"`; `surfaces="roof"` → 400;
  customer without `session_id` → 400. Plus `test_migrate_adds_marble_columns`: create a
  SQLite file with the old `marble` table schema, call `models.engine()`, assert the three
  columns exist and the old row reads `surfaces == "floor,wall,countertop"`.
- [ ] **Step 2: Run** `pytest tests/test_api.py -k "surfaces or migrate" -q` → FAIL.
- [ ] **Step 3: Implement** the columns, `_migrate` lines (`ALTER TABLE marble ADD COLUMN ...`
  with defaults), validation and filtering. Plain `GET /api/marbles` (no params) keeps
  returning shop products only.
- [ ] **Step 4: Run** the whole suite → PASS.
- [ ] **Step 5: Commit** `feat: product surfaces and customer uploads`.

### Task 2: Semantic labeller

**Files:**
- Create: `backend/app/pipeline/labels.py`
- Test: `backend/tests/test_labels.py`

**Interfaces:**
- Produces constants `OTHER=0, FLOOR=1, WALL=2, CEILING=3, COUNTERTOP=4, OBJECT=5`.
- `class_lut(id2label: dict[int, str]) -> np.ndarray` (uint8, one entry per model class).
  Match on the first name before `;` or `,`, lower-cased: `floor`→FLOOR, `wall`→WALL,
  `ceiling`→CEILING, `countertop`/`counter`/`kitchen island`→COUNTERTOP,
  `sky`/`building`→OTHER, everything else (incl. `rug`, `windowpane`, `door`,
  `painting`, `mirror`, `sink`, `stove`) → OBJECT.
- `class SegformerLabeler: name = "segformer"; label(image_bgr) -> np.ndarray` (uint8,
  image size). Model id from env `MARBLE_LABEL_MODEL`, default
  `nvidia/segformer-b5-finetuned-ade-640-640`. Run at 640 px short side, upsample
  *logits* bilinearly to full size before argmax (smoother boundaries), fp16 on CUDA.
- `get_labeler() -> SegformerLabeler | None`; `MARBLE_LABELER=off` → None; module
  globals `_labeler`, `_failed`, lock – same pattern as `depth.get_estimator`.

- [ ] **Step 1: Failing tests:** `test_class_lut_maps_names` with a fake id2label
  `{0:"wall",3:"floor",5:"ceiling",28:"rug",70:"countertop",2:"sky",73:"kitchen island",14:"door;double;door"}`
  → expected codes; `test_labeler_off` (`MARBLE_LABELER=off` → `get_labeler() is None`).
- [ ] **Step 2: Run** `pytest tests/test_labels.py -q` → FAIL.
- [ ] **Step 3: Implement** `labels.py`.
- [ ] **Step 4: Run** → PASS. Then a manual smoke check (GPU, not a test):
  `.venv/Scripts/python -c "..."` labelling `samples/rooms/synthetic_room.jpg`, print class
  counts and time; expect floor + wall present, < 0.5 s warm.
- [ ] **Step 5: Commit** `feat: semantic room labeller`.

### Task 3: Room planes from labels + MoGe points

**Files:**
- Create: `backend/app/pipeline/layout.py`
- Modify: `backend/app/pipeline/geometry.py` (extract `plane_from_fit` out of
  `plane_from_points`; behaviour of `plane_from_points` unchanged)
- Modify: `backend/tests/synthetic.py` (extend `Scene`)
- Test: `backend/tests/test_layout.py`

**Interfaces:**
- Consumes: `geometry.fit_plane`, `depth.RoomGeometry`, label codes from Task 2.
- Produces:
  ```python
  @dataclass
  class ScanPlane:
      id: str            # "floor", "ceiling", "wall-1".., "counter-1", "counter-1-edge"
      kind: str          # floor | wall | ceiling | countertop | counter_edge
      normal: np.ndarray # (3,) unit, camera frame; points = {X : normal @ X == distance}
      distance: float    # mm, > 0
      support: np.ndarray  # (h, w) bool: label pixels assigned to this plane
  def fit_room_planes(labels: np.ndarray, geo: RoomGeometry) -> list[ScanPlane]
  ```
  `geometry.plane_from_fit(image_bgr, mask, surface, f, normal, distance) -> Plane | None`
  (the sanity checks of `plane_from_points`, `surface` in `floor|wall|countertop`;
  counter edges use `"wall"`).
- Rules (values pinned): walls by sequential RANSAC on WALL points, vertical within
  10° of the floor plane when a floor exists (else `|n_y| < sin 35°`), at most 4 walls,
  each with ≥ max(200 points, 5 % of wall points); planes within 8° and 150 mm merge;
  walls numbered left to right by mean image x of `support`. Countertop top: normal
  within 10° of the floor normal and 600–1200 mm above the floor (when a floor exists);
  edge: vertical plane fitted to the remaining COUNTERTOP points of that counter.
  A class with too few valid points yields no plane (never a guessed one).

- [ ] **Step 1: Extend `Scene`** with optional `side_wall_x: float | None` (a left wall
  at room-frame x = side_wall_x), `ceiling_y: float | None`, `counter: tuple | None`
  (axis-aligned box x0,x1,z0,z1,top_y in the room frame) and `obj: tuple | None`
  (a box standing on the floor, labelled OBJECT, to stand in for furniture) and
  `rug: tuple | None` (a flat rectangle on the floor labelled OBJECT, same height as the
  floor). Add `scene.labels` (uint8 codes) and `scene.geometry(stride=4) -> RoomGeometry`.
  Existing `Scene` tests must still pass with the defaults.
- [ ] **Step 2: Failing tests** in `test_layout.py`:
  `test_two_walls_and_floor` (Scene with side wall, yaw 30°): ids
  `{"floor","wall-1","wall-2"}`, wall-1 is the left wall, each normal within 3° and
  distance within 2 % of truth;
  `test_single_wall_room`: default Scene → `{"floor","wall-1"}`;
  `test_countertop_top_and_edge`: Scene with counter → `counter-1` normal within 3° of
  `down`, height above floor within 3 %; `counter-1-edge` vertical within 5°;
  `test_ceiling_found` when `ceiling_y` is set;
  `test_plane_from_points_unchanged`: existing geometry tests still pass (run the file).
- [ ] **Step 3: Run** `pytest tests/test_layout.py tests/test_geometry.py -q` → new tests FAIL.
- [ ] **Step 4: Implement** `layout.py` and `plane_from_fit`.
- [ ] **Step 5: Run** → PASS.
- [ ] **Step 6: Commit** `feat: fit room planes from labels and points`.

### Task 4: Surface alpha masks (straight seams, conservative object edges)

**Files:**
- Create: `backend/app/pipeline/coverage.py`
- Test: `backend/tests/test_coverage.py`

**Interfaces:**
- Consumes: `ScanPlane`, `geometry.intrinsics`, label codes.
- Produces:
  ```python
  SEAM_BAND_PX = 24   # near a seam the planes decide; elsewhere the labels decide
  SAFETY_PX = 2       # surfaces shrink this far away from objects
  def guided_filter(guide: np.ndarray, src: np.ndarray, radius: int = 4, eps: float = 1e-3) -> np.ndarray
  def object_alpha(image_bgr, labels, object_codes: set[int]) -> np.ndarray  # float32 0..1
  def surface_alphas(image_bgr, labels, planes: list[ScanPlane], f: float) -> dict[str, np.ndarray]
  ```
- Rules:
  - Shell surfaces (floor, walls, ceiling): a pixel belongs to the plane whose ray hit
    is nearest (positive depth), among shell planes whose kind's label occurs within
    `SEAM_BAND_PX` of the pixel. Seam pixels are anti-aliased by 4×4 supersampling of
    the ownership (only where neighbours disagree is fine).
  - Countertop top vs edge: among the counter's two planes, the *farthest* positive hit
    (entry into a convex box); the counter's outer outline is the COUNTERTOP label.
  - Final alpha = ownership × (1 − object alpha). For shell surfaces the objects are
    OBJECT and COUNTERTOP; for counters, OBJECT. Object alpha = guided-filtered label
    mask, then dilated by `SAFETY_PX` and clipped so any pixel labelled object has alpha 1.
  - The ceiling gets an alpha too (it only cuts walls; never rendered).

- [ ] **Step 1: Failing tests** (all on Scene ground truth labels/planes):
  `test_wall_seam_is_straight`: pixels with 0.05 < alpha(wall-1) < 0.95 along the
  wall/wall seam fit a line with RMS residual < 0.5 px, and at least one exists per
  image row the seam crosses;
  `test_no_alpha_on_objects`: max of every surface alpha over the OBJECT pixels == 0;
  `test_rug_stays_on_top`: floor alpha over rug pixels == 0;
  `test_alphas_partition`: sum of shell alphas ≤ 1 + 1e-6 everywhere;
  `test_noisy_labels_dont_bend_seam`: dilate WALL labels 15 px into the floor; the
  wall/floor seam still fits a line with RMS < 0.5 px.
- [ ] **Step 2: Run** `pytest tests/test_coverage.py -q` → FAIL.
- [ ] **Step 3: Implement** `coverage.py`.
- [ ] **Step 4: Run** → PASS; also time `surface_alphas` on a 1600×1200 Scene; must be
  < 1.0 s on CPU (print it in the test output via `-s`, and assert < 2.0 s to leave
  headroom on slow CI).
- [ ] **Step 5: Commit** `feat: surface alphas with plane seams and safe object edges`.

### Task 5: Room scan at upload

**Files:**
- Create: `backend/app/pipeline/scan.py`
- Modify: `backend/app/main.py` (`create_room`, new `GET /api/rooms/{id}/scan`)
- Modify: `backend/app/pipeline/render.py` (`sample_plane` / `render_surface` take
  `offset_mm`), `frontend/src/homography.ts` (`GridSpec.offsetMm`, same maths)
- Test: `backend/tests/test_scan.py`, `backend/tests/test_api.py`

**Interfaces:**
- Consumes: Tasks 2–4, `geometry.plane_from_fit`.
- Produces:
  ```python
  @dataclass
  class ScanSurface:
      id: str; kind: str; label: str          # "Floor", "Wall 1", "Countertop 1"
      plane: geometry.Plane                     # quad + mm size, as today
      offset_mm: tuple[float, float]            # plane coords of the tile-grid origin
      alpha: np.ndarray                         # float32 (h, w)
  @dataclass
  class RoomScan:
      status: str                               # "ok" | "unavailable"
      surfaces: list[ScanSurface]
  def scan_room(image_bgr, labels, geo, focal_px) -> RoomScan
  def save_scan(room_id, scan) / load_scan(room_id) -> RoomScan | None
  ```
  Stored under `storage/scans/{room_id}/`: `scan.json` + one `{surface_id}.png` (alpha
  ×255). Ceiling and counter edges are kept for rendering cuts; counter edges are
  rendered together with their counter (same id prefix) and not listed as their own chip.
- Grid origin (installer layout): walls – u at the wall's left end (its seam with the
  wall to its left, else the leftmost visible wall pixel), v at the floor line; floor –
  `e_u` parallel to the base line of the largest wall (pass that direction as
  `grid_dir` to `_surface_frame`), origin on that base line; countertop – along the
  front edge line. `render.sample_plane(..., offset_mm=(du, dv))` subtracts the offset
  before rotation; default `(0, 0)` keeps old renders identical.
- `POST /api/rooms` response adds `"scan": {"status", "surfaces": [{id, kind, label, quad,
  width_mm, height_mm, offset_mm}]}`. `GET /api/rooms/{id}/scan` returns the same block.
  Scan runs in the threadpool after MoGe; if labeller or geometry is missing:
  `status: "unavailable"`, `surfaces: []`. Log the time of each stage.

- [ ] **Step 1: Failing tests:** `test_scan_room_scene` (Scene with side wall + counter
  + object; scan surfaces ids include `floor, wall-1, wall-2, counter-1`, each quad
  passes `quad_is_valid`, labels are `"Wall 1"` etc.);
  `test_offset_puts_joint_on_corner`: rendering wall-1 with a plain tile texture, the
  grout column nearest the wall/wall seam is within 1 px of the seam;
  `test_render_offset_default_unchanged`: `render_surface` with `offset_mm=(0,0)`
  equals the pre-change output on the synthetic room (byte-equal);
  API `test_scan_on_upload` (monkeypatch `labels.get_labeler` and
  `depth.get_estimator` with stubs returning Scene labels/geometry) → `scan.status == "ok"`,
  GET scan equals the upload's block; `test_scan_unavailable_without_labeler` →
  `status == "unavailable"` and the old segment/render flow still works.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `scan.py`, the offset in `render.py`, the endpoint changes,
  and `offsetMm` in `homography.ts` `gridSegments` (same subtraction before rotation).
- [ ] **Step 4: Run** backend suite → PASS; `cd frontend && npm run build` → OK.
- [ ] **Step 5: Commit** `feat: automatic room scan on upload`.

### Task 6: Multi-surface compose endpoint and manual fixes

**Files:**
- Modify: `backend/app/main.py`, `backend/app/pipeline/render.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- `render_surface(room_bgr, mask, ...)`: `mask` may be float alpha 0..1 (used as is,
  no extra blur) or bool (old behaviour: 0.8 px blur).
- `POST /api/rooms/{id}/compose` body:
  ```json
  {"layers": [{"surface_ids": ["wall-1","wall-2"], "marble_id": "...", "layout": "straight",
               "grout_mm": 2, "grout_color": "#d8d4cc", "rotation_deg": 0}]}
  ```
  1–3 layers; each surface rendered with its own plane, offset and alpha onto the same
  image, in order floor → walls → countertops. Unknown surface id → 400; room without
  an ok scan → 409 "this room has no automatic scan". Product not allowed on that
  surface kind (Task 1 `surfaces`) → 400. Returns `{"image_url"}`.
- `POST /api/rooms/{id}/scan/surfaces` (from "Fix a surface"): body
  `{kind, mask_id, quad, quad_width_mm, quad_height_mm?, replaces?: str}` → adds a surface
  (`id` = next free `wall-N`/`counter-N`, or the replaced id) whose alpha is the mask
  blurred 0.8 px × (1 − object alpha); persisted in the scan. Returns the scan block.

- [ ] **Step 1: Failing tests:** `test_compose_two_layers` (floor + all walls on the
  Scene room via stubs): result differs from the photo on floor and wall pixels and is
  *byte-equal* to the photo on OBJECT pixels; `test_compose_unknown_surface_400`;
  `test_compose_wrong_kind_400` (floor-only product on a wall);
  `test_compose_without_scan_409`; `test_manual_surface_joins_scan` (segment a wall
  by clicks, POST it, scan lists a new wall, compose with it works).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** suite → PASS. Log compose time per layer.
- [ ] **Step 5: Commit** `feat: compose several surfaces in one render`.

### Task 7: Frontend – catalogue and own tile

**Files:**
- Modify: `frontend/src/api.ts` (types `Marble.surfaces/source`, `Scan`, `ScanSurface`,
  `ComposeLayer`; `listMarbles(sessionId)`, `listAllMarbles()`, `compose`, `getScan`,
  `addSurface`; `createRoom` returns `scan`)
- Create: `frontend/src/session.ts` (`sessionId(): string`, random id in
  `sessionStorage` key `mv-session`, wrapped in try/catch with an in-memory fallback)
- Create: `frontend/src/image.ts` (`downscaleImage(file: File, maxSide = 1600): Promise<Blob>`,
  JPEG 0.9, EXIF orientation applied via `createImageBitmap(file, {imageOrientation: "from-image"})`)
- Create: `frontend/src/pages/Catalogue.tsx`, `frontend/src/components/OwnTileForm.tsx`
- Modify: `frontend/src/App.tsx` (tabs: "See it in your room" (Catalogue, default) and
  "Shop"), `frontend/src/pages/ShopUpload.tsx` (surface checkboxes; list all products,
  customer ones with a "Customer upload" badge), `frontend/src/styles.css`

**Interfaces:**
- `Catalogue` props: `{ products: Marble[]; onPick(p: Marble, kind: Kind): void; onOwnTile(): void }`,
  `type Kind = "floor" | "wall" | "countertop"`; tabs "Floor tiles / Wall tiles /
  Countertops" filter by `surfaces`; each card has "See it in my room".
- `OwnTileForm`: photo, preset buttons 300×600 / 600×600 / 600×1200 / 800×800 + custom
  width/height mm, floor or wall; submits with `source=customer`, `session_id=sessionId()`.

- [ ] **Step 1:** Implement; phone-first layout (single column under 600 px, cards two
  per row; 16 px side gutter; no horizontal scroll).
- [ ] **Step 2: Run** `cd frontend && npm run build` → no type errors.
- [ ] **Step 3: Check in headless Edge** (playwright-core, `channel: "msedge"`, viewports
  390×844 and 1400×900): tabs filter, own tile appears only for its session (second
  browser context does not see it), Shop tab shows it with the badge. Screenshot both
  viewports and look at them.
- [ ] **Step 4: Commit** `feat: product-first catalogue and own tile`.

### Task 8: Frontend – room result screen

**Files:**
- Create: `frontend/src/pages/RoomView.tsx`, `frontend/src/components/SurfaceChips.tsx`,
  `frontend/src/components/AdjustPanel.tsx`
- Modify: `frontend/src/App.tsx`, `frontend/src/styles.css`

**Interfaces:**
- `RoomView` props: `{ products: Marble[]; initial: { product: Marble; kind: Kind }; onFix(room: Room, surface?: ScanSurface): void }`.
- State: `layers: Partial<Record<Kind, { product: Marble; look: Look; target: "all" | string }>>`
  where `Look = { layout, grout_mm, grout_color, rotation_deg }`; countertop default
  layout `continuous`, others `straight`.
- Flow: "Take a photo" (`<input type=file accept="image/*" capture="environment">`) and
  "Upload a photo" → `downscaleImage` → `createRoom` → "Scanning your room…" →
  compose → `BeforeAfter`. Chips: walls "All walls / Wall 1…", countertops "All
  countertops / Countertop 1…", floor none. Category tabs + product tray (filtered by
  kind) switch without re-upload; picking another kind adds a layer, an "×" removes it.
  Adjust panel (collapsed) holds pattern/direction/joint/colour. Download link.
  Compose 250 ms after the last change; a request counter drops stale responses.
- Messages (exact copy): no surface of the chosen kind → "We couldn't find a
  {floor|wall|countertop} in this photo." + button "Select it by hand";
  `scan.status === "unavailable"` → "Automatic placement isn't available right now." +
  "Select it by hand".

- [ ] **Step 1:** Implement.
- [ ] **Step 2: Run** `npm run build` → OK.
- [ ] **Step 3: Headless Edge script** (390×844 and 1400×900) with stubbed-free real
  backend on the synthetic room: pick a floor tile → result shown; add a wall tile →
  both layers in one compose request; switch tile 5 times quickly → final image matches
  last request; remove wall layer; missing-surface message on a photo with no wall
  labels (monkeypatched backend not needed – use a floor-only crop). Look at screenshots.
- [ ] **Step 4: Commit** `feat: automatic room result screen`.

### Task 9: "Fix a surface" through the existing editor

**Files:**
- Modify: `frontend/src/pages/Visualize.tsx` (optional props `room?: Room`,
  `kind?: Kind`, `replaces?: string`, `onDone?(scan: Scan): void`; with `room` given it
  skips the upload step and shows "Use this surface" which calls `api.addSurface`)
- Modify: `frontend/src/App.tsx` (route RoomView `onFix` → Visualize → back to RoomView
  with the updated scan)

- [ ] **Step 1:** Implement; the stand-alone Visualize behaviour (no props) is unchanged.
- [ ] **Step 2: Run** `npm run build` and the old `pw/product.js` check (adapted to the
  new tab names) → all its checks pass.
- [ ] **Step 3: Headless Edge:** from RoomView, "Fix a surface" → click a wall → "Use
  this surface" → back on result with the new wall chip, compose includes it.
- [ ] **Step 4: Commit** `feat: fix a surface by hand from the result screen`.

### Task 10: Real-photo check, speed, docs

**Files:**
- Create: `samples/rooms/furnished/` (5–10 furnished room photos, phone and camera,
  incl. one portrait, one kitchen with countertop; licence-free or the shop's own –
  ask the user for photos if none are available)
- Create: `backend/scripts/bench_scan.py` (uploads each photo through the API with
  real models, prints per-stage times and first-compose time, writes results under
  `storage/bench/`)
- Modify: `README.md`, `CLAUDE.md`

- [ ] **Step 1: Run** `bench_scan.py` on a warm server. Expected: upload → first compose
  < 10 s for every photo; tile switch < 3 s. If over budget, profile the stages and fix
  the slowest first (e.g. compose at the scan's resolution, GPU sampling) before going on.
- [ ] **Step 2: Look at every result** against the anti-goals: no tile on furniture,
  rugs, wall-hung items or counter clutter; straight seams; joints meeting corners. Write
  a short table (photo, problems, fix) in the PR description; fix what can be fixed
  (thresholds, `SAFETY_PX`) and re-run.
- [ ] **Step 3: Update** README (new flow, scan, compose API, env `MARBLE_LABELER`,
  `MARBLE_LABEL_MODEL`, model download size) and CLAUDE.md (scan architecture,
  `offset_mm` mirroring, "API tests stub labeller and estimator").
- [ ] **Step 4: Run** backend suite + `npm run build` → green.
- [ ] **Step 5: Commit** `docs: automatic surfaces` and ask the user before pushing or
  opening a PR.
