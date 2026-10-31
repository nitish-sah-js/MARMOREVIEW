# CLAUDE.md

Marble Visualizer: shops upload marble slab photos with real sizes; customers pick a
product, upload a room photo and see it laid on the automatically found floor / walls /
countertops in correct perspective and scale (manual click editor as the fix-it path).
User-facing docs, setup and API are in README.md – read it first.

## Commands (Windows, run from repo root)
- Backend tests: `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings`
- Server: `cd backend && .venv/Scripts/python -m uvicorn app.main:app --port 8000`
  (serves `frontend/dist` at `/`; without `--reload`, restart it after backend edits)
- Frontend type-check + build: `cd frontend && npm run build` (the backend serves the
  new `dist` immediately, no restart needed)
- Frontend dev: `cd frontend && npm run dev` (port 5173, proxies `/api` and `/files`)

## Architecture in one pass
`main.py` endpoints → `pipeline/`:
- `segment.py` clicks → bool mask (SAM 2, else flood-fill + GrabCut).
- `depth.py` MoGe-2 once per room in `create_room`, cached as
  `storage/geometry/{room_id}.npz` (points in mm, every `stride`-th pixel).
- `geometry.py` mask (+ points) → `Plane(quad, width_mm, height_mm, source, focal_px)`.
  Order of trust: `points` (MoGe plane fit) → `vanishing` (`estimate_camera`) → `fallback`.
- `texture.py` slab → periodic `TiledTexture` at `px_per_mm`.
- `intrinsic.py` intrinsic decomposition (compphoto/Intrinsic v2.1) once per room in
  `create_room` (after the scan), linear shading cached as
  `storage/scans/{room_id}/shading.npy`. LICENCE: academic use only, may be patented –
  not cleared for commercial use; `MARBLE_INTRINSIC=off` restores the old shading.
  `render._cached_shading_map` caches each surface's lighting in process (keyed by
  `intrinsic.shading_key`, mask, plane, grout blur), so tile switches skip it.
- `render.py` inverse-maps each masked pixel through `Plane.homography()`; lights the
  tile with the cached shading (`decomposed_shading_map`) or, without it, the blurred
  photo (`shading_map`).

The contract between estimation and rendering is only the quad + its mm size; the
render path never sees the camera model. Change `render.py` / `texture.py` without
touching geometry, and vice versa.

Room scan (automatic surfaces), run once in `create_room` after MoGe (`main._scan_room`):
- `labels.py` ADE20K semantic model → uint8 codes `OTHER FLOOR WALL CEILING COUNTERTOP
  OBJECT` at full size. `MARBLE_LABEL_MODEL` (checkpoint id) picks the class via
  `labeler_class`: OneFormer Swin-L (default, best on the Scene rooms), Mask2Former
  Swin-L, SegFormer-B5 (fallback if the chosen model fails to load or to label a test image). All return class
  probabilities at 1/4 input res (`_scores`; mask-classification models via
  `semantic_scores` = class prob × mask prob); `code_scores` sums them per code
  (`class_lut`), then `upsampled_argmax` upsamples the 6 code scores in row bands.
- `layout.py` `fit_room_planes` labels + points → `ScanPlane`s (floor, ceiling, walls
  left to right, countertop top + `-edge`); `absorb_floor_specks` gives floor-like
  OBJECT specks on the floor plane back to the floor; `drop_furniture_walls` removes
  "walls" in front of another wall that rises > 300 mm higher (cabinets labelled wall)
  and wall pieces below the countertop (else 900 mm) apart from the wall's largest
  piece (open shelves under a counter), turning their pixels into OBJECT.
- `objects.py` `refine_objects` redraws OBJECT outlines next to surfaces at full res
  (SAM 2 boxes + GrabCut snap, else GrabCut); a region SAM gets wrong as a whole
  (touching furniture spanning the photo) is prompted per tile along its outline
  (`SamRefiner.refine_tiled`, box + object point + surface point) before GrabCut;
  removal is conservative (edge ring or MoGe-proven pixels only).
- `coverage.py` `surface_alphas`: float alpha per plane; near seams the first-hit plane
  wins (straight, supersampled seams); objects cut out with `SAFETY_PX`. With the room's
  points every scanned surface (not the ceiling) is depth-gated (`depth_gate`): tile only
  where the MoGe point is within max(3 %, plane band) of the plane (0 beyond 4 %), the
  residual interpolated bilinearly from grid points the surface owns; clearly removed
  regions get a GrabCut-snapped outline. Before first-hit ownership a shell plane loses
  the pixels whose point fails its gate but lies on another eligible plane (else a plane
  in front takes them and its gate leaves a hole). Hand-added surfaces (`add_scan_surface`) are
  not gated: the user drew them.
- `scan.py` `scan_room` → `RoomScan` of `ScanSurface(id, kind, label, plane, offset_mm,
  alpha)`; `_surfaces` builds quads via `geometry.plane_from_fit` and the installer grid
  origin `offset_mm` (gravity from floor, else ceiling, else the wall corner line).
  Cached in `storage/scans/{room_id}/` (`scan.json` written last, `labels.png`, alpha PNGs).
- `POST /api/rooms/{id}/compose` renders layers of scan surfaces with
  `render_surface(..., alpha, plane, ..., offset_mm)`; `POST .../scan/surfaces` adds or
  replaces a hand-made surface (alpha cut by the stored labels).

## Conventions that must not break
- Camera frame: x right, y down, z forward, millimetres. `Camera.down` is gravity.
- Quads are `tl, tr, br, bl`, clockwise on screen; plane `u` runs right, `v` runs
  down the quad (towards the camera on floors). `_surface_frame` orients the axes so
  this holds.
- `frontend/src/homography.ts` mirrors `geometry.py` (`rectToQuad`/`quad_homography`,
  `rectangleAspect`/`rectangle_aspect`, `quadIsValid`/`quad_is_valid` incl. the
  `MIN_QUAD_*` constants) and `render.py`'s rotation / `offset_mm` (`offsetMm`) /
  `texture.py`'s staggered offset in `gridSegments`. Change both sides together, or
  the grid preview stops matching the render.
- Auto quads must pass `quad_is_valid` and stay on screen (`_quad_from_homography`
  shrinks them), because `/api/render` rejects invalid quads with 400.
- Room focal length: `Room.focal_source` is `exif | moge | vanishing | default`;
  only `default` lets vanishing points re-estimate it. MoGe points are only
  consistent with MoGe's own focal, so never mix them with another focal.
- New `Room`/`Marble` columns need a line in `models._migrate` (SQLite has no
  auto-migration; existing dev databases must keep working).
- Optional ML packages (SAM 2, MoGe, the label models, intrinsic) are imported lazily and
  fail over to the classical path; keep that pattern (`get_segmenter`, `get_estimator`,
  `get_labeler`, `get_decomposer`). No labeller or no MoGe → scan `status: "unavailable"`, manual tools only.
- The scan errs towards objects: an unsure pixel is the object's (a small untiled strip
  is fine, tile on furniture is not).
- Customers never see other customers' tiles: the shop page is only at `/#shop`
  (no tab on the customer page, which never calls `?all=true`). With
  `MARBLE_SHOP_KEY` set, `?all=true`, shop uploads and deletes need `X-Shop-Key`
  (`_require_shop`); customer uploads and `?session_id=` stay open. Unset = open (dev).
- Scan files (`storage/scans/{room_id}/`) are written atomically (temp + `os.replace`,
  `scan.json` last); hold `scan.room_lock(room_id)` around any load-modify-save.

## Frontend behaviour worth knowing
- Customer flow: `Catalogue` → `RoomView` (upload, scan, compose, chips, `AdjustPanel`)
  → "Fix a surface" opens `Visualize` with a surface to replace; its result goes back
  through `/scan/surfaces`. Customer tiles (`OwnTileForm`) carry `session.ts`'s id.
  "Fix a surface" replaces the chip-picked surface or the only one of its kind; with
  several and "All" picked it asks which one (or "Add a missing wall" = append).
- `Visualize.tsx` re-renders 250 ms after any change. It switches to the Result tab
  only on the first render and on look changes (marble, layout, grout, rotation),
  not on quad drags or measuring – otherwise users get pulled out of the editor.
- Scale: the "width of yellow area" field is the single source of truth; the
  measure tool just computes it client-side (`planeDistance`). Typing a width
  clears the measurement.

## Testing
- `tests/synthetic.py`: `make_room()` (older flat scene, matches
  `samples/rooms/synthetic_room.jpg`) and `Scene` (ray-cast room with pitch, roll,
  yaw, focal, camera height, tiled floor + wall, true 3D points, optional cast `shadow`
  with its true `light`). Geometry changes
  should be checked against `Scene` ground truth in `tests/test_geometry.py`.
- API tests force `MARBLE_SEGMENTER=classic`, `MARBLE_GEOMETRY=classic`,
  `MARBLE_LABELER=off` and `MARBLE_INTRINSIC=off` and reset the module singletons, so they never load GPU models;
  scan tests stub `labels.get_labeler` / `depth.get_estimator` with a `Scene`'s true
  labels and points. `objects.refine_objects` takes the refiner as an argument
  (tests pass `ClassicRefiner` or a fake SAM).
- Timing / real-photo check: `backend/scripts/bench_scan.py` against a server on a
  spare port (e.g. 8010, `MARBLE_STORAGE` pointed elsewhere) with its log in a file;
  results under `storage/bench/`. `scripts/make_scenes.py` renders
  `samples/rooms/scene_*.jpg` (synthetic, not real photos).
- For UI checks there is no committed browser driver; headless Edge via
  `playwright-core` (`channel: "msedge"`) works on this machine.

## Gotchas
- Python `Path.read_text()` defaults to cp1252 here; pass `encoding="utf-8"` (the
  README contains non-ASCII characters).
- `backend/storage/` (database, uploads, renders, geometry cache) is gitignored dev
  data; test runs add rooms there.
- First MoGe-2 use downloads ~1.3 GB of weights and takes ~90 s to load; OneFormer
  Swin-L ~0.9 GB, SegFormer-B5 ~340 MB, SAM 2.1 small ~180 MB. Transformers logs a
  "LOAD REPORT" for OneFormer / Mask2Former (Swin `layernorm` MISSING): harmless, the
  segmentation models don't use that final norm (labels match the HF processor's).
- Line detection uses LSD at two scales on purpose: Canny/Hough found nothing on
  evenly lit real rooms (soft wall/ceiling edges).
