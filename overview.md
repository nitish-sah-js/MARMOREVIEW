# Marble Visualizer — Product & System Overview

> A single, self-contained document describing the product, how it works, which
> models it uses, how it is built and tested, and **every known problem** (with the
> measurements behind it). Written to be pasted into another model as the context for
> a design discussion.
>
> Repository: `marbe_image` — FastAPI + SQLModel backend (`backend/`), React + Vite
> frontend (`frontend/`), local file storage (`backend/storage/`, git-ignored).
> Last updated: 2026-11-14, at commit `d8fafdf`.

---

## 1. What the product is

**Marble Visualizer** lets a customer see a tile, marble slab or countertop *in their
own room* before buying it, and lets the shop publish and manage its products.

### The two sides

**The shop** (page `#shop`, guarded by a shared shop key):
- uploads a photo of a slab/tile with its **real size in mm**, its **finish**
  (polished / honed / matte) and the **sections it is sold for** (floor, wall,
  countertop — one tile can be in several);
- keeps a private **tile library** (*My tiles*): a slab can be stored there, out of
  the customers' catalogue, and published later — in another size or finish if the
  shop wants to offer it that way;
- changes a published product (name, size, finish, sections, photo);
- sees a **history** of what it changed on its photos;
- can push any catalogue tile straight into a room photo ("See it in a room").

**The customer** (page `/`, no account):
- picks a product from the catalogue (*Floor tiles / Wall tiles / Countertops*);
- uploads **one photo of their room** (the browser shrinks it to 1600 px and sends the
  first 64 KB so the server keeps the real focal length);
- within seconds sees the product laid on the surfaces the scan found — in correct
  perspective, at real-world scale, with the room's original light and the furniture
  left in front;
- switches tile, pattern, direction and joint width without uploading again;
- splits a surface into parts with different tiles (or none);
- can fix a wrong surface by hand ("Fix a surface": loops, points, an edge tool, a
  draggable quad, one measurement for the exact size);
- can try **their own tile** (photo + size, visible only to their browser session).

### The promise, and the guiding rule

The result must look like *their* room with a new surface: right perspective, right
scale, the old lighting, the furniture still in front.

> **Guiding rule:** when the system is unsure whether a pixel belongs to the surface,
> it leaves it out. A small untiled strip is acceptable; tile on a sofa is not.

---

## 2. Where the product stands

| Milestone (git) | Content |
|---|---|
| `projectstarted` | the skeleton: upload, scan, compose, the manual editor |
| `floor and walls done` | the automatic room scan (floor, walls, ceilings, countertops) |
| `scan: countertops, label folding…` | the label folding rules, the countertop's slab edge, the EXIF focal, the browser's own test suite (vitest) + the backend's answers as parity fixtures |
| `scan: the worktops are found in the room…` | worktops the labeller never named are now found from the room (depth height peaks), and the countertop's front edge got a proper seam |
| `shop: the shop's own tile library` | the private library, publishing, the history |
| `shop: sections, editing the catalogue…` | the section filter, editing catalogue products, "See it in a room" |
| `shop: the shop page within reach…` | the shop icon on the customer page, the history panel |
| `scan: the countertop's front edge…` | one front face per arm of an L-shaped worktop, a thin slab wrap, no more "thick and sticking out" |

**Validated on two real kitchen photos** (the hardest case — a worktop is the one
surface that is always seen edge-on):

- *brick kitchen* (a concrete worktop on open shelving): OneFormer calls the whole
  unit **"shelf"** (mean probability 1.87 against 0.07 for "counter"), so nothing was
  found at all. Now: the worktop is found at 925 mm, its front edge is one clean
  line, the tile wraps it by ~28 mm, the concrete below keeps the photo.
- *marble kitchen*: the counter under the window (missed by the labeller) **and** the
  island's worktop (found by it) are both laid.

**Not yet validated** on real furnished rooms in general (see §8).

---

## 3. Architecture

```
Browser (React 18 + Vite + TypeScript)
  Catalogue → RoomView (before/after, chips, split editor, room link) → Visualize (manual editor)
  homography.ts  = browser twin of geometry.py (the live joint grid while dragging a quad)
  partition.ts   = browser twin of partition.py (the split editor's part keys)
  restore.ts     = what a room link (#room=…) reopens with
          |  HTTP/JSON (/api, /files)
          v
FastAPI backend (app/main.py)  +  SQLModel/SQLite (products, saved tiles, history, rooms)
          |
          v
  pipeline/
    depth.py      MoGe-2        -> metric 3D point per pixel + focal length
    labels.py     OneFormer     -> floor / wall / ceiling / countertop / object
    layout.py     RANSAC planes -> floor, ceiling, walls, countertops (+ their front faces)
    objects.py    SAM 2 + GrabCut -> crisp object outlines
    coverage.py                 -> per-surface alpha (straight seams, objects cut out)
    scan.py                     -> surfaces as quads + tile-grid origins, cached
    intrinsic.py  Intrinsic decomp -> room lighting ("shading"), cached
    lasso.py      SAM 2 + GrabCut -> the manual editor's loop edits (redraw/add/cut)
    partition.py                 -> split lines -> parts of a surface
    straighten.py                -> straight, clean surface edges at render time
    geometry.py   plane estimation, homographies, quad validation
    texture.py                   -> slab photo -> tiled texture at real scale
    render.py                    -> texture onto the masked surface, with the light
          |
          v
  storage/  uploads, renders, geometry/*.npz, scans/{room}/ (scan.json, labels.png, alphas),
            training/ (the fine-tuning log)
```

### The one contract everything obeys

> A surface is a **quad (4 picture points) + its real size in mm + an alpha mask + a
> tile-grid origin**. The renderer never sees the camera model.

Consequence: estimation and rendering are independent. Geometry can be improved
without touching the renderer and vice versa.

### The data flow (orchestration)

**Upload** (`POST /api/rooms`, once per room):
1. the browser shrinks the photo to 1600 px and posts it plus the first 64 KB of the
   original (`exif_head`, where the EXIF focal lives);
2. `depth.get_estimator().estimate()` → MoGe-2's metric points + focal → cached as
   `storage/geometry/{room}.npz`;
3. `labels.get_labeler().label()` → the six-code map (OneFormer);
4. `scan.scan_room()` → the planes, the objects, the alphas, the quads → cached in
   `storage/scans/{room}/`;
5. `intrinsic.get_decomposer().shading()` → the room's lighting → `shading.npy`.

**Compose** (`POST /api/rooms/{id}/compose`, on every tile switch — the hot path):
for each layer → for each surface → straighten the outline → build the texture →
inverse-map every masked pixel through the surface's homography → light it with the
cached shading → blend the surfaces in order (floor, walls, countertops).

**Manual editor** (`/segment`, `/segment/loop`, `/segment/edge`,
`POST /scan/surfaces`): the user picks a surface, edits its mask, the server
re-estimates the plane, and the scan is updated (and logged for fine-tuning).

**No model ever calls another model.** Each stage writes arrays or files and the
next stage reads them; the pipeline is the glue. Every optional model is imported
lazily and **fails over to a classical path** — the product degrades (to manual
editing) rather than breaking.

---

## 4. The models

| Job | Model | Why | Fallback | Licence |
|---|---|---|---|---|
| Metric depth + focal length | **MoGe-2 ViT-L** (`Ruicheng/moge-2-vitl-normal`) | gives a *metric* 3D point per pixel and the focal length from one photo — needed for real tile size and for plane fitting | the photo's EXIF focal, else vanishing-point geometry, else a level-camera assumption | MIT |
| What is each pixel? | **OneFormer Swin-L** (`shi-labs/oneformer_ade20k_swin_large`, ADE20K, semantic) | best accuracy on the test rooms (~0.22 s/photo) | SegFormer-B5, then Mask2Former (switchable by `MARBLE_LABEL_MODEL`) | MIT (OneFormer) / **NVIDIA non-commercial** (SegFormer) |
| Crisp object outlines, click selection | **SAM 2.1 small** (`facebook/sam2.1-hiera-small`) | promptable: a box or a click gives a clean mask | flood-fill + GrabCut | Apache-2.0 |
| Original lighting without the old pattern | **Intrinsic decomposition** (`compphoto/Intrinsic` v2.1) | splits the photo into albedo (old tile, paint) and shading (shadows, light); only the shading is kept | the photo's blurred luminance | **academic use only, possibly patented — not cleared for commercial use** (`MARBLE_INTRINSIC=off`) |
| (opt-in) Mask2Former Swin-L | ADE20K semantic | sometimes better, sometimes worse | — | MIT (not checked in detail) |

Classical CV does the rest: RANSAC plane fitting, GrabCut, LSD line detection,
homographies, mip-mapped texture sampling, connected components, robust line fits.

**Switchable** (`MARBLE_*` env vars): `SEGMENTER`, `GEOMETRY`, `LABELER`,
`LABEL_MODEL`, `MOGE_MODEL`, `SAM_MODEL`, `INTRINSIC`, `INTRINSIC_WEIGHTS`,
`WORKTOPS`, `PROMOTE_COUNTERS`, `STRAIGHTEN`, `EDGE_REFINE`, `TRAINING_LOG`,
`STORAGE`, `SHOP_KEY`, `LABEL_FOLDING`.

---

## 5. The algorithms, stage by stage

### 5.1 The room scan (once per room, at upload)

1. **Depth** — MoGe-2 → a metric 3D point per pixel (every `stride`-th pixel) and
   the focal length. The EXIF focal (from `exif_head`) wins over the model's
   estimate; both are stored (`Room.focal_exif_px`, `Room.focal_source`).
2. **Labels** — OneFormer gives class probabilities per pixel at 640 px on the short
   side; the 150 ADE20K classes are folded into six codes
   (`OTHER, FLOOR, WALL, CEILING, COUNTERTOP, OBJECT`).
   **Folding rules** (`MARBLE_LABEL_FOLDING`): `top1` (default) — every *query* votes
   for the code of its best class, so the classes it hedges with are dropped; `sum` —
   every class votes and a code's classes are added up (with "sum" the object bucket
   sums ~130 classes and always wins, so a kitchen counter is never recognised).
   `compare_foldings.py` prints both over real photos.
3. **Planes** (`layout.fit_room_planes`) — the floor and the ceiling are RANSAC
   planes of their labelled points; the wall points are split into up to 4 vertical
   walls (left to right); each countertop region gives a horizontal top (600–1200 mm
   above the floor) plus **its front faces** (see §5.2). Clean-up rules:
   floor-like specks go back to the floor (`absorb_floor_specks`), a "wall" in front
   of a taller wall is furniture (`drop_furniture_walls`), and wall below the
   worktop height is not tiled.
4. **Worktops the labeller did not name** (`_worktop_planes`) — OneFormer calls a
   concrete worktop on open shelving a "shelf", so the countertops cannot come from
   the labeller alone. The **object** pixels' heights above the floor are
   histogrammed (25 mm bins, 500–1300 mm); every peak is a candidate and a horizontal
   plane is fitted to the points around it. A candidate must be
   * level (≤10° off the floor's normal),
   * flat (≥50 % inliers),
   * big (≥8,000 px **and** ≥1.2 % of the picture — a free-standing table or a box
     is not a worktop),
   * shaped like a band across the picture (not scattered blobs),
   * at counter height.
   Candidates that stack (their picture footprints overlap) are one unit and the
   **highest** one wins — the shelf boards under a worktop are dropped.
   The found pixels are relabelled `COUNTERTOP` so the object cut keeps them.
5. **Object outlines** (`objects.refine_objects`) — every object next to a surface is
   redrawn at full resolution: SAM 2 prompted with its box, snapped to the photo with
   GrabCut. Pixels are only taken off an object at its very edge, or where its MoGe
   points lie on a room plane — when unsure, the pixel stays with the object.
6. **Surface alphas** (`coverage.surface_alphas`) — near a seam each pixel belongs to
   the plane its camera ray hits first, so wall/floor, wall/ceiling and wall/wall
   seams are straight lines (4×4 supersampled) whatever the labels' edge looks like.
   Objects are cut out with a safety margin and a soft edge. A **depth gate** keeps
   the tile only where MoGe's point lies on the plane (max(3 %, plane band)), which
   removes things the labels missed (a chair standing on the floor).
7. **Quads and the tile grid** (`scan._surfaces`) — each surface becomes a quad + its
   real size; the grid origin is placed like an installer would: wall rows start at
   the floor line and columns at the wall corner, floor rows follow the largest
   wall's base line, countertop rows follow the front edge. Gravity comes from the
   floor plane, else the ceiling, else the corner line of two walls.
8. **Lighting** (`intrinsic`) — the intrinsic decomposition separates albedo from
   shading; only the shading is stored (`shading.npy`) and used for every later
   render of the room.

### 5.2 The countertop's front edge (the newest, hardest part)

A worktop is the one surface that is always seen **edge-on**, which is exactly where
the depth is worst. The app therefore treats the front edge as a *geometric seam*
instead of a depth measurement:

- **The runs** — the surface's own front boundary (its lowest row per column) is
  split into straight runs (`_straight_runs`, RANSAC over the boundary points). An
  **L-shaped worktop has perpendicular front faces**, so it gets one plane per arm
  (`counter-1-edge`, `counter-1-edge2`, …); one plane for the whole worktop matches
  neither arm, and the tile's edge then lands in the wrong place.
- **The face's plane** — fitted to that arm's own points, but only kept when the
  seam it produces is where the surface's own boundary is (`EDGE_MAX_OFF_PX`); a face
  the depth does not know gives a plane anywhere, so the surface's boundary on the
  top's plane is used instead.
- **The seam** (`_seam_row`) — where the top's plane and the face's meet: the
  surface's own rows up to it are kept and **not depth-gated** (the depth cuts them
  short there), and the pixels that spilled over it are dropped.
- **The wrap** (`_seam_band`, `SLAB_BAND_MM = 40 mm`) — the tile covers only the
  slab's thickness below the seam; the cabinet or the concrete below keeps the photo.
  (A concrete worktop is ~100 mm thick; tiling all of it is what made the band look
  "thick and sticking out".)

### 5.3 Rendering

1. **Texture** — the slab photo is cropped to its real proportions and tiled at real
   size (px per mm), with random flips and slight brightness variation, anti-aliased
   grout joints (straight / staggered / continuous slab) or a seamless slab.
2. **Straightening** (`straighten.py`, at render time) — long, nearly straight
   stretches of a surface's outline are redrawn as one clean straight edge, on the
   photo's own line where LSD finds one along the whole stretch, else through the
   middle of the wobble (without tiling more of an object than before).
3. **Inverse mapping** — every masked pixel is mapped back through the surface's
   homography and the texture is sampled with mip-mapping (no moiré in the distance).
4. **Lighting** — the cached shading is normalised to the surface's median, cleaned of
   thin dark/bright lines (old grout the decomposition took for shadow), lightly
   blurred and clipped to 0.3–1.6, then multiplies the tile. Polished marble gets a
   soft reflection.
5. **Composite** — floor, then walls, then countertops, blended with the per-surface
   alphas, so the furniture stays in front.

### 5.4 The manual editor ("Fix a surface")

- **Click** → SAM 2 mask → the plane from the best source: MoGe points → vanishing
  points (LSD at two scales) → fallback. The browser gets the quad + the mm sizes and
  draws the joint grid live while the user drags the corners.
- **Loops** (redraw / add / cut) — a rough circle or polygon; SAM 2 + GrabCut inside
  the loop decide the exact outline; "Snap to edges" off = the shape is used exactly.
- **Edge tool** — a drawn straight line; beside it the selection's edge is made
  exactly straight (trimmed past it, gaps up to it filled).
- **One measurement** — measure a known length and the size is exact.
- Everything the user fixes is logged (`storage/training/{room}/fixes/`) for the
  fine-tuning data.

### 5.5 Splitting a surface into parts

`partition.py` splits a surface with straight lines (extended across the surface) into
parts, each with its own tile (or none = the photo stays). The part keys are one
`+`/`-` per line; `frontend/src/partition.ts` mirrors the backend's keys exactly.

---

## 6. The harness (how it is built, run and checked)

### Commands (Windows, from the repo root)

```bash
# backend tests (never load a GPU model: the suite forces the classical paths)
cd backend && .venv/Scripts/python -m pytest -q -p no:warnings          # 264 tests, ~2 min

# the server (serves frontend/dist at /)
cd backend && .venv/Scripts/python -m uvicorn app.main:app --port 8000

# frontend
cd frontend && npm run build     # tsc -b + vite build (the only static check)
cd frontend && npm run test      # vitest, 41 tests
cd frontend && npm run dev       # :5173, proxies /api and /files to :8000
```

### The test strategy

| Layer | What it holds |
|---|---|
| `backend/tests/synthetic.py` | `Scene` — a **ray-cast** room with known camera (pitch/roll/yaw, focal, height), tiled floor and walls, a countertop with a real slab, furniture, a rug, a cast shadow. The geometry is checked against ground truth. |
| `backend/tests/test_*.py` | 264 tests: planes, labels, objects, coverage, the scan, the render, the partition, the loops, the API, the fine-tuning export. The API tests force `MARBLE_SEGMENTER=classic`, `GEOMETRY=classic`, `LABELER=off`, `INTRINSIC=off` so they never load a GPU model. |
| `frontend/src/__tests__/` | vitest: the maths the browser reimplements (the homography, the split parts), the room link, the shop page's requests, the editor canvas. |
| **parity fixtures** | `backend/scripts/make_parity.py` writes the backend's own answers into `frontend/src/__fixtures__/parity.json`; the browser's test points at what moved. The browser and the backend cannot drift apart unnoticed. |
| **real-photo checks** | the two real kitchens + the sample rooms (`samples/rooms/scene_*.jpg`, ray-cast, not real photos). There is **no committed browser driver**; the UI is checked with headless Edge via `playwright-core` (`channel: "msedge"`). |
| **benchmark** | `backend/scripts/bench_scan.py` times the whole flow through the API on a spare port (upload → first result, tile switch). |

### The scripts

| Script | Purpose |
|---|---|
| `scripts/bench_scan.py` | the timing benchmark (through the API) |
| `scripts/make_scenes.py` | renders the synthetic sample rooms |
| `scripts/make_parity.py` | the backend's answers as the browser's fixtures |
| `scripts/compare_foldings.py` | the two label-folding rules over real photos, side by side |
| `scripts/export_training.py` | the fix log → a dataset (`labels_fixed.png`, 255 = ignore) |
| `scripts/finetune_labeler.py` | fine-tunes the label model through the app's own code (so training and inference stay identical), saving to `storage/models/<family>-finetuned-<time>/`, which `MARBLE_LABEL_MODEL` can point at |

### The API (the whole surface)

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/marbles` | add a product (multipart) — `source=shop` needs the shop key |
| GET | `/api/marbles` | the catalogue; `?session_id=` adds that session's own tiles; `?all=true` = everything (shop) |
| GET | `/api/marbles/{id}` | one product |
| PUT | `/api/marbles/{id}` | change a product of the shop's own |
| POST | `/api/marbles/{id}/photo` | a new photo for a product |
| DELETE | `/api/marbles/{id}` | remove a product |
| GET/POST | `/api/shop/tiles` | the shop's tile library |
| PUT | `/api/shop/tiles/{id}` | change a saved tile |
| POST | `/api/shop/tiles/{id}/photo` | a new photo for a saved tile |
| POST | `/api/shop/tiles/{id}/publish` | put a saved tile into the catalogue (its own copy of the photo) |
| DELETE | `/api/shop/tiles/{id}` | forget a saved tile |
| GET | `/api/shop/history` | what the shop changed on its photos |
| POST | `/api/rooms` | upload a room photo → the scan + the lighting (`exif_head` keeps the real focal) |
| GET | `/api/rooms/{id}` · `/scan` | the room and its current scan (the room link reopens it) |
| POST | `/api/rooms/{id}/compose` | the render: 1–3 layers (a product + a look per layer) |
| POST | `/api/rooms/{id}/segment` | a click → mask + plane + quad |
| POST | `/api/rooms/{id}/segment/loop` | a rough loop: redraw / add / cut |
| POST | `/api/rooms/{id}/segment/edge` | the Edge tool: the edge along a drawn line |
| POST | `/api/rooms/{id}/scan/surfaces` | add or replace a hand-selected surface |
| PUT | `/api/rooms/{id}/scan/surfaces/{id}/splits` | split a surface into parts, each with its tile |
| POST | `/api/rooms/{id}/scan/surfaces/{id}/selection` | a scanned surface as an editable selection |
| POST | `/api/render` | the manual editor's render |

### The storage

```
storage/
  marble.db                products, saved tiles, history, rooms
  rooms/{id}.jpg           the room photo (as uploaded, ≤1600 px)
  marbles/{id}.jpg         the products' photos (≤2048 px)
  tiles/{id}.jpg           the shop library's photos
  geometry/{room}.npz      MoGe's points + focal (cached once per room)
  scans/{room}/            scan.json (the surfaces, their quads, splits), labels.png, one alpha PNG per surface
  renders/{id}.jpg         the results
  training/{room}/         the fine-tuning log (auto/ = the models' original scan, fixes/ = what the user changed)
  models/                  fine-tuned label models
```

---

## 7. The fine-tuning loop (the product's own data)

1. **Collection** (on by default, `MARBLE_TRAINING_LOG`): each room's automatic scan
   is copied once to `storage/training/{room}/auto/`; every "Fix a surface" writes
   the user's mask, the replaced surface, the quad, the sizes and the room image.
2. **Export** (`scripts/export_training.py`): photo, user mask, the scan's replaced
   alpha, scanned vs corrected label maps, a manifest.
3. **Training** (`scripts/finetune_labeler.py`): fine-tunes the label model through
   the app's own `_load` / `_scores` / `code_scores` (so training and inference are
   identical), with the ADE20K head kept and the loss on the app's six codes, edges
   weighted up; the result goes to `storage/models/<family>-finetuned-<time>/` and
   `MARBLE_LABEL_MODEL` points at it — no code change.
4. **What the data is worth**: every "Fix a surface" is a free human label saying
   "the model was wrong here, this is right".

---

## 8. Every known problem

*(the measurements are from the two real kitchens and the synthetic scenes, 2026-11-14)*

### 8.1 The countertop — the cluster this session worked on

| # | Problem | Detail | State |
|---|---|---|---|
| 1 | **The worktop was not found at all** | OneFormer calls a concrete worktop on open shelving **"shelf"** (mean probability **1.87** against 0.07 for "counter"); the ADE20K taxonomy has no "worktop" class. Mask2Former (1,995 px) and SegFormer (386 px) do not find it either — **another model would not fix this**. | **Fixed** — the worktops are now found in the room (§5.1.4). |
| 2 | **The tile's edge was thick and stuck out** | One edge plane for the whole worktop, fitted to the depth of the front face (which scatters over 570 mm on an edge-on surface): the "who owns this pixel" split fell 52 px too high, so the band was ~137 mm instead of a 30 mm slab and hung over the concrete. | **Fixed** — one face per arm, the seam decides where the surface ends, the wrap is 40 mm. |
| 3 | **The edge was a staircase** | The surface's boundary is where the depth leaves the plane, so it is noisy (±5 px) and sometimes spilled over the real edge. The render-time straightener could not fix it: the photo's LSD lines near that edge are the *shelf* edges 40 px below, so the run never snapped and the "never tile more of an object" guard undid the straightening. | **Fixed** — the seam replaces the depth there (the surface's own rows up to it are kept and not gated). |
| 4 | **The counter's *size* is an estimate** | MoGe's metric scale is off by 15–30 %; the counter's height came out at 925 mm against a real ~900 mm in one photo and 664 mm against ~900 mm in the other (an edge-on surface is where the depth errs most). | Open — the customer can correct it with one measurement (the measure tool); the tile's size is labelled an estimate in the UI. |
| 5 | **A window sill can be mistaken for a worktop** | A sill is at counter height too; only the photo's lines could tell them apart, and they pick the *shadow* under the worktop instead of the edge. | Open — the sill was rejected by the size/shape guards in the tested photo, but the rule is not proven. |
| 6 | **A free-standing table at counter height** | Geometrically indistinguishable from a worktop. | Mitigated — a candidate must cover ≥8,000 px and ≥1.2 % of the picture; the synthetic scene's 600 mm box (0.7 %) is rejected. A big table would still be tiled. |
| 7 | **The shelves under a worktop** | They are horizontal surfaces at counter-ish height. | Mitigated — the candidates that stack are one unit and the highest wins. |
| 8 | **A worktop that is small in the picture** | Below the size guard → not found. | Open (accepted: a missing surface is better than a wrong one). |
| 9 | **The wrap's thickness is a constant** | `SLAB_BAND_MM = 40` — the slab's real thickness is never measured (the depth cannot measure it on an edge-on face). | Open — a 20 mm slab gets a 40 mm wrap. |
| 10 | **The front edge can be a few mm off** | The depth of an edge-on surface is unreliable; the seam is taken from the surface's own boundary. | Open — accepted. |

### 8.2 The scale, the focal length and the size

- **Single-photo metric depth is the weakest link**: ~16 % small on the synthetic
  room (the depth says 1,364 mm where the camera is at 1,400 mm). One measurement in
  the UI removes it; the editor says so, and the result screen points at it.
- **The browser's re-encode drops the EXIF block** → the browser sends the photo's
  first 64 KB (`exif_head`) and the server reads the focal from it. Both the EXIF
  focal and the model's estimate are stored so they can be compared over time.
- **Without MoGe** the floor scale assumes a 1.4 m camera height; the measure tool
  corrects it.

### 8.3 The surfaces and the labels

- **The scan is not yet validated on real furnished rooms** — it has been checked on
  ray-cast synthetic rooms and two real kitchens. On the older flat
  `synthetic_room.jpg` a purple rectangle is labelled *floor* and gets floor tile
  (SegFormer had it right, OneFormer does not).
- **The labeller misses things the depth could see** and vice versa: the labels give
  the candidates, the depth gives the size, the depth gate removes what stands on
  the surface (only where it stands more than ~3–4 % of the plane's distance off it,
  so the lowest strip of an object's foot stays tiled).
- **Thin label spurs** leave slivers of old surface next to objects; slivers under
  3 px are removed.
- **The straightening only redraws long stretches** (≈8 % of the photo's short side);
  shorter ragged stretches stay ragged, and where two straight edges now meet in one
  corner a very thin sliver (the floor behind a board against a cabinet) is left
  untiled. An edge snapped to a photo line may tile a few pixels the labels call an
  object (the photo is trusted there).
- **A chimney breast or pilaster is tiled** (it reaches as high as the wall behind
  it); low built-ins labelled wall are not.
- **Each selected surface is one flat plane** — no L-shaped rooms or stairs in one
  selection; a hand selection reaching round a corner renders the second wall with
  the first wall's perspective.

### 8.4 The render

- **The intrinsic decomposition is academic-use only** and may be patented — **not
  cleared for commercial use**. `MARBLE_INTRINSIC=off` restores the blurred-photo
  shading.
- **The shading is an estimate**: on a synthetic hard-edged cast shadow the new tile
  gets ~0.74 of the lit brightness (the blurred-photo fallback ~0.83), and a large old
  pattern leaves a faint residue (0.1–3 % contrast on a 600 mm checkerboard the photo
  shows at ~86 %). Very bright window light is clipped at 1.6×.
- **The tile's sharpness**: the texture is sampled with trilinear mip-mapping
  (up to 7 levels, chosen by how many texture pixels one image pixel covers), so a
  tile is deliberately softened with the distance — the far end of a room is
  blurrier than the near end. There is **no sharpening step**; the perceived
  softness of a far surface is the mip level, not a bug.
- **Reflections** only mirror what stands on the surface's far edge.

### 8.5 The product and the business

- **The shop key is one shared secret** (no shop accounts); unset = open (dev).
- **A room's link** (`#room=…`) opens the room, its photo and its tiles for anyone
  with the link (the ids are random, not guessable); a customer's own tile is not
  shown in another browser.
- **The saved tiles' photos are reachable** by URL (random ids) — the same model as
  the room links, not a hard guarantee.
- **Uploaded rooms and renders are never cleaned up.**
- **The privacy wording** must cover the fine-tuning log (customers' photos are
  collected by default; `MARBLE_TRAINING_LOG=off` turns it off).

### 8.6 The performance

Warm server, RTX 4050 laptop, 1600 px photos: upload → first result 1.8–5.0 s (the
intrinsic shading adds 0.9–1.2 s), tile switch 0.5–2.2 s. The models load once
(~15–20 s, the intrinsic networks ~10 s more). The first MoGe-2 use downloads
~1.3 GB, OneFormer ~0.9 GB, SAM 2.1 small ~180 MB, the intrinsic networks ~1.7 GB.
On the CPU it is much slower (no 10 s promise).

---

## 9. Open questions (for the discussion)

1. **The wrap's thickness** — measured or configured? (Today: a 40 mm constant.)
2. **The edge's accuracy** — should the seam be snapped to the photo's own edge with a
   *directional* edge detector (the shadow fools a plain gradient)?
3. **The counter's size** — can the depth be improved for edge-on surfaces (a
   second model, a multi-view assumption, or the photo's own vanishing lines)?
4. **A wall shelf vs a worktop** — is there a signal that separates them (a shelf
   touches the wall, a worktop does not)?
5. **The sharpness** — is the mip-mapping too aggressive for the far end of a room?
6. **The validation** — which real furnished rooms should be the acceptance set, and
   what is the pass criterion (tiled-on-objects px, edges straight, the seams)?
7. **The licences** — the intrinsic decomposition must be off for a commercial
   deployment; SegFormer (the label fallback) is non-commercial too. Is a fine-tuned
   OneFormer on our own data enough, or is the whole shading approach at risk?
8. **The shop accounts** — one shared key is not a product; what is the minimum
   (accounts, or per-shop keys)?

---

## 10. Where to look in the code

| Question | File |
|---|---|
| What is a surface, how is it rendered? | `backend/app/pipeline/{geometry,render,texture}.py` |
| How are the planes found (floor, walls, worktops)? | `backend/app/pipeline/layout.py` |
| How is the label map made? | `backend/app/pipeline/labels.py` (+ `scripts/compare_foldings.py`) |
| How are the objects kept in front? | `backend/app/pipeline/{objects,coverage}.py` |
| How is the front edge of a worktop found? | `backend/app/pipeline/layout.py` (`_front_boundary`, `_straight_runs`, `_edge_planes`, `_seam_row`, `_seam_band`, `_front_extent`) |
| How are the surfaces turned into quads and grids? | `backend/app/pipeline/scan.py` |
| What does the user do when the scan is wrong? | `backend/app/pipeline/lasso.py` + `frontend/src/pages/Visualize.tsx` |
| How is the light kept? | `backend/app/pipeline/intrinsic.py`, `render.py` |
| What does the shop manage? | `backend/app/main.py` (`/api/marbles`, `/api/shop/*`), `frontend/src/pages/ShopUpload.tsx` |
| How is the browser kept in step with the backend's maths? | `frontend/src/homography.ts` ↔ `geometry.py`, `frontend/src/partition.ts` ↔ `partition.py`, `scripts/make_parity.py` |
| What is the data worth for training? | `backend/app/training.py`, `scripts/export_training.py`, `scripts/finetune_labeler.py` |
| The rules of the road | `CLAUDE.md` (the conventions that must not break) |
