# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Marble Visualizer: every seller has an account with its own catalogue (nobody else
sees it; the admin sees every seller's, and what they upload trains the model). The
sellers and the admin are the only users: the customer stands beside the seller and
has no account, no session and no data. A seller uploads a room photo and sees a tile laid on
the automatically found floor / walls / countertops in correct perspective and scale;
surfaces can be split into parts with their own tiles, and wrong surfaces fixed in
the manual editor (loops, points, clicks).
User-facing docs, setup and API are in README.md – read it first.
Where things are and where new code goes is one page: `docs/PROJECT.md` (the folder map,
the layers, the error / state / naming rules, the gates).

## Commands (Windows, run from repo root)
- Backend tests: `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings`
  (the tests that use the database need `MARBLE_TEST_DATABASE_URL`, a Postgres
  database they may fill and empty; the rest need no Postgres).
- The database is Postgres, named by `MARBLE_DATABASE_URL` in `.env.local`: the server
  does not start without it. A change to a table is a revision:
  `cd backend && .venv/Scripts/alembic revision --autogenerate --rev-id <next> -m "what changed"`
  (writes `migrations/versions/<next>_what_changed.py`; read it; the app applies it
  when it next starts).
- The admin account (the one that sees every seller's catalogue):
  `cd backend && .venv/Scripts/python scripts/create_admin.py`
  (the email and the password come from `.env.local`, or from `--email` /
  `--password` / `MARBLE_ADMIN_PASSWORD` / `--prompt`).
- The isolation audit (walks the API as one seller with another seller's ids):
  `cd backend && .venv/Scripts/python scripts/audit_isolation.py --run` (its own server,
  in a schema of its own in the database, dropped at the end)
- Give the old rooms' large files back to the disk (depth points, lighting map, every render
  but the last; made again when the room is opened; a preset is never touched):
  `cd backend && .venv/Scripts/python scripts/slim_rooms.py --days 30` (a dry run) / `--run`.
- Online from this PC (README, "Keeping it online from this PC"): `backend/scripts/install_tasks.ps1`
  (administrator; `-Remove`) makes two scheduled tasks: `scripts/serve.ps1` (uvicorn on
  127.0.0.1:8000 behind a Cloudflare tunnel, started again when it stops; `backend/serve.log`)
  and the nightly `scripts/backup.py` (a `pg_dump`, checked and the newest 14 kept, and the files
  that cannot be made again, to `MARBLE_BACKUP_DIR`; nothing is deleted from the copy).
- A GPU worker: `cd backend && .venv/Scripts/python -m app.worker` (`MARBLE_SERVER`, `MARBLE_WORKER_KEY`;
  the app with `MARBLE_GPU=workers`); README, "Scanning on other PCs".
- The sellers' training corpus as a dataset: `cd backend &&
  .venv/Scripts/python scripts/export_seller_dataset.py`
- Compare the two label foldings over real photos:
  `cd backend && .venv/Scripts/python scripts/compare_foldings.py --storage storage`
- One test: `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings tests/test_scan.py::test_name`
  (or `-k keyword`). No linter is configured; `npm run build` (tsc) is the only static check.
- Scan the existing rooms again with today's scan (`scan.SCAN_VERSION`; from the photo,
  with the label model's classes; rooms the customer worked on are left alone):
  `cd backend && .venv/Scripts/python scripts/rescan_rooms.py` (a dry run) / `--run`.
- The countertop on real rooms, before/after and every slab setting, as images and numbers:
  `cd backend && .venv/Scripts/python scripts/countertop_acceptance.py --marble <id> --rooms <ids> --out <dir>`.
- The rim around objects in the room view, off and on, on real rooms (through `api.compose.compose`, no
  model; the number is the old surface left in the ring, the crops `<room>-<n>-off/on.png` are the
  acceptance; each render it makes is deleted again): `cd backend && .venv/Scripts/python
  scripts/band_acceptance.py --rooms <ids> --marble <wall product id> [--floor-marble <id>] --out <dir>`.
- A clad object on a real room (its faces, sizes, angles, and the render as one surface vs every side;
  in memory, nothing written): `cd backend && .venv/Scripts/python scripts/clad_acceptance.py --room <id>
  --mask <mask id> --marble <id> --out <dir>`.
- The real-room benchmark, the judge of a fine-tune, a model swap or a threshold:
  `cd backend && .venv/Scripts/python scripts/benchmark.py --list` / `--add <room>` (a room whose
  every surface a person corrected; the admin's "This room is correct" button in RoomView does the
  same: `BenchmarkButton` -> `/api/admin/benchmark/{room_id}`, `app/benchmark.py`, which also says
  when the room was fixed again after it was saved) / `--run` / `--compare A.json B.json`. It scans in memory and
  charges each wrong pixel to the label model's own output (`codes`, before the scan relabels
  anything) or to the steps after it. Do not judge that split from `training/*/auto/labels.png`:
  it is the scan's label map *after* its own relabelling, and the fixes before scan version 3 have
  no `classes.png` to recover the model's own output from. The edge measures (outline at 1/2/3 px,
  seam / gap / climb, halo / rim / object eroded) are given on the scan's alphas *and* on the drawn
  ones (`services/drawing.py`'s `drawn_outlines`, which `api/compose.py` draws with: change one,
  you change both), and over all edges *and* over the edges a person drew
  (`app/benchmark.person_drawn`, from `training/{room}/fixes/*`; a kept edge is the old scan's
  own outline). `--split holdout|tuning` reads `scripts/benchmark_holdout.json` (never tune on
  its 12 rooms; `export_training.py --exclude-rooms` and `finetune_labeler.py` read it too);
  `--timing` times an upload's steps (GPU alone). Baseline: `docs/benchmark-2026-12-06.md`.
- Train the label model on finished rooms ("This room is correct"), step by step and on another PC:
  `docs/train-on-another-gpu.md`. `scripts/export_training.py --finished` (one sample per room, never
  per fix: a kitchen's wall fixes taught its missed countertop as object), `scripts/split_countertop.py`
  (draws the test kitchens **once** -> `scripts/countertop_holdout.json`; never train or tune on them),
  `scripts/finetune_labeler.py <dataset>`, then `scripts/benchmark.py --run --split countertop` / `holdout`
  with the old and the new model and `--gate OLD NEW` (once per split): only a PASS may become
  `MARBLE_LABEL_MODEL`.
- The straight-edge probe (read-only; per drawn outline: its wobble, what is across it, which step made it): `cd backend && .venv/Scripts/python scripts/edge_probe.py --split tuning --out storage/diag/edge-probe` (or `--rooms <ids>`); result in `docs/edge-probe-2026-12-06.md`.
- The render path's reference images: `cd backend && .venv/Scripts/python scripts/freeze_reference.py`
  (writes them), `--check` (compares), `--update` (re-freezes after a deliberate change).
- The countertop's diagnosis: `cd backend && .venv/Scripts/python scripts/diagnose_top.py --list-rooms`,
  then `... --room <id> --marble <id> --matrix` (the sharpness, the edge's straightness, the band's
  height and the top/band contrast; the result is in `docs/e1-sharpness.md`).
- Model/behaviour switches are `MARBLE_*` env vars (`SEGMENTER`, `GEOMETRY`, `LABELER`,
  `LABEL_MODEL`, `INTRINSIC`, `WORKTOPS`, `SLAB_EDGE`, `GLOSS`, `SHADING_MODE`, `MIP`,
  `STORAGE`, `BAND`, `ALLOWED_ORIGINS`, `SECURE_COOKIES`, ...); the README lists them all.
- Server: `cd backend && .venv/Scripts/python -m uvicorn app.main:app --port 8000`
  (serves `frontend/dist` at `/`; without `--reload`, restart it after backend edits)
- Frontend type-check + build: `cd frontend && npm run build` (the backend serves the
  new `dist` immediately, no restart needed)
- Frontend tests: `cd frontend && npm run test` (vitest; the maths the browser
  reimplements and its parity with the backend); one file:
  `npm run test -- src/__tests__/partition.test.ts`
- Parity fixture (after changing homography / partition / texture-layout maths):
  `cd backend && .venv/Scripts/python scripts/make_parity.py`
- Route fixture (after adding, removing or changing a route; the browser's
  `apiContract.test.ts` checks every call of `src/api/` against it):
  `cd backend && FREEZE_ROUTES=1 .venv/Scripts/python -m pytest -q tests/test_routes_fixture.py`
- The room view's reference images (after a deliberate change to what `api.compose.compose`
  draws; `tests/reference_compose/*.png`):
  `cd backend && FREEZE_COMPOSE=1 .venv/Scripts/python -m pytest -q -p no:warnings tests/test_compose_reference.py`
- Setup: backend `cd backend && uv venv --python 3.12 .venv && uv pip install --python .venv -r requirements.txt`
  (ML extras: follow `requirements-ml.txt` and the README, not a blind install);
  frontend `cd frontend && npm ci`
- Frontend dev: `cd frontend && npm run dev` (port 5173, proxies `/api` and `/files`)

## Architecture in one pass
Three layers, each using only the ones below it (`tests/test_layers.py` holds that):
- `app/api/` the endpoints, one router per subject: `accounts.py`, `catalogue.py` (the products,
  the admin's views of them), `rooms.py` (upload, scan, a room's surfaces and splits, the
  upload's place in the line), `editor.py` (segment, loops, the edge, `/api/render`),
  `compose.py` (the room view), `presets.py` (preset rooms), `admin_rooms.py` (the admin's
  rooms, the tiles tried, the benchmark), `files.py` (`/files`, health). An endpoint reads the request, checks the owner, calls a service
  (a service may refuse with the status the endpoint answers: `own_room` 404, `ok_scan` 409).
- `app/services/` the room logic the endpoints share, lifted out of the old `main.py`:
  `scanning.py` (the upload's models, `find_room`, `ok_scan`), `geometry_cache.py` (the
  depth points, the floor, the walls' frame), `scaling.py` (the room's one scale),
  `selections.py` (masks, their records, what an edit added and cut), `drawing.py` (the
  render order, a split's parts, what a surface may not tile, a hand-drawn worktop's
  faces), `cladding.py` (a clad object's faces and light), `room_files.py` (a room's files in
  the bucket; an old room made slim), `presets.py` (who may start from a preset, and the copy
  they get), `room_record.py` (the tiles laid on a room, its last finished picture),
  `scan_queue.py` (the line for the GPU), `phone_upload.py` (the QR's codes and the photo on its
  way from the phone; `api/phone_upload.py`). A service never imports `app/api`.
- `app/pipeline/` the vision and the render: arrays in, arrays out, no request.
`main.py` is the app only (middleware, the error handler of `errors.py`, the models'
warm-up, the routers, the static mount last). `schemas.py` holds the request bodies and
`products.py` what a product may be (limits, defaults, the texture cache): both are used
by more than one layer. A helper used from another module has no leading underscore;
one that is also a common local name (`covered`, `parts`) is called through its module
(`drawing.covered(...)`).

The modules, from the endpoints down to `pipeline/`:
- `logs.py` the log of the app and of the worker (`setup`, after uvicorn's own): one format, colour in a
  terminal only, the date in a file. A line for every day is `log.info` on a `marble...` logger, an inner step is
  `log.debug` (`MARBLE_LOG=debug` shows it). `extra=logs.GOOD / STARTED / LEFT / BAD` colours an event, a
  `logs.Who(name, card)` argument a worker. `logs.Requests` tells only the refused, failed and slow requests, in
  place of uvicorn's access log. `logs.Steps` times the finished image (`compose.draw(..., steps)`: one line per image). Text from outside goes through `logs.clean`. `test_logs.py`.
- `auth.py` who is asking: the passwords (PBKDF2 from the standard library), the
  sessions (an opaque token in an httpOnly cookie; only its hash is in the
  database) and the ownership checks (`can_see_marble`, `owned_marble`). There is
  one kind of session, a signed-in user's: no visitor's session, no share token.
  **The rule: an id is never an authorisation.** Every lookup
  that takes an id from the client re-checks the owner, and answers 404 (not
  403) when the row is somebody else's, so an id cannot be probed.
- `accounts.py` the accounts: signup, login, logout, the profile. The signup and
  the login are rate limited (per caller and per account), because an open
  signup is also an open door to the training corpus.
- `catalogue.py` the catalogues: a seller's products, and the admin's views of all
  of them. Every route needs a session. There is no public catalogue: a product
  belongs to the seller (or the admin) who added it.
- `seller_training.py` the training corpus: what every seller uploaded, every
  photo they replaced and every field they changed, with the seller's own
  declarations as the labels. `scripts/export_seller_dataset.py` writes it as a
  dataset. Nothing is trained from it yet.
- `benchmark.py` the real-room benchmark's rooms: a room whose surfaces a person
  corrected, frozen as ground truth in `storage/benchmark/rooms/{id}/` (photo, depth
  points, one `gt_<kind>.png` per kind, `meta.json` with the scan.json's hash, so a
  later fix shows as `changed_since`). Only the admin adds rooms (they are customers'
  photos); `scripts/benchmark.py --run` scores today's scan against them.
- `models.py` the tables and the database they live in: Postgres, and only Postgres
  (`database_url` reads `MARBLE_DATABASE_URL` with psycopg, whatever driver the address
  names, and refuses another kind of database). `engine` brings the tables to the
  newest revision of `backend/migrations` (Alembic, `upgrade`) when it is first asked
  for; `main.py` asks when the server starts, so a missing address or a database that
  does not answer stops the server with its reason. `in_schema` is the address of the
  same database with its tables in a schema of their own (the tests, the audit).
- `storage.py` the files. The app works from this machine's disk (`LocalBlobStore`);
  with `MARBLE_S3_BUCKET` set, `S3BlobStore` (S3's protocol, any provider) keeps a copy
  of what must outlive the disk. A kind in `storage.MIRRORED` (`marbles`) is written to
  the bucket first and then here (a photo that could not reach the bucket is not kept),
  and `storage.local(kind, name)` fetches one this disk lost; `storage.path` is only for
  files worked on here. `services/room_files.py` does the same for a room, as a whole:
  `push_later(room_id)` after every change (the upload, a fix, a split, a removal)
  copies its photo, scan and fine-tuning log in the background, `scanning.find_room`
  pulls a room this machine does not hold (`ensure_local`), and `scanning.remake` makes
  its depth points and lighting map again from the photo (megabytes each, never kept).
  Without a bucket none of it does anything. The `/files` route is the one place that decides
  who may have a file (`_may_have`): a product's photo (`marbles`) only to its owner
  and the admin; a room's photo, scan and renders (`rooms`, `scans/<room>/`,
  `renders/<room>/`) only to whoever uploaded the room and the admin; everything
  else (masks, depth points, the training log, a file of no room) to the admin
  alone. `tiles` (the saved-tile library, gone) is never served.
- `segment.py` clicks -> bool mask (SAM 2, else flood-fill + GrabCut).
- `depth.py` MoGe-2 once per room in `create_room`, cached as
  `storage/geometry/{room_id}.npz` (points in mm, every `stride`-th pixel). The
  browser shrinks the photo before uploading it (which drops the EXIF block), so
  it sends the photo's first 64 KB along as `exif_head`: the focal length there
  is the room's (`focal_source` "exif"), and both it and the geometry model's
  own estimate are stored (`Room.focal_exif_px`), as is whether the head arrived
  at all (`Room.exif_head_received`) - without that the two cannot be told apart.
  `MARBLE_GEOMETRY=da3` swaps in `Da3Estimator` (Depth Anything 3, Apache-2.0; not the
  default): DA3-Metric's depth is focal x output / 300 with the focal **at the network's
  input size** (`da3_points`; the photo's focal made a room 3.2x too deep), the focal from
  EXIF or DA3-Base. Its `api` module imports exporters the app never installs, so
  `_da3_api` stubs them. `scripts/benchmark.py --run --fresh-depth` scores a depth model
  on its own points (the frozen ones are MoGe's).
- `geometry.py` mask (+ points) -> `Plane(quad, width_mm, height_mm, source, focal_px)`.
  Order of trust: `points` (MoGe plane fit) -> `vanishing` (`estimate_camera`) -> `fallback`.
- `texture.py` slab -> periodic `TiledTexture` at `px_per_mm`.
- `intrinsic.py` intrinsic decomposition, **on by default** (`MARBLE_INTRINSIC=off`
  turns it off): Marigold IID Lighting v1.1 (`MarigoldDecomposer`, via `diffusers`,
  CreativeML Open RAIL++-M), chosen over the academic-only Intrinsic v2.1 (since
  removed) by a side-by-side on real rooms (`fall_image/`). It runs once per room in
  `create_room` (after the scan) and caches linear shading as
  `storage/scans/{room_id}/shading.npy`, plus `shading.json` naming the model
  (`intrinsic.MODEL`). `load_shading` / `shading_key` ignore a map without that record
  or from another model, and every map when off - then the render uses the
  blurred-photo fallback. `scripts/relight_rooms.py` recomputes the maps.
  `render._cached_shading_map` caches each
  surface's lighting in process (keyed by `intrinsic.shading_key`, mask, plane, grout
  blur), so tile switches skip it.
- `straighten.py` `straighten_alpha` (render time, compose + `/api/render`;
  `MARBLE_STRAIGHTEN=off`): long near-straight stretches of a surface's outline
  (Douglas-Peucker edges merged while they fit one line; not bent one way) are
  redrawn as one straight edge: snapped to an LSD line of the photo when one runs
  along the whole stretch without the outline straying from it (then `SAFE_PX`
  inside it, sub-pixel placed on the photo's edge), else a robust fit that may not
  tile the scan's objects more than before (`forbid` = `drawing.not_this_surface`).
- `render.py` inverse-maps each masked pixel through `Plane.homography()`; lights the
  tile with the cached shading (`decomposed_shading_map`) or, without it, the blurred
  photo (`shading_map`). The texture is sampled **anisotropically** by default
  (`MARBLE_MIP=aniso`, `_sample_aniso`): the blur level comes from the *minor* axis
  of the pixel's footprint (the Jacobian `sample_plane` already computes) and the
  texture is sampled along the major one. `render.edge_lighting` adds the light on a
  slab's edge (its tone, the corner's crease or lit corner, the hairline under it,
  the shadow it casts on the base) - all placed from the band's own outline, so they
  do not move when the tile changes.
- `band.py` **the rim of old surface around objects, re-toned to the new tile** (`MARBLE_BAND`,
  **default off**: on real rooms it paints up to the label map's ragged outline and roughens edges
  the scan had drawn cleanly, `docs/acceptance-edges.md`; only `on` / `1` / `true` / `yes` turn it on).
  The scan errs towards objects, so a few px of old wall / floor stay between the tile
  and every object (the safety ring) and keep the photo's colour: a pale halo once the tile is dark.
  `doubt_band(labels, tiled, codes)` gives the `ring` (old surface of the laid kinds within
  `RING_PX` of an object, reached from the surely tiled pixels without crossing the object), the
  `weight` (the first `INSIDE_PX` of untiled object pixels beside the ring, fading) and `sure` (the
  tile's mask eroded, not object). `retone` does not decide what is tile: it keeps each pixel's own
  detail and lays it on the tile's tone, `new + (photo - old) * gain`, where `old` / `new` are the
  Gaussian local means of the photo / the render over `sure` (`SIGMA_PX`, the wide reach where little
  tile is near), `gain` = the tones' ratio, bounded by `GAIN_MAX`. It is the last step of
  `api.compose.compose` (after every surface is drawn, `tiled` and the laid kinds' `codes` known; only
  with `MARBLE_BAND=on`) and touches no alpha. `codes` is by kind, so an unlaid wall or split part
  beside a laid one, within reach, can be re-toned too (known, left). A bare surface or an unlaid worktop has no sure tile near it and keeps its photo;
  a clad object's faces are not in `codes`. The editor's `/api/render` does not run it.
- `skirting.py` **the skirting** (`MARBLE_SKIRTING`, **default off**; `config.skirting_enabled()`): a
  strip of the floor's tile, `HEIGHT_MM` (100 real mm) tall, standing upright along the foot of each
  wall. A wall is its frame (`level.wall_frames` after `roomscale.scaled_frames`): the frame's grid
  origin `v` is its floor line and its `v` axis gravity, so a height is `floor_v - v`. `foot` closes
  the wall's alpha down to that line, from its own outline where that comes within `FOOT_REACH_MM`,
  walking each pixel's own upright (constant `u`, not the photo's column: it leans), only through
  pixels on the wall's plane (`room_edges.on_plane`) and not blocked; it only adds. `band` is the
  foot within the height above the line (both edges the lines' own, anti-aliased), taken down to
  `FOOT_REACH_MM` under the line too (the planes' line is a few mm off the photo's seam: cut at it,
  the wall's tile showed as a strip under the band), and only in the columns where the wall's outline
  stands `STAND_MM` above it (`standing`: no band across a door's or a French window's threshold).
  `under` closes the floor up to the feet and bands, straight up the columns, never sideways (a box
  the label model called wall is not blocked: closed with a disk the floor went onto its lowest rows).
  A wall whose frame's floor line misses where the photo shows it meeting the floor by more than
  `SEAM_TOL_MM` (`seam_offset`, the median over its seam's columns: a wall seen through a doorway,
  98 mm off on a real room) is misjudged by the geometry: no foot and no band, drawn as before.
  `room_edges.py` `on_plane`: the pixels whose depth cell (its up to 4 grid points) has a point on
  the plane and none off it (`beside` planes are no evidence against: the floor at a wall's foot);
  `on_any_plane` the union over several planes, each with the others beside it, in one pass.
  **Where they run**: `drawing.drawn_room` (`drawn_outlines` returns its outlines), so the room view
  and `scripts/benchmark.py` (`drawn_alphas(..., skirting)`, "on" when the switch is) draw and score
  the same outlines. With `skirting` None (switch off, or no frame / floor / depth) it is today's
  `_outlines_as_before`, untouched; "off" with a plain wall laid, "on" with the floor laid run
  `_outlines_with_skirting`: every framed plain wall (laid or not) straightened, `foot`,
  `join_walls`, `corner_seams`; "on" makes each wall's band (an unlaid wall's only where its foot
  meets the laid floor); the floor `under` them. A neighbouring framed wall does not block a foot
  (`corner_seams` draws that seam). The compose draws the bands with the floor layer's product laid
  straight, unrotated, its grout, origin `(frame u, floor_v - HEIGHT_MM)`, lit from the photo with the
  wall's foot as `light_ref`, `reflect=False`. **A laid wall's band is drawn right after its wall**,
  so the next wall is laid over it at a corner (drawn after every wall, the first wall's band ran on
  under the next one's strip, `corner_seams`, past the corner), except where the depth says a pixel the
  next wall took is the first wall's and not the next one's (`room_edges.on_plane`; a misfitted plane
  puts `corner_seams`' line off the corner: 2a43's narrow return took 37 columns of the back wall's
  foot): there the band stays, drawn right after that next wall and its own band (`Drawn.after`), and
  the next wall's band leaves where it covers; below the band's top line (its zone)
  the band is the wall (`over_wall`): it is laid over the image as it was before the wall, at the
  coverage the two had together (a + b - ab; the wall and the band ending on one soft edge kept
  c(1 - c) of the wall's tile, a light line at the floor), and the wall itself is drawn as without
  the band (its light unchanged). An unlaid wall's band is drawn after the plain walls, before a clad
  object's faces or a worktop; band pixels count as `tiled` for `band.retone`. The answer says
  `"skirting": "on" | "off" | "none"`. A skirting the label model calls object gets no band (D10).
  Without the decomposed shading the band takes its own mean light (the fallback blurs 900 mm within
  the mask), a step from the wall's tile above it.
- `countertop.py` **the one place a worktop is drawn** (`render_worktop`): its top and
  all its faces as one slab (`SlabSpec`: thickness, overhang, profile). Used by
  `api.compose.compose`, the editor's `/api/render`, `tests/render_cases.py` (the reference
  images) and `scripts/diagnose_top.py`, so they cannot drift apart. The faces are not
  straightened (it snapped a thicker band back onto the photo's edge); the top is, and
  within `SEAM_STRIP_PX` above a face's seam it keeps its own outline (else the photo's
  dark line showed between top and face). What stands in front of a face cuts it **by
  its depth** (`occlusion`: a point more than max(`EDGE_OCCLUDER_MM`, 3 %) in front of
  the face's plane); the cabinet behind is covered (the old blanket OBJECT cut capped
  every slab at the photo's own 40 mm edge).
- `config.py` the `MARBLE_*` switches and the slab edge's constants, read when they
  are asked for (not at import), so a test can set them with `monkeypatch.setenv`.
- `faces.py` `split_faces`: the planar faces of an object the customer clads ("This is a box
  or pillar: tile every side" in Fix a surface, `ScanSurfaceIn.clad`). Sequential RANSAC on the
  selection's depth points with an **absolute** mm band (`band_mm`: an edge-on face is near the
  camera's line of sight, a band relative to the plane's distance would be nothing there), then,
  with gravity, the level planes it left (`_level_fit`: the small tops). Faces within 20 deg of
  level or upright are **squared to gravity** (`_square`; a small face's free fit tilts by many
  degrees) unless the squared plane loses the points. A face is judged by its **real size**
  (60 x 120 mm of its largest piece, with width: not a rim one point wide), never by its share of
  the selection, and that size counts its own points along the edges it shares with the faces
  already accepted (`_with_shared_edges`: their bands took those points first - a pilaster's
  110 mm front between the wall and its own side had 50 mm left on a real room, was dropped as a
  sliver, and the wall's tile ran flat across it). A candidate **parallel** to an accepted face (`_is_step`) is a fixture on it
  (the face is all around it: a flush plate), the face's own bend (no jump at its border), or a
  **step** (set back >= 30 mm with a jump, reaching the outline or another face: a ledge, the wall
  behind a box) - only a step is a face. A point near two planes says nothing (their crossing
  line), a labelled piece another face surrounds is a fixture - surrounds from **every side**
  (`_all_round`), counting the unlabelled points within that face's reach too (around a narrow
  face nearly all are unlabelled: judged by the labelled few, a pilaster's front was "a fixture"
  on whichever neighbour had more of them); the rest take their nearest labelled neighbour's
  face. Where two faces share an edge the seam is the line where their
  planes meet (`_seam_shares`): the ray's last plane at a **convex** edge, its first at a
  **concave** one, only near both that line and the labels' boundary; where one face only hides
  another, the labels' boundary. The faces' alphas add up to the selection's. `cladding.clad_faces`
  gives each face its quad (`plane_from_fit(..., plausible=False)`) and its grid origin (the corner
  with another vertical face, the floor line from `geometry_cache.room_down`'s refitted floor; a step continues
  the front's grid); `cladding.save_clad` saves them as `wall-N` surfaces with one `group` ("box-1", labels
  "Box 1 front/step/side/top"), takes the object out of the floor and the walls behind, closes
  the hairline of photo left between it and them (`cladding.close_gaps`), and replacing any face replaces
  the whole object. One plane or no depth -> one surface as before, and the response says why
  (`clad.reason`). Where one face only hides another (a box before a ledge: no planes meet, the
  boundary was the depth grid's own ragged line) the front face's edge is redrawn straight on the
  photo's own line (`_straighten_hidden_edges`, `straighten_alpha`).
- `clad.py` the pure core of cladding, used by the service (`cladding.clad_faces` / `save_clad`, a person's box) and by
  the scan (`leftover.tile_leftovers`): `selection` (the blur and `straighten_alpha`), `clad_faces` (the faces of a
  selection, each with its quad and grid origin; None when it is one plane), `lay_faces`, `add_clad` (takes the object
  out of the floor and the walls behind, `close_gaps`, appends the faces; `source` "hand" | "scan"), `reach_under`
  (a scan-made box sits where no wall had tile: the wall beside it reaches `level.UNDERLAP_PX` under its edge, never
  onto an OBJECT pixel), `next_group`.
- `leftover.py` **the wall the scan left bare, and why** (`MARBLE_WALL_LEFTOVERS`, on by default since the gate of
  2026-12-21, `docs/acceptance-bare-walls.md`). `bare_wall(labels, surfaces)`: the WALL-labelled pixels under no
  surface, opened by `OPEN_PX`, pieces under `MIN_PIECE_FRAC` of the photo left out; `bare_wall_share` their share of the
  wall-labelled pixels. `judge` gives each piece one reason (`REASONS`, in this order): `no_floor`, `no_wall`,
  `no_depth` (also under half its depth cells valid), `low` (under `layout.PILASTER_MIN_HEIGHT_MM`), `beyond` (behind a
  wall's plane by more than its band), `clad`, `on_wall` (on a wall's plane and parallel to it: the depth gate's
  judgement stands), `not_flat`, `not_a_box`; `tile_leftovers` adds `too_many` (over `MAX_BOXES` = 3 a room, largest
  first) and `no_quad`, and with the switch off a clad piece reads `untiled`. **A piece is a box only when it stands
  before a found wall**: a vertical face parallel to the wall within `BOX_PARALLEL_DEG` (10), on the wall's side of the
  camera, at most `BOX_REACH_MM` (1000) before it, the piece at most `BOX_MAX_DEPTH_MM` (1500) deep along that wall's
  normal (the signed test alone clad a far wall seen over a half-wall and strips 220 mm from the camera on real rooms).
  It runs last in `scan.scan_room` (`_leftovers`, after `_surfaces`), never fails a scan (on any error the surfaces and
  alphas are put back and `leftovers` is empty), and lays a box the way a person's is laid (`clad.clad_faces`, else the
  straightened selection, else the raw mask), as `wall` surfaces of one `group` with `source` "scan"; after `add_clad`
  no OBJECT pixel may have gained tile (`close_gaps` fills by shape, not by label). `RoomScan.leftovers` (saved in
  `scan.json`: reason, px, box, group) is written by every scan, switch on or off; a hand edit that changes what is
  covered (add / replace, the clad save, a removal) empties it. Known, left: a free-standing pillar more than 1 m from
  every found wall stays bare; the room view pulls a box's edge and the wall's each `SAFE_PX` inside the photo's line, a
  faint sub-pixel line a person's box has too. `scripts/bare_walls.py` (read-only) is the census of every stored scan
  (`--fresh <room> [--out picture]` scans one again in memory and says what each stored wall keeps).
- `pieces.py` **a wall is one wall** (`MARBLE_WALL_PIECES`, on by default since the gate of 2026-12-21,
  `docs/acceptance-wall-pieces.md`). A plane is infinite and `layout`'s `assign` gives a wall-labelled pixel to its nearest
  plane, so wall seen through the back wall's doorway, on the side wall's plane, was "Wall 1" a room away from Wall 1.
  Each plain wall's largest piece (8-connected, alpha at least 0.5) is the wall. Taken from it: a **speck** (under
  `SPECK_FRAC`, 0.1 % of the photo) and a piece **cut off** from it: every way from the piece to the largest crosses the
  room's shell, another plain wall's tile or the floor's (`SHELL_KINDS`), grown by `CUT_CLOSE_PX` (2: the hairline of photo
  between two of them is no way through). Every other piece **stays**: what stands before a wall cuts it in two and the wall
  goes on behind it, so anything untiled (a pillar, a shelf), a worktop, a clad box and the **ceiling's plane** cut nothing
  off (a loft's slab across a wall is "ceiling" to the scan: the wall above it was 51,000 px a person had tiled). It needs
  no depth. **It runs twice**: `one_piece_walls(alphas, planes)` in the scan (`scan._one_piece`, right after
  `surface_alphas`, before `_surfaces`; never fails a scan), where what is taken stays WALL in the labels, bare, and the
  leftover step gives it its reason; and `whole_as_seen(drawn, walls, shell)` when the room is drawn
  (`drawing._walls_whole`, the last step of `_outlines_as_before`: straightening and a corner's seam make slivers of their
  own, 815 px on a real room), judged with every surface of the room laid so a wall's outline does not depend on what else
  is laid; a wall a person made is drawn as they made it. Known, left: the wall under a worktop is not judged; a piece of
  real wall behind a doorway-wide strip of another wall's tile is lost (4,093 px on one tuning room); the skirting's
  outlines (`MARBLE_SKIRTING` on) do not run the drawing step. `scattered(drawn, walls, shell)` is the measure, on what is
  *seen* of each wall in drawing order: `pieces` beyond one a wall, `apart` those the rule forbids; the benchmark has it
  per room as `wall_pieces` and `wall apart` in `--compare`, on the drawn outlines (0 on every tuning room with the rule on).
- **The seams between two tiles** (`MARBLE_CLEAN_SEAMS`, on by default since the same gate; `config.clean_seams_enabled()`),
  when the room is drawn. `drawing._no_new_cracks(outlines, stored)`: each outline is straightened on its own, a pixel or
  two inside the line it finds, so where two surfaces met in the scan a hairline of photo was left between their tiles
  (bare pixels, or two soft edges side by side). Where the outlines together cover a pixel less than the stored alphas did
  (`CRACK_LOST`), in a crack at most twice `CRACK_PX` wide with whole tile on both sides, the surfaces get their stored
  edges back and the one drawn first reaches under the next one's edge. It runs on the walls before `corner_seams` and on
  the walls and the floor at the end, in drawing order (the floor is under the walls). Nothing is tiled that the scan did
  not tile; an edge with no tile beyond it stays where the straightening put it, so one wall laid alone differs from the
  same wall beside a laid neighbour by that crack. The door reveals (a wall's thickness seen in its doorway, off its plane)
  were never tiled and stay bare. Not in the skirting's outlines (they close the feet themselves).
- `level.py` **one frame for a room's walls**, computed when the room is drawn (nothing stored, so
  nothing stale), used by `api.compose.compose` (`geometry_cache.wall_frames`, cached by the scan's and the points' mtime).
  Without the room's points or its floor a wall is drawn as saved.
  - `wall_planes`: every plain wall's plane, fitted to the room's points under it and **held
    upright** by gravity (`_upright`; the floor refitted by `geometry_cache.room_down`). A free fit leans a
    degree or two (2.2 deg on a real wall): on a wall seen at a grazing angle that was 7 % of the
    height, 45 mm at the corner.
  - `wall_frames`: one rule for every wall, hand-made or scanned. Its quad from that plane (a
    hand-made wall was saved with the editor's own quad: 15 % and 6 % off the room's scale on two
    walls of one real room; a scanned one with a free-fitted plane), its grid on the one floor line
    and on its corner with the neighbouring wall. Measured on four real rooms: a joint 600 / 1200 /
    1800 mm up reads exactly that on both walls of every corner.
  - `join_walls`: the strip of photo between a hand-made wall and its neighbour is closed - never
    between two scanned walls (the scan's margin around an object), never into an object's margin.
  - `corner_seams`: the seam of two walls that form a corner is drawn **on the line where their
    planes meet** (the ray's first plane at an inside corner), only among pixels the two already
    have. Outlines end on one side of a rounded plaster corner (26 px from the planes' line on a
    real room, at both corners), and joints coincide on that line only. The wall drawn first keeps
    the strip, the next is laid over it with the line as its edge: one clean edge. How far the line
    may be from the two walls' seam is measured **across** the line (`_across`, a 3 px thick kernel along the line's
    normal in the picture; `MARBLE_CLEAN_SEAMS=off` is the disk it was): measured all round, a wall with a doorway
    at the corner took 40 px of its neighbour's jamb, a tab of its tile under its own lintel.
- `roomscale.py` **a room has one scale, and the customer's measurement sets it.** `Room.scale` is
  real mm per mm of the depth model (1 until the customer measures). "Width of yellow area" typed
  in Fix a surface (or a measured line: the save's `width_set: true`) is a statement about the
  whole room: `scaling.in_room_scale` asks what the model takes that quad's width for
  (`roomscale.measure`: the quad's top and bottom edge on the surface's plane - a wall's the
  upright plane it is drawn on, the floor's the room's one floor) and the scale becomes typed /
  measured. A width nobody typed (the field's own estimate, rounded to 10 cm) is not used: the
  surface is stored at the room's measure. `api.compose.compose` draws the room through
  `roomscale.scaled_scan` / `scaled_frames` / `scaled_geometry`: **the one place the scale enters
  the room view**, so no kind of surface can be left out (walls ignored a typed width, a slab's
  face and thickness too, the floor took it - one room, three scales). The editor's preview
  (`/api/render`) and the sizes it shows (`selections.selection_block`) use the same scale. The points, the
  scan's planes (`scan.json`, and the `width_mm` in the API's scan block) and a slab's seam
  geometry stay in the **model's** mm, and every fit is made on them unscaled: their thresholds
  were tuned on the model's output (`CAMERA_HEIGHT_RANGE_MM`, the faces' noise bands). A scale
  outside `MIN_SCALE`-`MAX_SCALE` (0.2-5) is refused (400: 15 typed for 1.5). Without depth
  points, or where the selection is not one plane, the room cannot measure: the typed width is
  that surface's own, as before. When the scale is set, hand-made surfaces saved with a width of
  their own (before this) join the room's (`scaling.set_room_scale`).
- `sharpness.py` how sharp the tile is, **against the slab's own texture** resampled
  to the density the surface is rendered at (`measure`): a soft marble must not be
  blamed for being soft.
- `tilequad.py` **the tile in a seller's photo** (the tile scan; `api/tilescan.py` serves
  `detect` / `preview`, and the four photo uploads of `api/catalogue.py` take an optional
  `corners`). Corners are tl tr br bl, normalised 0..1 of the *upright* photo (EXIF applied:
  `cv2.imdecode` and the browser's `createImageBitmap(..., "from-image")` agree).
  `find_tile` prompts the segmenter once at the photo's centre (key `tile-<uuid>`, never a
  room's id) and takes the **largest** candidate that is a quadrilateral (`quad_from_mask`:
  hull -> 4 points -> each side refitted as a line, IoU with the mask >= `MIN_FILL` 0.95);
  the best-shaped one picked a tile's printed diamond motif on real photos. A piece covering
  `FULL_FRAC` of the photo means there is no background (the whole photo). `edge_blur` is the
  edge's step over its steepest slope (the 10-90 % spread read veins and a busy table as
  blur); `BLUR_WARN_PX` 4.0. `rectify` cuts from the photo read at `MAX_SCAN_SIDE` (4096)
  and stores at most `storage.MAX_MARBLE_SIDE`; it never recolours. Numbers and known limits:
  `docs/acceptance-tile-scan.md`.

The contract between estimation and rendering is only the quad + its mm size; the
render path never sees the camera model. Change `render.py` / `texture.py` without
touching geometry, and vice versa.

Room scan (automatic surfaces), run once in `create_room` after MoGe (`services/scanning.py`'s `scan_room`):
- `labels.py` ADE20K semantic model → uint8 codes `OTHER FLOOR WALL CEILING COUNTERTOP
  OBJECT` at full size. How the model's classes become those codes is `folding_rule`
  (`MARBLE_LABEL_FOLDING`): "top1" (default) – every query votes for the code of its best
  class, so the classes it hedges with are dropped; "sum" – every class votes and a
  code's classes are added up. With "sum" the object bucket (a hundred class
  probabilities) always wins and a kitchen counter is never recognised as one.
  `MARBLE_LABEL_MODEL` (checkpoint id) picks the class via
  `labeler_class`: OneFormer Swin-L (default, best on the Scene rooms), Mask2Former
  Swin-L; any other id, or a model that fails to load or to label a test image, means
  no labeller (scan "unavailable"; nothing else is tried). All return class
  probabilities at 1/4 input res (`_scores`; mask-classification models via
  `semantic_scores` = class prob × mask prob); `code_scores` sums them per code
  (`class_lut`), then `upsampled_argmax` upsamples the 6 code scores in row bands.
- `layout.py` `fit_room_planes` labels + points → `ScanPlane`s (floor, ceiling, walls
  left to right, countertop top + `-edge`); **a wall's support is held to the wall where its plane
  crosses another wall** (`_whole_walls`, right after the walls' `assign`; `MARBLE_WALL_CROSSINGS`, on
  by default): `assign` gives a pixel to its nearest plane, a plane is infinite, and along the line
  where wall A's plane passes through wall B, B's own points are on both, so A got a strip of B far
  from A (a real room: 2,778 px, 24 px wide, floor to ceiling; `coverage` then let A's plane own it,
  A's tile in A's grid down the middle of B, and the furniture rule made the strip's foot an object:
  a bare patch). A piece of a wall's support apart from its largest one, with another wall's support
  around it (`CROSSING_INSIDE` of the wall-labelled pixels within `CROSSING_RING_PX`) and in that
  wall's band too (`CROSSING_ON_PLANE`), is that wall's; a piece seen through an opening, off the
  other wall's plane, stays. With `MARBLE_WALL_MIN_BAND=on` (**off by default**) a wall's band is never under
  `WALL_MIN_BAND_MM` (40 mm, capped at half the plane's distance; `_with_min_band`, the planes are not refitted): the
  band is a share of the distance, so a wall the camera stands beside has a few mm and loses its own points. It
  failed the gate of 2026-12-21 (`docs/acceptance-bare-walls.md`): wall gained on 4 tuning rooms, but on one it
  tiled a stone door jamb a person had left bare, at every floor from 15 to 40 mm. `_fit_walls` joins near-parallel wall planes as one
  (a wall the search split), and with `MARBLE_WALL_MERGE_GUARD=on` (off by default) the larger
  keeps its own plane where the joined one keeps under `MERGE_KEEP_LARGER` of its points and the
  other stands clear of it (a step, `MERGE_STEP_BANDS`: a box 12 cm before a bathroom wall was
  joined to it as a plane that fitted neither; a bent wall's slices stay joined), and with
  `MARBLE_BENT_WALL_MERGE=on` (off by default) a plane `_same_plane` leaves apart is still joined
  when more than half of the smaller part's points lie in the larger plane's support band
  (`_one_bent_wall`: a long wall seen at a slant, bent 1.6 deg by the depth map, was 153 mm apart
  at the camera against the 150 allowed, two walls with a torn edge between them); `_edge_top_strips` recovers the
  horizontal top between a detected front edge and the fitted wall boundary when
  the semantic model called a far L-shaped arm `object`. It accepts only broad
  horizontal components, never a vertical side/end face. A countertop's **front
  faces** come from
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
  floor-like OBJECT specks on the floor plane back to the floor; `reclaim_floor_walls`
  (`MARBLE_FLOOR_RECLAIM`, **off by default**) does the same for WALL-labelled pieces no
  wall plane supports: on the floor's plane within its support band, touching the floor,
  level both by a plane fit and along the lines of sight (`_sight_slope`, `LEVEL_DEG`), and
  at most `RECLAIM_MAX_RISE` of the pixels right above them wall-labelled (a wall's foot is
  in the floor's band too, and the depth model lays a rounded corner flat; the wall rising
  from it is what tells). Never an OBJECT pixel, never a wall's support; `drop_furniture_walls`
  removes "walls" in front of another wall that rises > 300 mm higher (cabinets labelled
  wall; by the walls' median heights, with `MARBLE_WALL_TOPS=on`, off by default, by their tops too,
  `WALL_TOP_PCT`, so the switch only ever keeps a wall: a half wall under a beam on the same plane has a low median and reaches the
  ceiling, and was dropped as a cabinet) and wall pieces below the countertop (else 900 mm) apart from the wall's largest
  piece (open shelves under a counter), turning their pixels into OBJECT. **The walls are counted
  there** (`MAX_WALLS` = 4, the largest of the walls that rule left; `MARBLE_LATE_WALL_CAP`, on by
  default): counted in `_fit_walls` (the switch `off`), a plane dropped as furniture afterwards had
  taken a real wall's place (the bare room of 2026-12-08: five planes, the back wall the fifth by
  size, three walls offered). A wall that is not kept stays WALL in the labels, bare.
  `join_pilasters` (right after it; `MARBLE_PILASTERS`, on by default): an OBJECT piece the label
  model calls "column, pillar" (`ClassHints.columns`, `labels.COLUMN_NAMES`) that is flat, parallel
  to a kept wall, within `PILASTER_REACH_MM` (300) of its plane, beside its support and behind no
  other wall's plane (a pier seen through a doorway, in the corridor beyond the side wall, is not
  this room's: a person left it untiled on a real room) is that wall: labelled WALL with the object
  pixels within `PILASTER_RIM_PX` of it (the codes and the classes part by a pixel or two at an
  outline; left, the object refinement widened that hairline to a gap), in the wall's support, and
  the wall's `ScanPlane.proud` (the last field: `ScanPlane` is also built by position), which
  `coverage.surface_alphas` does not depth-gate (it stands off the plane) and leaves out of the
  residual it interpolates for the wall beside it. It is tiled on the wall's plane, in the wall's
  grid. A free-standing or round column stays an object. **The same for a pillar the label model
  calls wall** (`_proud_wall_pieces`; needs no classes): WALL-labelled pixels no wall supports (off
  every plane by more than the support band, which is a share of the *plane's* distance: 85 mm for a
  wall 2.8 m away) that are *in front* of their nearest wall's plane, flat, within reach, beside its
  support and in the room join it as `proud` (a corner column's side, 125 mm proud, was left in
  plaster between two tiled walls); behind the plane (a recess, a view through an opening) they are
  left, and so is a piece that does not stand `PILASTER_MIN_HEIGHT_MM` (1 m) tall above the floor's
  plane (a skirting, a shelf's edge, a low cupboard front the label model calls wall: the depth gate
  is what keeps the tile off them; nothing joins without a floor). Pieces one above the other on one
  plane (`PILASTER_STACK` of the narrower one's columns) are one pilaster and their heights add up: a
  shelf across the column cuts it in two. In `coverage.surface_alphas` a wall with `proud` also takes what the walls left of the
  wall-labelled pixels within `PROUD_CLOSE_PX` of it (the depth's ramp between the two planes, a
  hairline of photo).
- `objects.py` `refine_objects` redraws OBJECT outlines next to surfaces at full res
  (SAM 2 boxes + GrabCut snap, else GrabCut); a region SAM gets wrong as a whole
  (touching furniture spanning the photo) is prompted per tile along its outline
  (`SamRefiner.refine_tiled`, box + object point + surface point) before GrabCut;
  removal is conservative (edge ring or MoGe-proven pixels only).
- `coverage.py` `surface_alphas`: float alpha per plane; near seams the first-hit plane
  wins (straight, supersampled seams; with `MARBLE_SEAM_ENDS=on`, off by default, a plane takes a
  pixel labelled another kind only where its own support lies across that seam from it,
  `_across_seams`: a plane is infinite, a surface is not, and past a wall's end the floor seen
  through a doorway, within the wall's depth tolerance behind its plane, became a tab of wall
  tile; the search runs `ACROSS_REACH_PX` along the line across the seam, and seams with the
  ceiling are left alone: a beam the label model calls "ceiling" stays the wall's); objects cut out with `SAFETY_PX`, on shell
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
  … - an L-shaped worktop; match them with `countertop.top_id_of`, never a `-edge`
  suffix test); the compose renders every face of a top with it. Replacing a top by
  hand fits new faces to the customer's outline (`drawing.hand_faces`, stored with their
  geometry). Each extra face's tile grid starts on its own seam, at the corner it
  shares with another (non-parallel) face (`scan._arm_origin`).
  A front face also keeps the **geometry of its band** (`ScanSurface.edge`: the top's
  plane, the face's plane, the gravity, the arm's columns and the focal), because the
  slab's thickness is the *product's*, not the room's: the slab is built when the room
  is composed (`countertop.build_slab`), not when it was scanned. `ScanSurface.source`
  ("scan" | "hand", saved as `made_by`) says who made a surface.
  `RoomScan.version` is the scan's own (`SCAN_VERSION` = 5 for a new scan, kept by a
  re-save; 1 = from before it was kept); the scans without `edge` keep the band they
  were made with. `RoomScan.classes` is the label model's class id per pixel
  (`classes.png`).
  Cached in `storage/scans/{room_id}/` (`scan.json` written last, `labels.png`,
  `classes.png`, alpha PNGs).
- `training.py` fine-tuning data log (`MARBLE_TRAINING_LOG`, default on): `save_auto`
  copies the saved scan to `storage/training/{room_id}/auto/` once (fixes overwrite the
  scan's own alphas, so this is the only copy of the models' original output);
  `add_scan_surface` calls `log_fix` (user mask + `meta.json`). Never fails a request.
  `scripts/export_training.py` → dataset (`labels_fixed.png`: 255 = ignore);
  `scripts/finetune_labeler.py` trains the label model through the app's own `_load` and
  its folding (ADE20K head kept, loss on the 6 codes: the mean of the "sum" folding's and a smooth
  "top1"'s, `soft_top1_scores`; the hard top1 gives a missed countertop no gradient), so its output folder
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
  `selections.edits` treats its fill as added (skips the object cut) and its trim as cut.
  `POST .../segment/loop` stores each result with a `masks/{id}.json` record (`parent`,
  mode, snap, polygon); `add_scan_surface` walks that chain (`selections.edits`): what the editor showed
  and the user kept skips the object cut (`selections.Edits.kept`: what add loops / exact redraws put in,
  what they were drawn over though already selected, and the outline the fix started from), and `log_fix` records start / loops / added / cut
  (`start.png`, `edits.json`, `added.png`, `cut.png`; the export labels added pixels as the
  surface).
  `POST .../scan/surfaces/{sid}/selection` turns a scanned surface into the starting selection.
- `partition.py` split lines (x1, y1, x2, y2, image px, extended across the surface) and parts
  keyed by side ('+'/'-' per line; `frontend/src/lib/partition.ts` mirrors it). The
  browser cuts each row into runs where a line crosses it (the part of a pixel
  only changes there) - the side is decided at the run's middle, and a pixel on
  a line is on its '+' side, like the backend's `key_at`. Stored per scan
  surface (`ScanSurface.splits` / `.parts`: key -> marble id or None) via `PUT .../splits`;
  compose (`drawing.parts`) renders each part with `part_alphas` (anti-aliased, sums to the
  surface alpha) and its tile; unlisted parts take the layer's tile, None = no tile. Fix a
  surface keeps a replaced surface's splits.
- `POST /api/rooms/{id}/compose` renders layers of scan surfaces: per surface
  `straighten_alpha`, then `drawing.parts` (split or whole), each with
  `render_surface(..., alpha, plane, ..., offset_mm, covered=OBJECT labels)`; the body's optional
  `skirting` (true when left out; read only with `MARBLE_SKIRTING` on, `skirting.py` above) and the
  answer's `skirting` (`on` / `off` / `none`) beside `image_url`;
  `POST .../scan/surfaces` adds or replaces a hand-made surface (alpha cut by the stored
  labels); `GET /api/rooms/{id}` returns a room with its scan (the room link).
- `slab_edge.py` owns the slab's edge: the seam between a worktop's top and its front
  face (`seam_rows`), the band below it (`band_mask` for exact membership and
  `band_alpha` for the anti-aliased render), the front edge and its straight
  runs (`front_boundary`, `straight_runs`) and the vertical face plane (`vertical_plane`,
  `face_from_boundary`) and **the slab model** (`slab_face`: the band at the
  product's thickness below a front moved out by the overhang, the top's strip in
  front of the photo's edge, and the profile's light from a closed-form ray /
  cross-section intersection - `PROFILES`, `profile_shape`, `profile_tone`). The scan
  uses it for the automatic band (the face plane from the depth, the band at the
  scan's thickness); the manual editor (`drawing.hand_faces`) uses it for a countertop
  the customer drew by hand (the face plane from the selection's
  own boundary, the band at the **product's** thickness). Both paths use the same
  `band_alpha`, so the two cannot drift apart. The fitted face is tilted by a few
  degrees, so the seam **slopes in 3D**: the band is measured from the seam *line*, per
  pixel - one height for the whole arm left the band's top edge wandering up to 17 px
  below the seam (the wobbly line along a worktop). `band_alpha` derives fractional
  coverage from the signed distance to the seam and an analytic local millimetres-per-
  pixel scale (not a masked finite difference, which widened the transition at an arm's
  end), so the straight seam has a one-pixel transition instead of a jagged pixel-centre
  boundary.

## Conventions that must not break
- **The settings file** (`.env.local`, the repository root, gitignored) is read
  in `app/__init__.py` - before any module, because `MARBLE_STORAGE` is
  captured at import. `KEY=VALUE` lines; the shell wins over the file.
  `MARBLE_ENV_FILE` points at another one. A test that spawns a process must
  point `MARBLE_ENV_FILE` at an empty file, or the repository's own secrets
  leak into it.
- Camera frame: x right, y down, z forward, millimetres. `Camera.down` is gravity.
- Quads are `tl, tr, br, bl`, clockwise on screen; plane `u` runs right, `v` runs
  down the quad (towards the camera on floors). `_surface_frame` orients the axes so
  this holds.
- `frontend/src/lib/homography.ts` mirrors `geometry.py` (`rectToQuad`/`quad_homography`,
  `rectangleAspect`/`rectangle_aspect`, `quadIsValid`/`quad_is_valid` incl. the
  `MIN_QUAD_*` constants) and `render.py`'s rotation / `offset_mm` (`offsetMm`) /
  `texture.py`'s staggered offset in `gridSegments`. Change both sides together, or
  the grid preview stops matching the render. Likewise `frontend/src/lib/partition.ts`
  mirrors `partition.py`'s part keys (`keyAt` / `key_at`): stored part tiles are keyed by it.
- Auto quads must pass `quad_is_valid` and stay on screen (`_quad_from_homography`
  shrinks them; one on screen but too thin - a worktop's narrow lip seen nearly
  edge-on - is first grown along its short side, else the surface was dropped
  whole), because `/api/render` rejects invalid quads with 400. The quad only places
  the tile grid: the alpha decides where tile goes.
- Room focal length: `Room.focal_source` is `exif | moge | vanishing | default`;
  only `default` lets vanishing points re-estimate it. MoGe points are only
  consistent with MoGe's own focal, so never mix them with another focal.
- **A change to a table is a revision** in `backend/migrations/versions` (a new
  column, a new table, an index), never an edit to a revision that has run somewhere.
  `tests/test_database.py` fails while the models and the revisions disagree. A
  revision imports only `sqlalchemy` and `alembic`: `migrations/env.py` writes
  SQLModel's own types as the plain ones they are in the database.
- **A time is written with its zone** (`datetime.now(timezone.utc)`): SQLModel's
  `UTCDateTime` refuses a naive one, stores `timestamp with time zone` and gives every
  time back in UTC, whatever the database server's own clock is set to.
- **A slab's edge belongs to the product, not to the room.** `thickness_mm`,
  `overhang_mm` and `edge_profile` are on `Marble`; new products default to a
  square edge, while existing rows keep the profile they were created with. The slab of a countertop is built **when
  the room is composed** (`countertop.build_slab`), not when it was scanned, so one
  room can be shown with a 20 mm and a 40 mm slab. `ComposeLayer` may carry optional
  thickness/overhang/profile as a **room-preview override**; absent those fields
  the product's values are authoritative; a face always takes its top's layer.
  Profiles: `slab_edge.PROFILES` (square, eased, bevel, half_bullnose, full_bullnose),
  mirrored by `products.EdgeProfile` and `frontend/src/lib/edgeProfiles.ts` (parity-tested).
  **Overhang**: `config.EDGE_REFERENCE_OVERHANG_MM` (20) is the photo's own front edge;
  more moves the front out by the difference, less keeps the edge (the photo cannot show
  what is under it) and only shortens the shadow. A slab thinner than the photo's edge
  sits on the platform: the old edge shows below it, shadowed. The scan only keeps the
  geometry of the seam (`ScanSurface.edge`: the top's plane, the face's plane, the
  gravity, the arm's columns and the focal the planes were fitted with).
  The scans made before that was kept (no `edge`) keep the band they were made
  with. The focal in the edge geometry is the **geometry model's**
  own, not the room's (`Room.focal_px` may be the photo's) - the two must not be
  mixed.
- The engine is created once, under a lock (`models.engine`): two requests at the
  same time (a page that loads two lists at once) would
  otherwise both run the revisions ("relation marble already exists").
- Optional ML packages (SAM 2, MoGe, the label models, intrinsic) are imported lazily and
  fail over to the classical path; keep that pattern (`get_segmenter`, `get_estimator`,
  `get_labeler`, `get_decomposer`). No labeller or no MoGe → scan `status: "unavailable"`, manual tools only.
- A tile laid over an object takes the light of the surface around it (`covered`), unless the
  object is at least half the surface (`render.COVER_SELF_FRAC`): then the customer is cladding
  the object (a cistern box, a column) and it keeps its own light. Never for a slab's face
  (`object_is_surface=False`, every `draw` closure passes `surf.kind != "counter_edge"`).
- The scan errs towards objects: an unsure pixel is the object's (a small untiled strip
  is fine, tile on furniture is not).
- **A seller's catalogue is the seller's.** Nobody else sees it: not another
  seller, not a visitor. The admin sees every seller's. `Marble.colour` / `.collection` (migration 0006; "" = not said) are what the seller says a product is, to find it by. `Marble.owner_id` says whose
  a product is, and it is never empty. The session is a cookie (`mv_auth`), so the
  browser never asserts who it is.
- **Nobody but the sellers and the admin uses the app** (the owner's decision,
  `docs/superpowers/specs/2026-12-15-database-design.md`): there is no anonymous
  customer, no customer's own tile, no share link, no saved-tile library and no
  history log. Do not build for a visitor without an account: every route but
  signup, login, logout and health needs a session. **One exception**: the phone that scanned
  the QR on a seller's first screen has no account; its code (header `X-Phone-Code`, 401 without
  a live one) sends one photo to that seller's computer and starts a **visit** (the owner's decision,
  2026-12-22): a guest session of that seller (`AuthSession.guest`, cookie `mv_guest`, `GUEST_HOURS` 2).
  `auth.Guest` is not a `User`: `id` is the seller's (whose tiles), `visit` the session's. A route is
  closed to it (`require_user`: 403) unless it asks for `require_caller`: the tiles' list, the presets it
  may open, upload, the queue, a room, its splits, compose, the surface map. It reaches only rooms with
  `Room.guest_id` = its visit, never the seller's own rooms or presets, and is limited per visit
  (`accounts.guest_limit`). Not the editor, a product, a profile, an admin's page. `test_guest.py` walks
  every route as a guest: a new route a guest may call is added there on purpose.
- **The phone's photo** (`services/phone_upload.py`): `#phone=<code>` is the link in the QR (the hash, and
  the header, keep the code out of the logs; the id the computer asks by is not the code). A code works
  once, ends after `LIFETIME_S` (once more when the phone opens it), and lives with its photo in this process's
  memory (one web process; a restart forgets it). The phone's photo is the request's body, not a form:
  FastAPI reads a form whole before the code is checked. The computer polls every 2 s
  (`hooks/usePhoneUpload.ts`), takes the photo, then DELETEs the link, and uploads the photo itself as if it had
  been picked there, with the phone's `visit`: `create_room` then copies the scanned room to it, and the phone
  finds it at `GET /api/guest/room` (`hooks/useGuestRoom.ts`; the visit's newest room from a photo, never a demo room's copy). The QR's address is the page's own, or
  `MARBLE_PUBLIC_URL` when that is `localhost`.
- **A room is its uploader's** (`Room.owner_id`, never empty): every route that takes
  a room's id looks it up with `scanning.own_room(room_id, user)`, which answers 404
  for somebody else's room (`auth.can_see_room`: the owner, or the admin).
  `scanning.find_room` is the lookup without the check, for the admin's routes and
  the scripts only. Known, left: compose draws the split-part tiles stored in the
  scan (`drawing.parts`) without an owner check of each tile (the room's is checked).
- The files follow the rows: `/files/{kind}/{name}` gives a file only to its owner
  and the admin (`api/files.py`). A render is written to `renders/<room id>/`, so
  its owner is the room's. A route that hands out a file without the check is a leak.
- **No proxy may keep an answer** (`main._no_cache_on_the_way`): `/files` is `private, no-cache`
  (the browser asks again, `get_file` answers 304 when its copy is still good), `/api` is
  `no-store`. Cloudflare keeps every `.jpg` / `.png` without it and would give a seller's photo
  to anybody.
- **A preset is a room** (`Room.preset`: `none` / `seller` / `shared` / `given`, `preset_name`,
  `category`). A seller marks their own room (`POST /api/rooms/{id}/preset`). **The admin's are the demo
  rooms** (`presets.DEMO`): `shared` is every seller's, `given` is for the sellers in `presetgrant`
  (none: a draft). Made from the admin's own upload (`PUT /api/admin/demo-rooms/{id}`), or from any room
  as a copy of the admin's own (`POST /api/admin/rooms/{id}/preset`); `PUT /api/admin/sellers/{id}/demo-rooms`
  says exactly which a seller has. A copy for another owner loses the parts' tiles (`_without_tiles`).
  **Picking a preset never opens the preset**: `/api/presets/{id}/open` answers with a copy
  (`presets.copy_room`: photo, scan with its lighting map, depth points, the models' first
  scan; `Room.copied_from`), so one person's fixes are not there for the next. Only its owner
  reaches a preset as a room; a demo room's photo is the one file of it the sellers who have it get
  (`api/files.py`). A preset keeps its depth points and lighting map everywhere (the bucket,
  the clean-up): starting from it must need no model.
- **What is kept of every room, for the admin only** (`services/room_record.py`, called by
  the compose endpoint, never failing it): `tileuse`, one row the first time a tile is laid
  on a surface of a room (a change of joints or direction is the same tile; the tiles of a
  split's parts are not recorded), and `Room.last_render`, the last finished picture - the
  room's earlier renders and the editor's previews go once they are `GRACE_S` (120 s) old.
  `compose.draw` is the drawing alone (the scripts call it: nothing written, nothing
  recorded); the `compose` endpoint draws, saves and records. A seller has no list of rooms.
- **One room is scanned at a time on this GPU** (`services/scan_queue.py`: `turn`, `ahead`): the upload's
  three model steps run inside one turn, in arrival order, and so does `scanning.remake`. The
  browser sends a `ticket` with the upload and asks `/api/scan-queue/{ticket}` how many are
  ahead. The line is this process's own: more than one worker needs a shared one.
- **The models may be elsewhere** (`MARBLE_GPU=workers`; `here` is the default). Whoever needs a model
  in a request asks `services/gpu.py` (`gpu.segmenter()`, `scanning.scan_upload`, `scanning.remake`),
  never `get_segmenter()` / `get_estimator()` itself: an endpoint that does would load the model into the
  web process. `gpu.work_on_room` / `WorkerSegmenter` put a job on `services/job_board.py` (two lanes,
  `scan` and `clicks`; a worker silent for `LEASE_S` loses its job to the next; this process's own, so one
  web process) and wait; the board also keeps who is online (`Worker`, one per run of the program: `run` is its id) and
  logs who joined, left (`POST /api/workers/bye`, Ctrl+C) or went silent (`Board.check`, every 2 s from `main._watch_workers`)
  and which card did which job; `app/worker.py` (its own program: no database, its files removed after each job)
  takes it through `api/workers.py` (the key `MARBLE_WORKER_KEY`, not a session) and answers with one zip
  (`services/wire.py`; raise `wire.VERSION` when a job or an answer changes shape). **A worker's answer is
  untrusted** (a rented machine): `gpu._checked` lets through only a scan's own file names, the photo's
  size, and surface ids that are plain names. No worker: 503 with a sentence, the loop tools fall back to
  GrabCut, and a slim room is drawn without its points. The worker gets the saved JPEG, not the
  decoded upload, so a scan can differ from a local one by a pixel. The scripts use the local models.
- **A slim room** (`Room.files`: `full` / `slim`; `room_files.slim`, `scripts/slim_rooms.py`)
  has given up its depth points, its lighting map and every render but the last.
  `scanning.find_room` makes them again (`remake`, then `room_files.mark_full`) the first
  time anything asks for the room; without the models it stays slim and is drawn without them.
- **The database holds its own links**: `marble.owner_id`, `room.owner_id` and
  `authsession.user_id` are foreign keys to `user.id`. A test that makes a product, a
  room or a session by hand makes its user first.
- The training corpus is the sellers' own declarations: the size, the finish
  and the sections they set, plus the photo's own `source_px_per_mm`. It is
  captured as the sellers work (`seller_training.py`), never fails a request,
  and only the admin sees it.
- A chosen photo is taken out of the file input (`components/PhotoInput.tsx` does it for
  every photo input: `e.target.value = ""` after
  reading it), so the same file can be picked again.
- Scan files (`storage/scans/{room_id}/`) are written atomically (temp + `os.replace`,
  `scan.json` last); hold `scan.room_lock(room_id)` around any load-modify-save.
  These are thread locks: they do not serialise several server processes.
- Product changes must clear the texture cache (`products.clear_textures()`), or old
  renders persist.
- The behaviour switches and the slab edge's constants live in `pipeline/config.py`, and
  are read when they are asked for (not at import), so a test can set them with
  `monkeypatch.setenv`.
- **A clad object's faces** (`ScanSurface.group`, saved in `scan.json`, returned by `scan_block`):
  stored already straightened (the compose does not straighten them: per face it would open the
  seams), drawn after the plain walls (`drawing.render_key`, used by both sorts: the wall behind must
  not cover them), with `covered=None` (the object is the surface), without the glossy mirror
  image (`reflect=False`: it mirrored the bare wall above the object and bleached the face), and
  lit by `cladding.group_light`: the reference is the object's **largest face**
  (`render_surface(..., light_ref=...)`: each face against its own median made every face equally
  bright; against all the faces together the front came out 1.4 x too bright), times a gain that
  sets the object against the wall it stands on, bounded by `GROUP_GAIN` (an object in the
  window's light before a wall in the shade is 2.5 x its light: unbounded it bleached).
  `/selection` of a face returns the whole object. **A box's faces live and die together**: a
  plain fix of one (the box option unticked) makes the whole object one plain wall. Replacing only
  that face left its siblings under it (the same pixels tiled twice, a ragged seam) and gave it
  the editor's private quad; a scan saved that way is read as that one wall
  (`scan._one_wall_per_refixed_object`). Split lines on a box are not offered.
- **Every wall of a room is in the room's one frame** (`level.py`): scale and gravity from the
  room's depth points, the floor line as the datum. A hand-made wall's saved quad and `offset_mm`
  are what it falls back to without depth, not what it is drawn with. The "width of yellow area"
  a customer types never sizes one wall alone (it made that wall's tiles another size than the
  next wall's) - it sets the **room's scale** (`roomscale.py`, `Room.scale`), which the frames
  are multiplied by when the room is drawn. For a while it did nothing at all on a wall: the
  frame overrode it, and the customer's 1.5 m was drawn as the model's 0.5 m. Where a surface is drawn over another (a clad
  object's faces over the wall behind, a wall over its neighbour's strip), the one below reaches
  `level.UNDERLAP_PX` under the other's edge: where two soft edges only met, a quarter of the photo
  showed through as a hairline.
- The sharpness of a surface is measured against **the slab's own texture, resampled to the
  density the surface is rendered at** (`pipeline/sharpness.py`): a soft marble must not be
  blamed for being soft, and a graphic tile must not be credited for being sharp. A ratio
  above 1 means the *lighting* carries more structure than the tile (the old pattern showing
  through) — that is the `residue` column, not sharpness.

## Frontend behaviour worth knowing
- **The tile scan** (seller page): `components/TileScanner.tsx` renders, `hooks/useTileScan.ts`
  holds the flow, `useCamera.ts` / `useLiveOutline.ts` the camera and its live outline
  (`lib/tileOutline.ts`: a border flood on a 160 px frame, a hint only; the server finds the
  tile again). A photo picked in the form goes through `scan.offer` (the corner editor opens
  only if a tile was found; any failure leaves the plain upload as it was); the camera and
  the scanner's own chooser go through `scan.choose`. The form keeps `corners` and sends them
  with the upload (`photoForm(file, corners)`); picking another photo forgets them. The camera
  keeps the larger of its still and the video frame (`largerPhoto`): the Android emulator's
  `takePhoto()` gave 176 x 144. jsdom has no `PointerEvent` (`tileScanner.test.tsx` defines a
  stand-in) and no canvas (`tileScanFlow.test.tsx` mocks `downscaleImage`).
- **The browser's layers** (`src/__tests__/layers.test.ts` holds them): `pages/` and
  `components/` render and never call the API (they may name its types, and `ApiError`);
  `hooks/` hold the requests and the state they feed (`useRoomView`, `useVisualize`,
  `useSellerConsole`, `useAdmin` are each a page's logic moved out verbatim, the page keeps
  its markup; `useAsync` is busy / error / run written once); `lib/` is pure logic with no
  React (`shell.ts` is the app's own state as one reducer); `api/` is how a request is made
  (`client.ts`: the cookies, a failure as a sentence, `Cannot reach the server.` when there
  was no answer, and a 401 outside `/api/auth/*` signs the page out through `AuthProvider`).
  No page may pass 500 lines. Where this file says a page "keeps" a state (`RoomView` keeps
  its room), the state is in that page's hook: the page is still what stays mounted.
- **Signed out, the bare address is the home page and every other address is the sign-in
  page** (`App.tsx`: `if (!user)`, `lib/shell.ts` `isHome`): nothing but `/api/auth/me` is
  asked for a visitor, and `useLinks` follows a room or tile link only once somebody is
  signed in (so a link opened signed out opens after the sign-in). The home page
  (`pages/Landing.tsx`, `landing.css`, Outfit via `@fontsource-variable/outfit`) has its own
  bar (About Us, Contact Us, Login, Try For Free) and no API call, text left-aligned; its Login
  is `#login`, its Try For Free / Try our visualizer `#signup`. `pages/Login.tsx` + `auth.css` is
  the sign-in and the sign-up on one screen (a frosted panel about the product, the form beside
  it; no top bar; the line under the form switches between the two, `useHash` follows the address). Its background is `frontend/public/hero.jpg` (a neutral
  shows until the file exists). The logo is `public/marmorview-logo.svg`, shown cropped into
  an icon + wordmark lockup by `components/BrandLogo.tsx` (the file itself is never redrawn).
  About Us / Contact Us go nowhere yet (`#`). Signing out lands on the home page.
- **The first screen once signed in** (`pages/Home.tsx`, `home.css`, `components/HomePreview.tsx`,
  `lib/demoRooms.ts`, `hooks/usePresets.ts`; the design is `tile-visualizer-front-page.html`, in the brand
  colours and Outfit): "Let's Transform Your Space", the two steps, *Upload your room photo*, and a live
  before/after preview, then the demo rooms this seller has, by kind of room (`demoTabs`). Picking one opens the
  copy by its room link (`App.openRoom`: the hash, `useLinks` does the rest). A photo starts the room at once: `shell` action
  `startRoom` -> `picked` is the first floor tile (else wall, else countertop; the room view's tray
  changes it) and `start` is the photo, which `useRoomView` uploads once per `start.n` as if it had been
  picked there. With no tile at all it says so and uploads nothing. The step *Try our products in your
  room* opens the tiles (`browse`: `home` false); the logo goes back (`home`); a room link that could not
  be opened says "pick a tile" and shows the tiles (`tiles`). **The QR** (`components/PhoneQr.tsx`, `lib/qr.ts`,
  `lib/phoneUpload.ts`) opens `pages/PhoneUpload.tsx` on the phone (no sign-in) and is shown only while the first
  screen is visible and there is a tile; a touch screen (`lib/touch.ts`) has *Take a photo* in its place. A click
  shows the QR large (`components/Dialog.tsx`, the one dialog: the grout's too). **On the phone** the same `App` runs for the
  visit (`user.role === "guest"`, `id` the visit's): only the room flow (`App` maps every other page to it), without the
  account, the seller's links, *Edit*, *Select it by hand* and the QR. **The photo it sent is never asked for twice**: its
  room opens on the phone by itself once scanned (no button leads away before `PHONE_SLOW_MS`: "See the tiles meanwhile" left the
  one page that waited for it), and the first screen (*Continue with your room*), a tile picked from the list and the used code's
  page all lead to it.
  **Placeholders, not features**: the "Floor detected 98%" chip and the preview's "after" (the same photo,
  un-greyed), whose photos are hotlinked from Pexels.
- **The admin's demo rooms** (`#demo-rooms`: `pages/DemoRooms.tsx`, `hooks/useDemoRooms.ts`, `demo-rooms.css`): a photo is
  scanned into a draft nobody has, *Check and edit* is its room link, a name / kind / *Every seller* saves when changed, and *Who
  has which* ticks rooms per seller. Changes show at once and are sent one after the other from the latest state
  (`change`): a name typed just before its kind was chosen was overwritten by the kind's save.
- **A checkbox is drawn by `styles.css`** (`appearance: none`, white with a thin line in light and dark, the brand's brown when
  ticked): the browser's own is a black square on a page whose system look is dark.
- The room flow (the page id is still `"customer"` in `lib/shell.ts`): `Home` (above), or `Catalogue` (the
  signed-in person's own products; an empty tab links to `#seller`) → `RoomView` (upload,
  scan, compose, chips, `AdjustPanel`) → "Fix a surface" opens `Visualize` with a
  surface to replace; its result goes back through `/scan/surfaces`.
  "Fix a surface" goes straight to the floor (there is only ever one). For walls and
  countertops it **always asks** (the chooser, also with a single wall): a surface's chip
  redraws it, "Add a missing wall" appends one, the cross beside a chip removes it after
  `window.confirm` (`DELETE /api/rooms/{id}/scan/surfaces/{sid}`, `api.rooms.remove_scan_surface`:
  a clad object's faces and a countertop's front faces go with it; logged in
  `training/{room}/removed/`). With one wall the button used to replace it without asking,
  so a second wall could not be added. Two walls the scan found as one: remove it, then
  add each on its own. A layer that named the removed surface goes back to "all".
- **The room view's layout** (`pages/RoomView.tsx`, `room.css`; the logic stays in `hooks/useRoomView.ts`): the photo
  with its tools on the left, the tiles on the right. Above the photo `RoomToolbar` (back to the products, *Edit* =
  "Fix a surface", *Split*, and at the right *Download*, *Change room* = the first screen, *Menu*); the photo is
  the before / after slider with a full-screen button (`hooks/useFullscreen.ts`: the browser's own, else the frame
  stretched over the page, Esc to leave) and a round upload button; under it `RoomBar` (the section's tile, *Reset*
  = every tile off, *Grout*). *Grout* opens `GroutMenu` (gap slider 0-20 mm + the 25 colours of `lib/grout.ts` + any
  colour; a continuous slab has none). The *Menu* holds what is left: `AdjustPanel` (pattern, direction, skirting, a
  countertop's slab edge: no joint fields any more), remove the tile, take a photo, save / start from a saved room,
  the admin's benchmark. On the right `TilePanel`: the Wall / Floor / Countertop tabs (a dot where a tile is laid),
  surface chips and the split controls (`SplitPanel`), a search (`lib/tileList.ts`: name, finish, size), a sort (new
  first is the server's order) and a list / grid switch. The list / grid choice and the tiles used last (`Recently used` row, `lib/recentTiles.ts`) are kept
  per signed-in person in `localStorage` (`hooks/useStored.ts`: `mv.tileView.<id>`, `mv.recentTiles.<id>`). *F* opens the
  photo full screen and back (`lib/keys.ts` `fullscreenKey`: not while typing); *Menu* has *Copy room link*. No cart, company, applied products, layout or compare
  buttons: the compare is the slider that was there.
- **A tile per wall** (`lib/surfaceTiles.ts`, pure; `useRoomView` keeps `tiles`): each kind has `all` (the tile of every
  surface with none of its own) and `own` (surface target -> its tile, or `null` = left bare). *All walls* selected: a pick
  lays one tile on all of them and drops the walls' own; a wall selected by its chip: the pick, the grout, the pattern and
  *Remove the tile* are that wall's only (a change made on *All walls* changes that one thing on each wall and keeps the
  rest). Selecting a chip never draws again. `composeLayersOf` groups equal tiles into one layer (the server takes 20,
  `ComposeIn.layers`); the room link keeps them per wall (`storeTiles` / `restoreTiles`, the old links still open); another
  photo drops the walls' own tiles (`forNewRoom`), a removed wall takes its own with it (`forScan`), one fixed into a box
  (or back) keeps it under its new id (`carryTile`, by `ScanPatch.replaced`). A tile picked on the products page goes where
  the buttons say too. `AdjustPanel` / `GroutMenu` hand on only the setting that was touched, also when it is the value
  shown: what the walls do not share (`differing`) reads "Varies". A bare surface cannot be split (the mode closes).
- **Which wall is which** (`components/SurfaceHover.tsx`, `hooks/useSurfaceMap.ts`, `lib/surfaceMap.ts`): the mouse over the
  photo, or over a surface's chip (`SurfaceChips` `onPoint`), tints that surface and shows its name; it changes nothing and
  takes no press. What is under the mouse is the room **as it is drawn**: `GET /api/rooms/{id}/surface-map` (`api/compose.py`,
  `drawing.surface_map`) is one grey PNG, 900 px on its long side, every pixel the surface seen there with every surface laid
  (the plain walls and the floor by `drawing.drawn_room`'s outlines, a later surface over an earlier one; the value is the
  surface's place in the scan's list + 1, times `MAP_STEP` 8, mirrored by `lib/surfaceMap.ts`'s `masksOfSeen`). It was made
  from the scan's raw masks: the line around a wall then wobbled where its tile's edge is straight. The hook loads it as a
  picture at its own size (a browser that shrinks it mixes the values), 120 ms after the scan's version last moved; a device
  without hover never asks for it.
- **Light and dark, with glass** (`theme.css`, last in `main.tsx`; the colours are variables in `styles.css`): `data-theme`
  on `<html>` is `light` or `dark`, set before the first paint by the script in `index.html` and after that by
  `hooks/useTheme.ts` (the `ThemeToggle` in the top bar; kept in `localStorage` as `mv.theme` on the device, not per person;
  nothing chosen = light, whatever the system's look: the owner's decision, 2026-12-22). Dark colours live only under `:root[data-theme="dark"]` (no
  `prefers-color-scheme` rule: add a colour to both blocks). Cards and bars (`.panel`, `.card`, the room's toolbar / bar /
  dialog, the top bar) are `--glass` over soft colour pools (`--wash-*`) on the `body`, with `backdrop-filter`; a pop-up
  inside a glass bar (`.menu-pop`) is nearly opaque, because a blur inside a blur shows nothing. The first screen
  (`pages/Home.tsx`), the home page and the sign-in page have palettes of their own and stay light; the toggle is hidden on
  the first screen.
- **A view follows what it shows** (the class of bug behind "the second room still shows the
  first"): `RoomView` keeps its room in its own state and stays mounted, so a link to another room
  starts a new one (`restore.n` of `lib/shell.ts` is its `key`; fed to the mounted one, the new room was
  ignored); the catalogue (`hooks/useCatalogue.ts`) is read again whenever the signed-in person changes
  (`useEffect(refresh, [refresh, user?.id])`: read once, a seller who signed in saw the visitor's
  empty catalogue, and the next visitor saw the seller's tiles); `RoomView`'s layers take the fresh
  product when the catalogue is read again; the admin's lists show each as it arrives. A state copied
  from a prop or the server needs a key or an effect that follows its source.
  Why a link could not be opened is said by `useCatalogue`'s `setNotice`, kept apart from the
  catalogue's own read error: reading the catalogue again (it is, once the signed-in person is
  known) wiped the reason and left an empty page. The notice lasts until the address changes or a
  tile is picked. A room link the admin opens with no product of their own takes one of the
  sellers' (`useLinks`: the admin page's *Open*; `roomLinkNotice.test.tsx`).
- **Deleting**: the cross (`components/DeleteCross.tsx`) in a card's corner, always after
  `window.confirm`. The admin's page: a room (`DELETE /api/admin/rooms/{id}`:
  photo, depth points, scan, its selections and its fine-tuning log; the benchmark keeps its own
  copy) and a product. The seller's page: their own product (*Delete*).
- **Shortcuts** (`keys.ts`): `undoRedoKey` reads Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z (Cmd on a Mac) for
  the editor and the split editor; `isTyping` leaves the keys to a field that takes text only - a
  checkbox or a slider keeps the focus after a click, and stopping for any `<input>` made Ctrl+Z
  dead after ticking "Snap to edges".
- Fix a surface on a wall has the checkbox "This is a box or pillar: tile every side" (sends
  `clad: true`; ticked when the surface fixed is a box's face, `cladInitially`). In RoomView a box's
  faces are one chip, "Box 1" (`surfaceGroups.ts`: `surfaceTargets`, target id
  `group:box-1`, kept in the room link); "All walls" includes them. When a clad save came back as one
  surface, RoomView says why (`scan.clad.reason`).
- `AdjustPanel` adds a countertop-only slab-edge preview: thickness and overhang
  steppers (5 mm steps, presets; a typed value is a draft committed on blur / Enter and
  clamped) plus the five profiles. `RoomView` sends them as optional `ComposeLayer`
  overrides and keeps them in the room link; the catalogue product remains the
  permanent default.
- Seller flow (`SellerConsole`, at `#seller`, `shop.css`): "Explore our Products". On the left `Filters` (section, finish and
  the sizes the catalogue has, `lib/shopFilter.ts`; no brand / collection / colour lists: the data has none), above the
  cards a search (name, finish, size); a tile in more than one section is listed under each. **The form for a tile is in a
  drawer from the right**: the round plus button (bottom right, `aria-label="Add a tile"`) opens it empty, a card's *Edit*
  opens it with the product; it closes by its cross, Esc, *Cancel* and after a save (what it saved is said on the page, with
  *Show it*). Closing drops what was typed. The drawer (z 60) is under the tile scanner (z 70). *See it in a room* on a
  catalogue card links `#tile=<id>`, which the App opens in the room view (`restore.ts`'s `tileLink` / `parseTileLink`).
  *Your account* is the sandwich button in the top bar on **every** signed-in page (`components/AccountMenu.tsx`: the
  profile, the password, *Sign out*; there is no separate *Sign out* button in the bar). A product also has a **colour**
  (one of `lib/colours.ts` = the server's `products.COLOURS`, or none: round swatches in the form, tap again to take it off)
  and a **collection** (free text, at most 60 characters, with the catalogue's own names offered); both are filters
  (only the colours and collections the catalogue has are offered) and are searched with the typed words.
- The admin's page (`Admin`, at `#admin`): every seller (with what they uploaded,
  and a button to deactivate them or make them an admin), the rooms (`components/AdminRooms.tsx`, `hooks/useAdminRooms.ts`: first who uploaded some, `/api/admin/room-sellers`;
  a name is the address `#admin=<user id>`, so Back from a room returns to that seller, and shows `/api/admin/rooms?seller_id=`;
  *Open* links `#room=<id>`. `RoomTick` on each photo is `BenchmarkButton`'s add / remove: green = saved, amber =
  `changed_since`, left out of the training until ticked again; `held_out` = in a `scripts/*_holdout.json`, never trained on), every product with whose it is, and the
  training corpus's summary. The rooms load on their own (a failure there does not empty the
  page). `BenchmarkButton` (RoomView, admin only) asks the status again whenever the
  room's scan changes.
- **The model check** (admin only; the room view's *Menu*, "Model check: the label model against our scan"):
  `GET /api/admin/rooms/{id}/label-check` (`services/label_check.py`) compares, per kind (floor, wall, countertop),
  what the label model called it (`classes.png` folded with `labels.class_lut`, the class names from the model's
  cached `config.json`; an older scan without `classes.png` falls back to `labels.png`, `source: "scan-labels"`)
  with what the scan tiles as it (`drawing.seen_places`, the hover's map at full size; a `counter_edge` counts as
  countertop). The numbers are at the photo's full size. `components/LabelCheckView.tsx` paints the kind under
  the mouse (or the row clicked) light orange for the model only, light blue for ours only, stripes for both
  (`lib/labelCheck.ts`), and the panel under the photo names the model's class under the mouse.
- The top bar (`components/TopBar.tsx`) on every page while signed in: the logo's icon (to the first
  screen), the company's name (`shop_name`, else the person's name, else the email), the page's links,
  and at the right the theme toggle, *Open Digital Showroom* (a link to `#seller`: the seller's page, so there is no
  "Your catalogue" link on the room page) and the account's sandwich button (its menu has *Sign out*), on every page;
  **on the seller's page** *Go to Visualizer* (to the first screen, like the logo) takes the place of *Open Digital Showroom*
  (and there is no *Customer view*); signed out it is the app's name alone (the
  page under it is the sign-in page). **The bar is frosted glass** (`position: sticky`, `backdrop-filter`),
  **hidden while the page is scrolled down and back on the way up** (`hooks/useHideOnScroll.ts`: 6 px of
  jitter ignored, always shown near the top and while something in it has the focus; it also keeps
  `--bar-h`, its height, on the page). On the first screen the bar is light glass whatever the colour
  scheme, and `main.home-main` has no padding or max width: the hero fills the window (`min-height:
  100svh`) and slides under the bar.
  The form shows the slab's edge (thickness, overhang, edge profile) only when
  the tile is offered for **countertop**; thickness and overhang are numeric
  steppers (direct entry preserves fractional millimetres) with common presets,
  and `EdgeProfilePreview` shows the schematic cross-section. The fields travel
  with the product. New products default to a square edge; existing rows
  keep their profile. The editor's render request carries the `surface` it drew,
  because only a countertop has a slab's face.
- Loop tools start as Points with *Snap to edges* off (the owner's default, 2026-12-26: the shape is used exactly as
  drawn). They draw a freehand Circle or Points (`draft` in Visualize, closed by tapping the
  first point / Finish shape). The editor canvas fits the screen height (no scrolling on
  phones, where its `touch-action: none` would block it).
- **The editors on a phone** (CanvasEditor, SplitEditor): one drawing pointer at a time; a
  second finger drops the gesture (nothing is sent) and pinch-zooms / pans the view
  (`useZoom` / `ZoomBox`, maths in `lib/scale.ts`: a CSS transform, so `getBoundingClientRect`
  mapping stays exact; "Reset zoom"). `pointercancel` discards. A finger moves the quad's
  corners only with the *Corners* tool (a mouse still grabs them with any tool); Click fires on
  release with an Include/Exclude switch; split lines also draw press-drag-release. While an
  edit is in flight the canvas is locked and says so. The canvas is two layers: the photo, and
  everything else redrawn once per frame. The tool row sits above the canvas (sticky on phones).
- **Phone CSS**: `@media (pointer: coarse)` in styles.css gives 40 px tap targets, 16 px fields
  (iOS zooms into a smaller one) and round 40 px crosses at any width; hover colours only under
  `(hover: hover)`. Editor and seller rules live in `editor.css` / `seller.css`, imported in
  `main.tsx` after styles.css. A portrait phone keeps the room photo sticky at 46svh above the
  tray; a phone on its side puts the panel beside the photo. BeforeAfter takes the pointer itself
  (`touch-action: pan-y`: a vertical swipe scrolls, a sideways drag moves the divider).
- **Requests time out** (`api/client.ts`): 60 s, or 180 s for a FormData upload, then a plain
  sentence. Photos are read by `lib/image.ts` (createImageBitmap, else `<img>` + canvas; a
  seller's photo over 4096 px is sent as an upright 4096 px JPEG, `shrinkForUpload`).
- Signing in or out resets the room view (shell action `signedInChanged`): the next
  person to sign in on that phone sees none of the last one's room or tiles.
- Fix mode starts from the scan outline (`/selection`) with the Add tool; each edit pushes a
  history entry (Undo pops it onto a redo stack, Redo / Ctrl+Y brings it back, a new edit empties
  it; `editHistory.ts`, client-side). The *Dot size* slider (`dotScale`, 30-150 %, remembered in
  `localStorage` as `mv.dotScale`) scales every editor dot and its grab radius (`grabPx`, at least
  6 px), so a corner no longer steals taps in a tight spot. Add / cut / edge keep the current quad and size;
  click and redraw adopt the new auto quad. One selection request at a time (`editing` ref):
  each loop edits the previous result's `mask_id`. The Edge tool (`EditTool` "edge", not a
  `LoopMode`) is press-drag-release in CanvasEditor (`onEdge`) → `api.segmentEdge`; Circle /
  Points and Snap apply only to loop tools (`loopTool` in Visualize).
- RoomView's Split mode (`SplitEditor`): the surface alpha from `/files/scans/{room}/{id}.png`,
  tap-tap draws a line, parts tinted/numbered client-side (`partMap`); with a part selected
  the tray sets that part's tile. Adding a line copies each part's tile to both halves
  (`partsAfterAdd`); removing one merges halves, keeping a tile both had, else the main tile
  (`partsAfterRemove`). Lines snap to the surface's u / v direction within 6° (`snapLine`,
  via the quad's homography). In the Draw tool two faint dotted guides show the surface's middles, up-down and across
  (`lib/halfLines.ts`: half-way on its plane, not in the picture, over what is seen of it, specks left out; fainter where
  something stands in front); a line drawn or dropped along one within 12 px (a finger 20; never over a twelfth of the surface, so a third stays a third) goes onto it (`snapToHalf`,
  before `snapLine`). They are never saved. Lines are drawn with an end handle each and are draggable (an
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
  clears the measurement. `Visualize` remembers whether the customer set it (`widthSet`: typed or
  measured; a new automatic estimate resets it) and sends `width_set: true` with the save and the
  preview: only then is it a measurement, and it sizes the whole room (`roomscale.py`). The field
  shows the room's scale, so after a measurement every surface opens with its measured size.

## Testing
- `tests/people.py` makes the people in the tests: a seller, another seller, the
  admin, an anonymous visitor - each a client of its own, so each has its own
  cookies (that is what makes the isolation tests mean something).
  `tests/conftest.py` lifts the rate limits and lowers the password rounds.
- **A test that uses the database asks for the `database` fixture** (`conftest.py`): an
  empty schema of its own in `MARBLE_TEST_DATABASE_URL`, dropped when the test ends,
  with `MARBLE_DATABASE_URL` pointing into it (also for a process the test starts).
  `conftest.py` takes the developer's own `MARBLE_DATABASE_URL` out of the environment
  before any test runs, so without the fixture there is no database at all
  (`RuntimeError: MARBLE_DATABASE_URL is not set`). `test_database.py` has the address,
  the revisions against the models, the server's start, and what the second revision
  does to a database of before (the dropped tables and the visitor's rows go).
  `test_bucket.py` (the store, a product's photo mirrored and fetched back) and
  `test_room_files.py` (a room pushed, pulled, forgotten; through the app) use the `bucket`
  fixture: S3's protocol answered in memory (`moto`); `conftest.py` takes every `MARBLE_S3_*`
  of the developer away. `test_presets.py` (a seller's and a shared preset, the copy, the
  tiles recorded once, the last picture, the admin's rows), `test_demo_rooms.py` (who has which, the copy without tiles), `test_guest.py` (the phone's visit, every route
  walked), `test_phone_upload.py` (the QR's code: one photo, one
  seller, its end), `test_scan_queue.py` (the line,
  with threads) and `test_many_rooms.py` (an upload that waits and is told how many are
  ahead, the paged list, a slim room and the clean-up command).
- **Do not change the revisions under a running test suite**: Alembic reads
  `backend/migrations` from the disk every time an engine is made, so a run that started
  before a new revision was written fails every insert the old models make.
- `tests/test_tenancy.py` is the isolation matrix: two sellers, every endpoint
  and every photo in both directions, plus a guard that walks the OpenAPI paths
  and fails if any route but signup, login, logout and health answers an anonymous
  caller with anything but 401/403; and a room walked the same way (another seller
  gets 404 on every route that takes its id). `scripts/audit_isolation.py` does the same
  over real HTTP. `test_auth.py`, `test_files.py`, `test_seller_training.py`,
  `test_create_admin.py` and `test_env_file.py` cover the accounts, the file
  chokepoint, the corpus, the admin bootstrap and the settings file; `test_backup.py`
  the backup (it needs Postgres' own `pg_dump` / `pg_restore`). `test_job_board.py` (the jobs, with a
  clock of its own, and the zip) and `test_workers.py` (the real worker loop in threads against the app:
  an upload, a click, a worker that vanishes, no worker, the key, answers that are no scan).
- `tests/synthetic.py`: `make_room()` (older flat scene, matches
  `samples/rooms/synthetic_room.jpg`) and `Scene` (ray-cast room with pitch, roll,
  yaw, focal, camera height, tiled floor + wall, true 3D points, optional cast `shadow`
  with its true `light`). Geometry changes
  should be checked against `Scene` ground truth in `tests/test_geometry.py`.
- API tests force `MARBLE_SEGMENTER=classic`, `MARBLE_GEOMETRY=classic`,
  `MARBLE_LABELER=off` and `MARBLE_INTRINSIC=off` (`conftest.py` sets the last for
  every test: the code's default is on) and reset the
  module singletons, so they never load GPU models; the shading tests set
  `MARBLE_INTRINSIC=auto` and stub the decomposer;
  scan tests stub `labels.get_labeler` / `depth.get_estimator` with a `Scene`'s true
  labels and points. `objects.refine_objects` takes the refiner as an argument
  (tests pass `ClassicRefiner` or a fake SAM).
- Timing / real-photo check: `backend/scripts/bench_scan.py` against a server on a
  spare port (e.g. 8010, `MARBLE_STORAGE` and `MARBLE_DATABASE_URL` pointed elsewhere)
  with its log in a file;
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
  the ordinary render (the slab edge on, a new product's slab); every other variant
  (`render_cases.VARIANTS`: `edge-eased`, `edge-half-bullnose`, `edge-thick-overhang`,
  and `edge-off`, the edge-lighting rollback) has a folder of its own, for the scenes
  with a countertop face (the `l-kitchen` scene is an L-shaped worktop).
  `tests/test_reference.py` renders the same ray-cast scenes (`tests/render_cases.py`)
  and compares them **pixel by pixel**. `freeze` never deletes a variant that is no
  longer listed. Any change
  to `render.py`, `layout.py`, `coverage.py` or `scan.py` that moves a pixel
  fails that test. When the change is deliberate, re-freeze with
  `scripts/freeze_reference.py --update` and say so in the commit; the images
  are the record of what the renderer did.
- `test_faces.py` (a ray-cast box, `Scene(obj=...)`, and a stepped one, `obj2=` a ledge beside
  it; `Scene.obj_axis` / `obj_box` are the true face of every pixel: three faces within 3 deg, the
  partition, the seams on the true edges, a flat wall and a bent wall are one plane, a plate on a
  face, noisy depth, missing depth, a concave corner, a face without a quad, a ledge as a step
  with its own top, an inside corner's straight seam, a small top in a big selection, the
  selection's rim, faces squared to gravity, a narrow pilaster in a corner keeps its front, a
  narrow face between two neighbours is not a fixture on one); the clad API tests in `test_api.py` (`_box_room`:
  the faces saved as one group, the grid origin on the box's corner and the floor line, the
  fallbacks, replace the whole box, the compose order, the closed hairline, `cladding.group_light`);
  `frontend/src/__tests__/surfaceGroups.test.ts` and `cladCheckbox.test.tsx`, `fixChooser.test.tsx` (one wall: fix / add / remove; the floor goes straight in);
  `surfaceTiles.test.ts` / `wallTiles.test.tsx` (a tile per wall, the layers sent, the link), `surfaceMap.test.ts` /
  `surfaceHover.test.tsx` (what is under the mouse, its name), `halfLines.test.ts` (the middles of a slanted wall, the snap);
  `staleViews.test.tsx` (a second room link opens the second room; the catalogue follows who is
  signed in), `adminDelete.test.tsx` (the crosses ask first), `keys.test.ts`; the delete endpoints
  in `test_benchmark.py` (a room: admin only, everything made from it goes).
- `test_band.py` (the rim re-toned: the rim takes the tile's tone and keeps the room's light, nothing
  to do returns the image itself, an unlaid worktop keeps its photo, a thin object between a laid
  and a bare wall, a light tile on a dark and on a black wall, tile laid over an object (all or
  part) is left alone, the band's own ring / weight, the switch); `test_api.py` has the compose
  with the band off by default (no object pixel touched) and switched on (inner pixels untouched).
- `test_pieces.py` (a wall is one wall: the piece in the next wall's doorway goes with its soft edge, a wall a pillar cuts
  in two stays, the floor's tile cuts off too, the ceiling, a worktop and a clad box do not, a crack of photo is no way
  through, a speck, the order of the walls, what the rule leaves has nothing apart, the scan's switch and its failure; the
  room drawn with every wall whole, a person's wall left alone, the surface map; no crack between two walls after
  straightening, two soft edges that only meet, the floor under a closed crack, `MARBLE_CLEAN_SEAMS=off`); `test_api.py` has the surface map (the room as
  `drawn_room` draws it, 409 without a scan), `test_tenancy.py` its 404 for another seller.
- `test_room_scale.py` (the room's one scale: a width typed on a wall, the floor or a countertop
  draws every surface at that scale - measured as mm per pixel of the planes `render_surface` gets;
  a width nobody typed moves nothing; the slab's thickness follows the scale; a width far from the
  photo is refused; the rooms fixed before the scale existed; no depth; the editor's preview; the
  migration; the floor measured on the room's own floor), `frontend/src/__tests__/widthSet.test.tsx`
  (the save says `width_set` only when the customer typed).
- `test_level.py` (two walls at a corner, one saved 15 % too large: a joint is at the same height
  on both, the grid starts on the corner, a scanned wall is in the same frame, a leaning wall is
  held upright; the strip between two walls is closed, not between scanned walls, not over an
  object; the seam is the corner of the planes, watertight, and only for walls that form one; a wall
  with a doorway at the corner takes nothing beside it).
- `test_slab_edge.py` (the slab's edge: the seam's straightness, the anti-aliased
  band, the band's thickness, the light on the band, the corner's crease, the
  shadow, and a countertop drawn by hand), `test_sharpness.py` (the sharpness
  metric itself: 1.0 on an unblurred texture, ordered by the blur),
  `test_product_fields.py` (the product's edge fields, their limits, the
  migration, the band following the product's thickness, and every profile reaching
  the render), `test_countertop_bugs.py` (the countertop bugs, each reproduced: the
  thickness capped at the photo's edge, the overhang that moved nothing, the profile
  that never showed, the L's second arm left bare, an arm the labeller called
  "cabinet" joining its worktop while the sink beside it is not grown into, a basin /
  toilet as a countertop, the scan's version and the rescan's guards),
  `test_benchmark.py` (the benchmark's numbers and its label / after-label split, a
  `--run` that writes nothing of the room, the admin-only endpoints, the rooms list),
  `test_model_memory.py` (the GPU memory: Marigold's text encoder off the GPU, MoGe on
  it only while it runs, the startup preload).
- The split editor's gestures are in `splitEditorGestures.test.tsx`; its Undo / Redo has no unit tests: check it in
  headless Edge (draw, drag an end past the other, Ctrl+Z / Ctrl+Y). The frontend
  has vitest (`frontend/src/__tests__/`) for the maths it reimplements and for the
  seller page's catalogue (`sellerConsole.test.tsx`: the requests it makes, nothing
  else is mocked), the top bar and the sign-in page a signed-out visitor gets at every
  address (`app.test.tsx`) and the admin's
  benchmark button (`benchmarkButton.test.tsx`); `backend/scripts/make_parity.py` writes the backend's own answers as
  fixtures (`frontend/src/__fixtures__/parity.json`), so `homography.ts` and `geometry.py`
  (and `partition.ts` and `partition.py`) cannot drift apart unnoticed.
- **The structure's nets** (they exist so files can be moved safely):
  `test_compose_reference.py` drives the real `POST .../compose` on four ray-cast rooms
  (three layers, a split wall, a clad box, a measured room) and compares pixel by pixel:
  `tests/reference/*.png` never call `api.compose.compose` (`render_cases.py` has a loop of its
  own, with `services/drawing.py`'s render order and helpers imported). `test_routes_fixture.py` keeps
  `frontend/src/__fixtures__/routes.json` true, and the browser's `apiContract.test.ts`
  checks every call against it (a PUT sent to a PATCH route was a live 405);
  `apiMethods.test.ts` / `apiErrors.test.ts` / `errorBoundary.test.tsx` pin the method,
  the readable 422 (`detailMessage`) and the fallback page. `test_script_imports.py`
  reads every `scripts/*.py` (without running it) and fails when a script imports a name
  the app no longer has. `test_tenancy.py`'s session guard probes every method of every
  route but the four open ones and fails if it finds fewer than 33.
  `test_names.py` reads every module under `app/` with `symtable` and fails on a name no
  statement binds (there is no linter, and a moved helper would fail only when its line ran);
  in `app/api`, `app/services`, `errors.py` and `products.py` it also fails on an unused import
  (one hidden by a local of the same name too). `test_layers.py` holds the layers: a service
  never imports `app/api` or `app.main`, the pipeline never imports `fastapi`. `test_errors.py`
  pins the one handler: an unplanned exception is logged and answered 500 `{detail}`, an
  `HTTPException` and a 422 are as they were.
- **The real rooms are the acceptance.** `scripts/diagnose_top.py --room <id>
  --marble <id> --matrix` measures the sharpness (against the slab's own
  texture), the edge's straightness, the band's height and the top/band
  contrast, and writes the images and the numbers to `storage/diag/`. The
  results are in `docs/e1-sharpness.md` (what makes the countertop soft) and
  `docs/acceptance-countertop.md` (the acceptance). The side by side with a
  reference island is a **human** check: the numbers cannot judge it.
- `/files/{kind}/{name}` is a route (`api/files.py`), not a static mount. The API
  fixtures monkeypatch `storage.ROOT` to `tmp_path`: check the files on disk
  (`storage.root() / "tiles" / ...`) when a test is about what was written.
- For UI checks there is no committed browser driver; headless Edge via
  `playwright-core` (`channel: "msedge"`) works on this machine. On portrait photos give it a
  tall viewport (or scroll the canvas into view) and wait for `.scan-overlay` to go before
  tapping the canvas; the surface chips are `role="radio"`.

## Gotchas
- Python `Path.read_text()` defaults to cp1252 here; pass `encoding="utf-8"` (the
  README contains non-ASCII characters).
- **`api/editor.py` has an endpoint named `render`** (`POST /api/render`), so the
  `render` *module* cannot be imported under that name: import the functions
  (`from .pipeline.render import edge_lighting, local_scale, render_surface`).
- `backend/storage/` (uploads, renders, scans, geometry cache) is gitignored dev
  data; test runs add rooms there. The rows are not in it: they are in Postgres, so
  `MARBLE_STORAGE` alone no longer names a whole data set.
- **The rate limits are per process.** The buckets live in the module, so with
  more than one worker each has its own; a deployment behind a load balancer
  needs a shared limiter (Redis) to make the limit mean what it says.
- **Env vars have three lifetimes.** Read per call (`monkeypatch.setenv` works):
  everything in `pipeline/config.py` (`BAND`, `FLOOR_RECLAIM`, `WALL_MERGE_GUARD`, `BENT_WALL_MERGE`, `WALL_TOPS`, `SEAM_ENDS`, `LATE_WALL_CAP`, `WALL_CROSSINGS`, `PILASTERS`, `WALL_MIN_BAND`, `WALL_LEFTOVERS`, `WALL_PIECES`, `CLEAN_SEAMS` and `SKIRTING` among it), plus `INTRINSIC`, `STRAIGHTEN`, `EDGE_REFINE`,
  `LABEL_FOLDING`, `LOG` and `NO_COLOR` (at start-up only), the training logs, the rate limits, `ALLOWED_ORIGINS`,
  `SECURE_COOKIES`. Captured at import (restart): `STORAGE`, `MOGE_MODEL`,
  `LABEL_MODEL`, `SAM_MODEL`, `WORKTOPS`, `PROMOTE_COUNTERS`.
  Latched on first model load in a singleton (a failed load is never retried;
  restart): `GEOMETRY`, `LABELER`, `MOGE_PARK`, `MOGE_REVISION`, `DA3_RES`, and the intrinsic decomposer itself.
  `DATABASE_URL` is read when the engine is made (the server's start) and kept: restart.
  The bucket's `S3_*` are read per call.
- **MoGe-2 loads a pinned commit** (`depth.DEFAULT_MOGE_REVISION`, the MIT release), never the
  repo's `main`: on 2026-12-11 the author emptied `Ruicheng/moge-2-vitl-normal` (moved to
  `microsoft/moge-2-vitl-normal`, CC BY-NC-SA 4.0, the same file) and `main` answered 404, so
  every upload lost its depth and its scan ("MoGe-2 unavailable"). `test_moge_weights.py`.
- **The tile under the band is a local mean, not its pattern.** `band.retone` re-tones the rim
  to the Gaussian mean of the laid tile near it, so a joint or a vein that crosses the band is not
  continued there (a plain tile shows a smooth strip, a patterned one loses its lines for a few px),
  and a pixel that is really the object takes a little of the tile's tone at its outer 3 px
  (`INSIDE_PX`). Rendering the tile itself under the band is left for later; see
  `docs/acceptance-edges.md` for what the crops show (the reason the band is off by default).
- **The GPU is 6 GB and shared by four models.** When they overflow it, Windows pages
  GPU memory into system RAM instead of failing: nothing errors, Marigold just goes
  from 2.5 s to 16-90 s per photo. So MoGe waits on the CPU between photos
  (`depth.MogeEstimator.park`) and Marigold's text encoder leaves the GPU after
  embedding the empty prompt. The server preloads all four at startup
  (`main._preload_models`, `MARBLE_PRELOAD`; off in the tests). A test process that
  touches CUDA competes for the same card: time uploads with no tests running.
- The backend mounts `frontend/dist` only if it exists at import: build once before
  the first server start; later builds are served without a restart.
- Limits: product thickness 12-100 mm (default 20), overhang 0-40 mm (default 20),
  profile one of `slab_edge.PROFILES` (migrated legacy rows keep `eased`). Compose takes
  at most 20 layers (one per different tile), each surface once, only products offered for that surface kind;
  edge surfaces cannot be split. A hand-drawn countertop gets a slab face only with
  MoGe geometry (`drawing.hand_faces` returns nothing without it).
- **Worktops the labeller did not name** (`layout._worktop_planes`) come only from
  objects whose class is worktop-like (shelf, cabinet, ...: `labels.WORKTOP_LIKE_NAMES`)
  and never from a fixture (sink, toilet, stove, ...: `FIXTURE_NAMES`), when the label
  model gives its classes (`label_full` -> `ClassHints`; a labeller with only `label`,
  like the test stubs, keeps the old behaviour). A candidate must also be at least
  600 x 250 mm on its plane, and one solid piece of it must fill the rows (strays at
  the same height are dropped). A fixture is never relabelled countertop. Coplanar
  counters merge only when joined through countertop/object pixels and within 1 m.
  A counter the labeller named only in part grows over the worktop-like objects on
  its own fitted plane that touch it (`layout._grow_on_plane`, in `_fit_counters`: an
  L's other arm or the lip beside a sink called "cabinet"); never over a fixture (the
  sink stays the worktop's hole), and nothing without the label model's classes.
- **An L-shaped worktop**: each face competes for pixels only along its own arm's
  columns (`coverage._face_columns`; a face's plane taken as infinite stole the other
  arm's top). After the merge, `layout._shape_arms` cleans each arm's columns, grows it
  along its seam (a lens-bent end) and clips both arms at their corner.
- **Two kinds of millimetres.** Everything fitted or stored from the depth model is in the model's
  mm (points, `scan.json`, `ScanSurface.edge`, the scan block's `width_mm`); products and what the
  customer reads or types are real mm; `Room.scale` converts, in `api.compose.compose`, `/api/render`
  and `selections.selection_block` only. Never fit on scaled points, and never draw a surface from the scan
  without `roomscale.scaled_scan`. The diagnostic scripts (`countertop_acceptance.py`,
  `clad_acceptance.py`, `diagnose_top.py`, the benchmark) work in the model's mm: a room a
  customer measured is drawn there at the model's scale.
- `RoomGeometry.points` is a strided grid (~400 samples per side max) with a `valid`
  mask: `points[i, j]` is photo pixel `(j * stride, i * stride)`.
- The quad corner threshold is the backend's 4° `MIN_QUAD_CORNER_SIN_SHALLOW` on both
  sides (a worktop seen edge-on is a legitimate thin rectangle); `make_parity.py`
  brackets it, so a stricter browser constant fails the parity test.
- Reference tests skip missing images, so keep every variant's folder committed (the
  edge variants exist only for `kitchen`, `l-kitchen` and `portrait`). The harness clears only
  `SLAB_EDGE`, `GLOSS`, `SHADING_MODE`, `MIP`; scan-time flags can still move pixels.
- The owner comes from the session, never the request (`owner_id` in a body is
  ignored). Compose, `/api/render`
  and the split editor may only use a product the caller may see.
- The session cookie means `allow_origins` cannot be a wildcard. The admin deletes a room with what was made from it
  (`DELETE /api/admin/rooms/{id}`, its renders too).
- `export_training.py` copies customer room photos into datasets: treat retention and
  privacy explicitly. There is no `LICENSE` for the
  product code - see the README's model-licence section before a commercial deploy.
- Diagnostic scripts write to the server's database and storage (`bench_scan.py` adds
  products, `diagnose_top.py --rescan` replaces a scan): point `MARBLE_DATABASE_URL`
  and `MARBLE_STORAGE` elsewhere when that matters.
- First MoGe-2 use downloads ~1.3 GB of weights and takes ~90 s to load; OneFormer
  Swin-L ~0.9 GB, SAM 2.1 small ~180 MB. Transformers logs a
  "LOAD REPORT" for OneFormer / Mask2Former (Swin `layernorm` MISSING): harmless, the
  segmentation models don't use that final norm (labels match the HF processor's).
- Line detection uses LSD at two scales on purpose: Canny/Hough found nothing on
  evenly lit real rooms (soft wall/ceiling edges).

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- When graphify-out/graph.json exists, use the graph before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. For a precise structural lookup, run a terse `file:line` command — `graphify def NAME`, `graphify callers NAME` / `graphify callees NAME` (add `--depth 3` for callers of callers), `graphify chain FROM TO`, `graphify importers FILE`, `graphify tests NAME`, or `graphify outline FILE`; `callers` already cross-checks with rg, so do not grep again to confirm. Use `graphify query "<question>"` for a broad question about how a feature spans files. Read raw files only for the lines these commands point to. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. When the answer is under a Markdown heading, `graphify section "<heading>"` prints that section's text, so the .md need not be opened. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
- A committed graphify-out/graph.json is rewritten whole on every build, so a large diff to it in a pull request is expected. Do not flag it as churn or suggest skipping the graph rebuild or its hooks.

## Graph freshness

At the start of a session, before the first graph query, run `graphify update .` (edits made while no session or watcher was running are not in the graph yet). The graph says where things are and what calls what; read the named lines before saying how something behaves.
