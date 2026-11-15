# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Marble Visualizer: shops upload marble slab photos with real sizes; customers pick a
product, upload a room photo and see it laid on the automatically found floor / walls /
countertops in correct perspective and scale; surfaces can be split into parts with
their own tiles, and wrong surfaces fixed in the manual editor (loops, points, clicks).
User-facing docs, setup and API are in README.md – read it first.

## Commands (Windows, run from repo root)
- Backend tests: `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings`
- Compare the two label foldings over real photos:
  `cd backend && .venv/Scripts/python scripts/compare_foldings.py --storage storage`
- One test: `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings tests/test_scan.py::test_name`
  (or `-k keyword`). No linter is configured; `npm run build` (tsc) is the only static check.
- The render path's reference images: `cd backend && .venv/Scripts/python scripts/freeze_reference.py`
  (writes them), `--check` (compares), `--update` (re-freezes after a deliberate change).
- The countertop's diagnosis: `cd backend && .venv/Scripts/python scripts/diagnose_top.py --list-rooms`,
  then `... --room <id> --marble <id> --matrix` (the sharpness, the edge's straightness, the band's
  height and the top/band contrast; the result is in `docs/e1-sharpness.md`).
- Model/behaviour switches are `MARBLE_*` env vars (`SEGMENTER`, `GEOMETRY`, `LABELER`,
  `LABEL_MODEL`, `INTRINSIC`, `WORKTOPS`, `SLAB_EDGE`, `GLOSS`, `SHADING_MODE`, `MIP`,
  `STORAGE`, `SHOP_KEY`, ...); the README lists them all.
- Server: `cd backend && .venv/Scripts/python -m uvicorn app.main:app --port 8000`
  (serves `frontend/dist` at `/`; without `--reload`, restart it after backend edits)
- Frontend type-check + build: `cd frontend && npm run build` (the backend serves the
  new `dist` immediately, no restart needed)
- Frontend tests: `cd frontend && npm run test` (vitest; the maths the browser
  reimplements and its parity with the backend)
- Frontend dev: `cd frontend && npm run dev` (port 5173, proxies `/api` and `/files`)

## Architecture in one pass
`main.py` endpoints → `pipeline/`:
- `segment.py` clicks → bool mask (SAM 2, else flood-fill + GrabCut).
- `depth.py` MoGe-2 once per room in `create_room`, cached as
  `storage/geometry/{room_id}.npz` (points in mm, every `stride`-th pixel). The
  browser shrinks the photo before uploading it (which drops the EXIF block), so
  it sends the photo's first 64 KB along as `exif_head`: the focal length there
  is the room's (`focal_source` "exif"), and both it and the geometry model's
  own estimate are stored (`Room.focal_exif_px`), as is whether the head arrived at all
  (`Room.exif_head_received`) - without that the two cannot be told apart.
- `geometry.py` mask (+ points) → `Plane(quad, width_mm, height_mm, source, focal_px)`.
  Order of trust: `points` (MoGe plane fit) → `vanishing` (`estimate_camera`) → `fallback`.
- `texture.py` slab → periodic `TiledTexture` at `px_per_mm`.
- `intrinsic.py` intrinsic decomposition (compphoto/Intrinsic v2.1) once per room in
  `create_room` (after the scan), linear shading cached as
  `storage/scans/{room_id}/shading.npy`. LICENCE: academic use only, may be patented –
  not cleared for commercial use; `MARBLE_INTRINSIC=off` restores the old shading.
  `render._cached_shading_map` caches each surface's lighting in process (keyed by
  `intrinsic.shading_key`, mask, plane, grout blur), so tile switches skip it.
- `straighten.py` `straighten_alpha` (render time, compose + `/api/render`; `MARBLE_STRAIGHTEN=off`):
  long near-straight stretches of a surface's outline (Douglas-Peucker edges merged while
  they fit one line; not bent one way) are redrawn as one straight edge: snapped to an LSD
  line of the photo when one runs along the whole stretch without the outline straying from
  it (then `SAFE_PX` inside it, sub-pixel placed on the photo's edge), else a robust fit
  that may not tile the scan's objects more than before (`forbid` = `main._not_this_surface`).
  A short straight piece in line with a run across a notch takes its line (`_extend_collinear`:
  only the on-line part, only if the gap is a bite out of the surface, `_is_notch`).
  Consecutive runs meet at sharp corners (a short ragged piece between two runs becomes
  their corner); coverage is exact (4x supersampled fill), only bands around the runs
  change, and small pieces it cuts off are dropped. Stored alphas stay as computed.
- `render.py` inverse-maps each masked pixel through `Plane.homography()`; lights the
  tile with the cached shading (`decomposed_shading_map`) or, without it, the blurred
  photo (`shading_map`). Pixels of the surface the scan calls OBJECT (`covered`: objects the
  user tiled over with "add", grown by their rim / cast shadow) take their lighting from the
  surface around (`_fill_covered`: blur guess + Laplace relaxation on a small grid), so the
  object does not show through; compose and `/api/render` pass the stored labels.
  The texture is sampled **anisotropically** by default (`MARBLE_MIP=aniso`,
  `_sample_aniso`): the blur level comes from the *minor* axis of the pixel's footprint
  (the Jacobian `sample_plane` already computes) and the texture is sampled along the
  major one. The isotropic sampler kept only 47–54 % of the detail a surface seen at
  a grazing angle could show - the far end of a worktop missed the sharpness target
  because of it. It is only used where the surface is actually seen at an angle
  (`ANISO_RATIO_MIN`): a surface square to the camera is sampled the cheap way.
  `render.edge_lighting` adds the light on a slab's edge (its tone, the corner's
  crease or lit corner, the hairline under it, the shadow it casts on the base) -
  all placed from the band's own outline, so they do not move when the tile changes;
  `MARBLE_SLAB_EDGE` (off by default) turns it on.
- `config.py` the `MARBLE_*` switches and the slab edge's constants, read when they
  are asked for (not at import), so a test can set them with `monkeypatch.setenv`.
- `sharpness.py` how sharp the tile is, **against the slab's own texture** resampled
  to the density the surface is rendered at (`measure`): a soft marble must not be
  blamed for being soft. `scripts/diagnose_top.py` runs it over a room (the sharpness
  at near/mid/far, the edge's straightness, the band's height, the top/band
  contrast); the results are in `docs/e1-sharpness.md` and
  `docs/acceptance-countertop.md`.

The contract between estimation and rendering is only the quad + its mm size; the
render path never sees the camera model. Change `render.py` / `texture.py` without
touching geometry, and vice versa.

Room scan (automatic surfaces), run once in `create_room` after MoGe (`main._scan_room`):
- `labels.py` ADE20K semantic model → uint8 codes `OTHER FLOOR WALL CEILING COUNTERTOP
  OBJECT` at full size. How the model's classes become those codes is `folding_rule`
  (`MARBLE_LABEL_FOLDING`): "top1" (default) – every query votes for the code of its best
  class, so the classes it hedges with are dropped; "sum" – every class votes and a
  code's classes are added up. With "sum" the object bucket (a hundred class
  probabilities) always wins and a kitchen counter is never recognised as one.
  `MARBLE_LABEL_MODEL` (checkpoint id) picks the class via
  `labeler_class`: OneFormer Swin-L (default, best on the Scene rooms), Mask2Former
  Swin-L, SegFormer-B5 (fallback if the chosen model fails to load or to label a test image). All return class
  probabilities at 1/4 input res (`_scores`; mask-classification models via
  `semantic_scores` = class prob × mask prob); `code_scores` sums them per code
  (`class_lut`), then `upsampled_argmax` upsamples the 6 code scores in row bands.
- `layout.py` `fit_room_planes` labels + points → `ScanPlane`s (floor, ceiling, walls
  left to right, countertop top + `-edge`); a countertop's **front faces** come from
  the surface's own front edge (`_front_boundary` → `_straight_runs`, one run per arm:
  an L-shaped worktop has perpendicular faces, and one plane for the whole worktop
  matches neither) → one vertical plane per arm (`_edge_planes`); the face is fitted
  to its own points and only kept when the seam it gives is where the surface's own
  boundary is (`EDGE_MAX_OFF_PX`), else the surface's boundary on the top's plane is
  used. The seam (the top's plane ∩ the face's) is where the surface really ends:
  `_seam_row` / `_seam_band` give the slab's thickness below it (`SLAB_BAND_MM`,
  40 mm - a concrete worktop is 100 mm thick and stays concrete), and
  `_front_extent` gives the surface's own rows up to the seam (the depth cuts them
  short - it is unreliable on a surface seen edge-on) and the pixels that spilled
  over it. Those pixels are the plane's `own` mask: they are labelled COUNTERTOP
  (`scan.scan_room`), not gated away, and are the front edge's alpha
  (`coverage.surface_alphas`). A countertop's edge is the *slab* under the top's
  front (the product's `thickness_mm`, 12-100 mm), not the cabinet below it. The
  scan builds the band with `SLAB_BAND_MM` (40 mm) as the fallback; the band the
  customer sees is recomputed at compose time for the product's thickness.
  Counters on the same plane are merged
  into one surface (`_merge_counters`: a worktop the labeller split by a sink is one
  plane, and as two surfaces it would get two tile grids that do not line up); the
  worktops the labeller did not name are **found in the room** (`_worktop_planes`, on
  by default, `MARBLE_WORKTOPS=off`): OneFormer calls a concrete worktop on open
  shelving a "shelf" (mean probability 1.9 against 0.07 for "counter"), so the
  object pixels' heights above the floor are histogrammed and a horizontal plane is
  fitted per peak;
  a candidate must be level, flat (>= 50 % inliers), big (>= 8000 px and >= 1.2 % of
  the picture) and shaped like a band, and the candidates that stack are one unit
  (`_keep_topmost`: the shelf boards under a worktop are dropped - the worktop is the
  higher one). The found pixels are labelled COUNTERTOP (`scan.scan_room`), so the
  object cut keeps them; the worktops the labeller called "cabinet" are promoted
  when `MARBLE_PROMOTE_COUNTERS=on` (`_promote_counter_tops`), which is **off by
  default**: it does not hold up on real kitchens (2026-11-14: where the labeller
  found no counter there is no height to promote at, and where it did, the promoted
  band was the window sill next to the worktop); `absorb_floor_specks` gives
  floor-like OBJECT specks on the floor plane back to the floor; `drop_furniture_walls`
  removes "walls" in front of another wall that rises > 300 mm higher (cabinets labelled
  wall) and wall pieces below the countertop (else 900 mm) apart from the wall's largest
  piece (open shelves under a counter), turning their pixels into OBJECT.
- `objects.py` `refine_objects` redraws OBJECT outlines next to surfaces at full res
  (SAM 2 boxes + GrabCut snap, else GrabCut); a region SAM gets wrong as a whole
  (touching furniture spanning the photo) is prompted per tile along its outline
  (`SamRefiner.refine_tiled`, box + object point + surface point) before GrabCut;
  removal is conservative (edge ring or MoGe-proven pixels only).
- `coverage.py` `surface_alphas`: float alpha per plane; near seams the first-hit plane
  wins (straight, supersampled seams); objects cut out with `SAFETY_PX`, on shell
  surfaces narrowed by edge refine (`refined_object_alpha`: photo-guided, never more
  than the `SAFETY_PX` cut, OBJECT pixels stay 1) plus `remove_slivers` (thin tile / small
  islands next to objects → 0); `MARBLE_EDGE_REFINE=off` disables both. With the room's
  points every scanned surface (not the ceiling) is depth-gated (`depth_gate`): tile only
  where the MoGe point is within max(3 %, plane band) of the plane (0 beyond 4 %), the
  residual interpolated bilinearly from grid points the surface owns; clearly removed
  regions get a GrabCut-snapped outline. Before first-hit ownership a shell plane loses
  the pixels whose point fails its gate but lies on another eligible plane (else a plane
  in front takes them and its gate leaves a hole). Hand-added surfaces (`add_scan_surface`) are
  not gated again at save: the user drew them (only Redraw loops are gated, when made).
- `scan.py` `scan_room` → `RoomScan` of `ScanSurface(id, kind, label, plane, offset_mm,
  alpha, splits, parts)`; `_surfaces` builds quads via `geometry.plane_from_fit` and the installer grid
  origin `offset_mm` (gravity from floor, else ceiling, else the wall corner line).
  A countertop can have more than one front face (`counter-1-edge`, `counter-1-edge2`,
  … - an L-shaped worktop); the compose renders every edge of a top with it, and
  replacing a top by hand drops all of them.
  A front face also keeps the **geometry of its band** (`ScanSurface.edge`: the top's
  plane, the face's plane, the gravity, the arm's columns and the focal), because the
  slab's thickness is the *product's*, not the room's: the band is computed when the
  room is composed (`main._band_alpha` → `slab_edge.band_mask`), not when it was scanned.
  `scan.json` says `scan_version: 2`; the scans made before that (no `edge`) keep the
  band they were made with.
  Cached in `storage/scans/{room_id}/` (`scan.json` written last, `labels.png`, alpha PNGs).
- `training.py` fine-tuning data log (`MARBLE_TRAINING_LOG`, default on): `save_auto`
  copies the saved scan to `storage/training/{room_id}/auto/` once (fixes overwrite the
  scan's own alphas, so this is the only copy of the models' original output);
  `add_scan_surface` calls `log_fix` (user mask + `meta.json`). Never fails a request.
  `scripts/export_training.py` → dataset (`labels_fixed.png`: 255 = ignore);
  `scripts/finetune_labeler.py` trains the label model through the app's own `_load` /
  `_scores` / `code_scores` (ADE20K head kept, loss on the 6 codes), so its output folder
  works as `MARBLE_LABEL_MODEL` as long as its name keeps the family (`labeler_class`).
- `lasso.py` `apply_loop` "Fix a surface" loop edits (`redraw` / `add` / `cut`; `apply_edge`  for the Edge tool, below): GrabCut in the
  loop's box, outside the loop fixed (the selection / not), inside the user's intent as prior
  (redraw: OBJECT labels probably not, unless they fill most of the loop); SAM 2
  (`predict_boxes`, box + spread points) as prior and fixed core, its candidate chosen by
  overlap with the loop minus contact with the loop's line. Objects in add / cut loops
  (`_objects_in_loop`, SAM `predict_points` instances, else label regions): circled whole =
  meant (add takes it whole, cut removes it whole), crossed = drawn over (never added);
  with objects known, cut removes only them (surface beyond `snap_px` of them is kept).
  With the room's points, what a redraw puts in is depth-gated (`gate_by_depth`: the
  selection's plane fitted like the scan's floor, adaptive band, then `coverage.depth_gate`);
  add is never gated (the user's word; MoGe bends at the photo's edges and the gate undid
  real adds). `snap=False` (LoopIn.snap, the "Snap to edges" switch) applies the shape exactly
  as drawn, no model; an exact redraw counts as the user's outline at save like add.
  Loop points within 2 % of the photo's edge are snapped onto it (`snap_to_border`) first.
  Add with snap blocks OBJECT regions the loop only crosses (`crossed`): a strip the labeller
  merged into a big object (wall above a window) cannot be added that way, only with Snap off.
  `apply_edge` (the editor's "Edge" tool, `POST .../segment/edge`, record mode "edge"): a drawn
  straight line, no model; beside the segment only, the side with more selection kept, trimmed
  past the line (6 %), gaps filled up to it where the selection returns within 3 %; at save
  `_edits` treats its fill as added (skips the object cut) and its trim as cut.
  `POST .../segment/loop` stores each result with a `masks/{id}.json` record (`parent`,
  mode, snap, polygon); `add_scan_surface` walks that chain (`_edits`): pixels add loops (and
  exact redraws) put in skip the object cut, and `log_fix` records start / loops / added / cut
  (`start.png`, `edits.json`, `added.png`, `cut.png`; the export labels added pixels as the
  surface).
  `POST .../scan/surfaces/{sid}/selection` turns a scanned surface into the starting selection.
- `partition.py` split lines (x1, y1, x2, y2, image px, extended across the surface) and parts
  keyed by side ('+'/'-' per line; `frontend/src/partition.ts` mirrors it). The
  browser cuts each row into runs where a line crosses it (the part of a pixel
  only changes there) - the side is decided at the run's middle, and a pixel on
  a line is on its '+' side, like the backend's `key_at`. Stored per scan
  surface (`ScanSurface.splits` / `.parts`: key -> marble id or None) via `PUT .../splits`;
  compose (`main._parts`) renders each part with `part_alphas` (anti-aliased, sums to the
  surface alpha) and its tile; unlisted parts take the layer's tile, None = no tile. Fix a
  surface keeps a replaced surface's splits.
- `POST /api/rooms/{id}/compose` renders layers of scan surfaces: per surface
  `straighten_alpha`, then `_parts` (split or whole), each with
  `render_surface(..., alpha, plane, ..., offset_mm, covered=OBJECT labels)`;
  `POST .../scan/surfaces` adds or replaces a hand-made surface (alpha cut by the stored
  labels); `GET /api/rooms/{id}` returns a room with its scan (the room link).
- `slab_edge.py` owns the slab's edge: the seam between a worktop's top and its front
  face (`seam_rows`), the band below it (`band_mask`), the front edge and its straight
  runs (`front_boundary`, `straight_runs`) and the vertical face plane (`vertical_plane`,
  `face_from_boundary`). The scan uses it for the automatic band (the face plane from
  the depth, the band at the scan's thickness); the manual editor (`main._hand_band`)
  uses it for a countertop the customer drew by hand (the face plane from the selection's
  own boundary, the band at the **product's** thickness). Both go through the same
  `band_mask`, so the two paths cannot drift apart. The fitted face is tilted by a few
  degrees, so the seam **slopes in 3D**: the band is measured from the seam *line*, per
  pixel - one height for the whole arm left the band's top edge wandering up to 17 px
  below the seam (the wobbly line along a worktop).

## Conventions that must not break
- Camera frame: x right, y down, z forward, millimetres. `Camera.down` is gravity.
- Quads are `tl, tr, br, bl`, clockwise on screen; plane `u` runs right, `v` runs
  down the quad (towards the camera on floors). `_surface_frame` orients the axes so
  this holds.
- `frontend/src/homography.ts` mirrors `geometry.py` (`rectToQuad`/`quad_homography`,
  `rectangleAspect`/`rectangle_aspect`, `quadIsValid`/`quad_is_valid` incl. the
  `MIN_QUAD_*` constants) and `render.py`'s rotation / `offset_mm` (`offsetMm`) /
  `texture.py`'s staggered offset in `gridSegments`. Change both sides together, or
  the grid preview stops matching the render. Likewise `frontend/src/partition.ts`
  mirrors `partition.py`'s part keys (`keyAt` / `key_at`): stored part tiles are keyed by it.
- Auto quads must pass `quad_is_valid` and stay on screen (`_quad_from_homography`
  shrinks them), because `/api/render` rejects invalid quads with 400.
- Room focal length: `Room.focal_source` is `exif | moge | vanishing | default`;
  only `default` lets vanishing points re-estimate it. MoGe points are only
  consistent with MoGe's own focal, so never mix them with another focal.
- New `Room`/`Marble` columns need a line in `models._migrate` (SQLite has no
  auto-migration; existing dev databases must keep working). A **new table**
  (`SavedTile`) needs nothing: `create_all` makes it - but a column added to it
  later does (the dev databases have that table).
- **A slab's edge belongs to the product, not to the room.** `thickness_mm`,
  `overhang_mm` and `edge_profile` are on `Marble` *and* `SavedTile` (publishing
  copies them); the band of a countertop is computed **when the room is composed**
  (`main._band_alpha`), not when it was scanned, so one room can be shown with a
  20 mm and a 40 mm slab. The scan only keeps the geometry of the seam
  (`ScanSurface.edge`: the top's plane, the face's plane, the gravity, the arm's
  columns and the focal the planes were fitted with). `scan.json` says
  `scan_version: 2`; the scans made before that keep the band they were made with.
  The focal in the edge geometry is the **geometry model's** own, not the room's
  (`Room.focal_px` may be the photo's) - the two must not be mixed.
- The engine is created once, under a lock (`models.engine`): two requests at the
  same time (the shop page loads the catalogue and the tile library at once) would
  otherwise create the tables twice ("table marble already exists").
- Optional ML packages (SAM 2, MoGe, the label models, intrinsic) are imported lazily and
  fail over to the classical path; keep that pattern (`get_segmenter`, `get_estimator`,
  `get_labeler`, `get_decomposer`). No labeller or no MoGe → scan `status: "unavailable"`, manual tools only.
- The scan errs towards objects: an unsure pixel is the object's (a small untiled strip
  is fine, tile on furniture is not).
- Customers never see other customers' tiles: the shop page is only at `/#shop`
  (the customer page has a shop **icon** in the top bar that leads there, but it
  never calls `?all=true`). With `MARBLE_SHOP_KEY` set, `?all=true`, shop uploads,
  deletes and `/api/shop/*` (the tile library and the history) need `X-Shop-Key`
  (`_require_shop`); customer uploads and `?session_id=` stay open. Unset = open (dev).
  A room's link (`#room=<id>`) opens it for anyone with the link (ids are random).
- The shop's own tile library (`SavedTile`, `/api/shop/tiles`, shop key) is the
  shop's own list: it is never in `/api/marbles`, so the customers do not see it.
  Publishing copies the photo into `storage/marbles`, so a saved tile and a
  catalogue product stay independent (deleting one keeps the other).
- A catalogue product can be changed (`PUT /api/marbles/{id}`, shop key): the
  shop's own products only - a customer's upload is shown, not changed. The
  texture cache is cleared after a change (`_texture.cache_clear()`), or the
  render would keep the old tile.
- The shop's history (`Event`, `/api/shop/history`, shop key) is written by
  `_log_event` on every change to a tile (saved, changed, new photo, published,
  forgotten) and to a catalogue product (changed, new photo, deleted). It never
  fails the request it belongs to. The times are UTC (SQLite keeps no time
  zone: `r.at.replace(tzinfo=timezone.utc)` on the way out).
- A chosen photo is taken out of the file input (`e.target.value = ""`): the
  browser would otherwise put it back on a reload, and the preview comes from the
  state anyway. The shop form empties itself after adding (`resetForm`).
- Scan files (`storage/scans/{room_id}/`) are written atomically (temp + `os.replace`,
  `scan.json` last); hold `scan.room_lock(room_id)` around any load-modify-save.
- The render path is guarded by **reference images** (`tests/reference/`, written by
  `scripts/freeze_reference.py`): `tests/test_reference.py` renders the same ray-cast
  scenes and compares them pixel by pixel. A change to `render.py`, `layout.py`,
  `coverage.py` or `scan.py` that alters the output must fail that test - re-freeze it
  (`--update`) only when the change is deliberate, and say so in the commit.
- The behaviour switches and the slab edge's constants live in `pipeline/config.py`, and
  are read when they are asked for (not at import), so a test can set them with
  `monkeypatch.setenv`.
- The sharpness of a surface is measured against **the slab's own texture, resampled to the
  density the surface is rendered at** (`pipeline/sharpness.py`): a soft marble must not be
  blamed for being soft, and a graphic tile must not be credited for being sharp. A ratio
  above 1 means the *lighting* carries more structure than the tile (the old pattern showing
  through) — that is the `residue` column, not sharpness.

## Frontend behaviour worth knowing
- Customer flow: `Catalogue` → `RoomView` (upload, scan, compose, chips, `AdjustPanel`)
  → "Fix a surface" opens `Visualize` with a surface to replace; its result goes back
  through `/scan/surfaces`. Customer tiles (`OwnTileForm`) carry `session.ts`'s id.
  "Fix a surface" replaces the chip-picked surface or the only one of its kind; with
  several and "All" picked it asks which one (or "Add a missing wall" = append).
- Shop flow (`ShopUpload`): one form for four jobs - a new tile (*Add to catalog* /
  *Save to my tiles*), a saved tile being edited, a saved tile being published
  (its details come up first, so the same slab can go out in another size), and a
  product of the catalogue being changed (*Edit* on its card). The library is the
  shop's own list; publishing copies the photo, so the saved tile and the
  catalogue product are independent. The *Section* filter (All / Floor / Wall /
  Countertop) filters both lists; a tile in more than one section is listed under
  each. The *History* panel (the same page) lists what the shop changed on its
  photos. *See it in a room* on a catalogue card links `#tile=<id>`, which the
  App opens in the room view (`restore.ts`'s `tileLink` / `parseTileLink`).
  The form shows the slab's edge (thickness, overhang, edge profile) only when
  the tile is offered for **countertop**; the fields travel with the product and
  with a saved tile, and publishing copies them. The editor's render request
  carries the `surface` it drew, because only a countertop has a slab's face.
- Loop tools draw a freehand Circle or Points (`draft` in Visualize, closed by tapping the
  first point / Finish shape). The editor canvas fits the screen height (no scrolling on
  phones, where its `touch-action: none` would block it).
- Fix mode starts from the scan outline (`/selection`) with the Add tool; each edit pushes a
  history entry (Undo pops it, client-side). Add / cut / edge keep the current quad and size;
  click and redraw adopt the new auto quad. One selection request at a time (`editing` ref):
  each loop edits the previous result's `mask_id`. The Edge tool (`EditTool` "edge", not a
  `LoopMode`) is press-drag-release in CanvasEditor (`onEdge`) → `api.segmentEdge`; Circle /
  Points and Snap apply only to loop tools (`loopTool` in Visualize).
- RoomView's Split mode (`SplitEditor`): the surface alpha from `/files/scans/{room}/{id}.png`,
  tap-tap draws a line, parts tinted/numbered client-side (`partMap`); with a part selected
  the tray sets that part's tile. Adding a line copies each part's tile to both halves
  (`partsAfterAdd`); removing one merges halves, keeping a tile both had, else the main tile
  (`partsAfterRemove`). Lines snap to the surface's u / v direction within 6° (`snapLine`,
  via the quad's homography). Lines are drawn with an end handle each and are draggable (an
  end, or the whole line near it on the surface; a tap without moving still draws / picks):
  the moved line keeps its direction (`keepSense`), else its +/- part keys and their tiles
  would swap; the dropped line shows until the save ends (`dropped`, `busy`). Split Undo /
  Redo (buttons, Ctrl+Z / Ctrl+Y) is a client-side stack of saved `{lines, parts}` per surface
  (`splitHistory`, pushed only after the server took the save, reset on another room /
  surface); one split save at a time (`splitBusy` ref). Drawing stops at `MAX_LINES` (12, the
  backend's `partition.MAX_LINES`). RoomView keeps `#room=<id>&kind=…&layers=<json>` in the address
  bar (`roomLink`); App reopens it on load via `GET /api/rooms/{id}` (`parseRoomLink`).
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
- `test_lasso.py` (loop edits on `Scene`s; fake SAMs: `_BoxSam` box prompts,
  `_InstanceSam` point prompts; `apply_edge` on synthetic masks: trim, fill, side, bands),
  `test_straighten.py` (synthetic wobbly edges, notches, rectangles), `test_partition.py`;
  `test_pipeline.py` pins the texture's joints (a continuous slab has none), which
  the browser's grid preview mirrors;
  `test_layout.py` has the worktops found in the room (a worktop the labeller called
  an object is found; a box at counter height is not; the shelves under a worktop are
  not a second worktop), `test_api.py` the same through the API (the scan of such a
  room has a countertop surface);
  API tests that stub `lasso.apply_loop` must accept its full signature (`geo`, `snap`);
  stubs of `lasso.apply_edge` take `(base, line)`.
- **The render path is guarded by reference images.** `tests/reference/*.png` is
  what the render path produced at the time it was frozen;
  `tests/test_reference.py` renders the same ray-cast scenes
  (`tests/render_cases.py`) and compares them **pixel by pixel**. Any change to
  `render.py`, `layout.py`, `coverage.py` or `scan.py` that moves a pixel fails
  that test. When the change is deliberate, re-freeze with
  `scripts/freeze_reference.py --update` and say so in the commit; the images
  are the record of what the renderer did.
- `test_slab_edge.py` (the slab's edge: the seam's straightness, the band's
  thickness, the light on the band, the corner's crease, the shadow, and a
  countertop drawn by hand), `test_sharpness.py` (the sharpness metric itself:
  1.0 on an unblurred texture, ordered by the blur), `test_product_fields.py`
  (the product's edge fields, their limits, the migration, and the band
  following the product's thickness).
- The split editor's Undo / Redo / line dragging has no unit tests; check it in
  headless Edge (draw, drag an end past the other, Ctrl+Z / Ctrl+Y). The frontend
  has vitest (`frontend/src/__tests__/`) for the maths it reimplements and for the
  shop page's library (`shopUpload.test.tsx`: the requests it makes, nothing else
  is mocked); `backend/scripts/make_parity.py` writes the backend's own answers as
  fixtures (`frontend/src/__fixtures__/parity.json`), so `homography.ts` and `geometry.py`
  (and `partition.ts` and `partition.py`) cannot drift apart unnoticed.
- **The real rooms are the acceptance.** `scripts/diagnose_top.py --room <id>
  --marble <id> --matrix` measures the sharpness (against the slab's own
  texture), the edge's straightness, the band's height and the top/band
  contrast, and writes the images and the numbers to `storage/diag/`. The
  results are in `docs/e1-sharpness.md` (what makes the countertop soft) and
  `docs/acceptance-countertop.md` (the acceptance). The side by side with a
  reference island is a **human** check: the numbers cannot judge it.
- The `/files` mount is created when the app is imported, so in the API tests it
  serves the first test's temporary folder: check the files on disk
  (`storage.root() / "tiles" / ...`), not over HTTP.
- For UI checks there is no committed browser driver; headless Edge via
  `playwright-core` (`channel: "msedge"`) works on this machine. On portrait photos give it a
  tall viewport (or scroll the canvas into view) and wait for `.scan-overlay` to go before
  tapping the canvas; the surface chips are `role="radio"`.

## Gotchas
- Python `Path.read_text()` defaults to cp1252 here; pass `encoding="utf-8"` (the
  README contains non-ASCII characters).
- **`main.py` has an endpoint named `render`** (`POST /api/render`), so the
  `render` *module* cannot be imported under that name: import the functions
  (`from .pipeline.render import edge_lighting, local_scale, render_surface`).
- `backend/storage/` (database, uploads, renders, geometry cache) is gitignored dev
  data; test runs add rooms there.
- First MoGe-2 use downloads ~1.3 GB of weights and takes ~90 s to load; OneFormer
  Swin-L ~0.9 GB, SegFormer-B5 ~340 MB, SAM 2.1 small ~180 MB. Transformers logs a
  "LOAD REPORT" for OneFormer / Mask2Former (Swin `layernorm` MISSING): harmless, the
  segmentation models don't use that final norm (labels match the HF processor's).
- Line detection uses LSD at two scales on purpose: Canny/Hough found nothing on
  evenly lit real rooms (soft wall/ceiling edges).
