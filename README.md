# Marble Visualizer

Shopkeepers upload photos of their marble slabs and tiles with the real size;
customers pick a product, upload or take a photo of their room, and within a few
seconds see it laid on the right surfaces (floor, walls or countertops) in correct
perspective and real-world scale, with furniture and rugs left in front.

## Using it
**Shop page** (`/#shop`, not linked from the customer page; asks for the shop key
when `MARBLE_SHOP_KEY` is set and keeps it in that browser) – upload a straight,
evenly lit photo of one slab or tile with:
- its real size in mm (this sets how big the pattern appears in rooms),
- its finish (polished / honed / matte),
- where it is offered: any of **floor**, **wall**, **countertop** (the catalogue
  tabs it appears in). Customer tiles show up here too, marked as customer uploads.

**See it in your room** (the customer page at `/`, phone first)
1. **Catalogue**: three tabs, *Floor tiles / Wall tiles / Countertops*. Each
   product has *See it in my room*. *Try my own tile* takes a photo of the
   customer's tile plus its size (presets 300×600, 600×600, 600×1200, 800×800 or
   custom mm) and floor or wall; it is visible only in that browser session and to
   the shop, never to other customers, and is not kept across visits.
2. **Photo**: take one (phones open the camera) or upload one. The browser
   shrinks it to 1600 px on the long side; *Scanning your room…* finds the floor,
   walls, ceiling, countertops and everything standing in front of them.
3. **Result**: a before/after slider. Chips choose *All walls* (default) or one
   wall (*Wall 1*, *Wall 2*, … numbered left to right) / one countertop. The
   product tray and the category tabs switch tile or category without uploading
   again; a floor tile and a wall tile (and a countertop slab) can be shown
   together, each removable. *Adjust* holds pattern, direction and joint width /
   colour. *Download* saves the result; *New photo* starts over with another room.
4. **Fix a surface** opens the manual editor (below) when the scan missed or got
   a surface wrong; the corrected surface replaces the one picked in the chips (or
   the only one of its kind) and is kept with the room for later tile switches.
   With several walls / countertops and *All* picked, it first asks *Which wall is
   wrong?* (*Wall 1*, *Wall 2*, … or *Add a missing wall*). If the scan found nothing for
   the chosen product, the page says so and offers the same editor.

**Manual editor** ("Fix a surface"; the only mode when the scan is unavailable)
1. Pick the surface type.
2. Click the surface. Right-click or Shift+click excludes furniture or rugs;
   *Undo point* / *Clear* fix mistakes.
3. A yellow quad with white lines appears: the lines are where the tile joints
   will go. If they don't run parallel to real lines in the photo (old joints,
   wall base, ceiling edge), drag the yellow corners. *Reset corners* returns
   to the automatic estimate.
4. For exact tile size, click **Measure for exact size**, drag a line over
   something whose length you know (a tile edge, a door width) and type that
   length. Or type the width of the yellow area directly.
5. Pick a marble, pattern (straight / staggered / continuous slab), direction
   (straight / 90° / 45°) and joint width and colour. The result appears with a
   before/after slider and can be downloaded.

The side panel says how the perspective was estimated; when it was not measured
by the AI model, checking the grid and measuring once is recommended.

## How it works
### Room scan (once per room, at upload)
1. **Depth** – MoGe-2 gives a metric 3D point per pixel and the focal length
   (cached as `storage/geometry/{room}.npz`).
2. **Labels** – OneFormer Swin-L (ADE20K, `shi-labs/oneformer_ade20k_swin_large`,
   semantic task) gives class probabilities for every pixel at 640 px on the short
   side; its 150 classes are folded into floor / wall / ceiling / countertop / object
   (everything else: furniture, rugs, doors, windows, curtains, paintings, TV, plants,
   things on the counter, …) by summing the probabilities per group, so an object
   split between "box" and "cabinet" still beats a slightly stronger "wall".
3. **Planes** – the floor and ceiling are RANSAC planes of their labelled points;
   wall points are split into up to 4 vertical walls (numbered left to right);
   each countertop region gives a horizontal top (600–1200 mm above the floor) and,
   if visible, a vertical front edge. Small "object" specks on the open floor that
   lie on the floor plane and look like it are given back to the floor. A "wall"
   standing in front of another wall that rises clearly above it is furniture the
   labeller took for wall (a kitchen's counter body) and becomes an object; so does
   wall seen below the countertop apart from the rest of its wall (inside open
   shelves under a counter): wall tile stops at the worktop.
4. **Object outlines** – every object next to a surface is redrawn at full
   resolution: SAM 2 prompted with its box, snapped to the photo with GrabCut
   (GrabCut alone without SAM). Pixels may only be taken off an object at its very
   edge, or where its MoGe points lie on a room plane; when unsure the pixel stays
   with the object.
5. **Surface alphas** – near a seam each pixel belongs to the plane its ray hits
   first, so wall/floor, wall/ceiling and wall/wall seams are straight lines
   (4×4 supersampled), whatever the labels' edge looks like. Surfaces keep a 1 px
   safety margin plus a 1 px soft edge from objects (2 px from countertops).
6. **Quads and tile layout** – each surface becomes the usual quad + mm size, with
   the grid origin (`offset_mm`) placed like an installer would: wall rows start
   at the floor line and columns at the wall corner; floor rows run along the
   largest wall's base line from its corner; countertop rows run along the front
   edge. Gravity (which way wall columns run) comes from the floor plane, else the
   ceiling, else the corner line of two walls.
7. **Lighting** – an intrinsic decomposition (Careaga & Aksoy, ordinal shading +
   colorful diffuse pipeline, `compphoto/Intrinsic`, weights v2.1, fp16 at 1024 px
   on the long side) splits the photo into albedo (the old tiles, grout, paint
   colour) and diffuse shading (shadows, darker corners, window light). Only the
   shading is kept, for every later render of the room.

Results are cached in `storage/scans/{room}/` (`scan.json`, `labels.png`, one alpha
PNG per surface, `shading.npy`). A tile switch only re-renders (**compose**): every chosen
surface is rendered with its layer's product and look into one image (floor, then
walls, then countertops).

Without the label model or MoGe-2 (or if the scan fails) the room has no scan and
the customer gets the manual editor.

### Manual editor and rendering
1. **Segmentation** – SAM 2 (`facebook/sam2.1-hiera-small`) turns the clicks
   into a mask, preferring the whole surface over a single tile. Without the AI
   packages a flood-fill + GrabCut fallback is used.
2. **Surface plane** – the surface is built as a real 3D plane in camera
   coordinates, from the best source available:
   - **points** – MoGe-2 runs once per uploaded room and gives a metric 3D point
     per pixel plus the focal length; a plane is RANSAC-fitted to the points
     under the mask (implausible fits, e.g. a vertical "floor", are rejected);
   - **vanishing** – straight lines (LSD at two scales, so soft low-contrast
     edges are found) give gravity (pitch and roll) from vertical lines, the tile
     direction from the surface's own lines, and the focal length when the photo
     has no EXIF. A single ceiling or skirting edge is enough to orient a wall.
     Scale comes from a typical eye height (1.4 m, 0.55 m above countertops) or
     a 3 m wide wall;
   - **fallback** – level camera, horizon above the surface.

   The plane is handed to the browser as a quad (4 image points) plus its real
   width and height in mm. The browser draws the joint grid with the same maths
   while the user drags; crossed, mirrored or sliver quads are refused.
3. **Texture** – the slab photo is cropped to its real proportions and tiled at
   real size with random flips and slight brightness changes, plus anti-aliased
   grout joints (straight / staggered), or blended into a seamless continuous slab.
4. **Render** – every masked pixel is mapped back onto the plane and samples the
   texture with mip-mapping (no moiré in the distance). The original lighting comes
   from the room's cached intrinsic shading: normalised to the surface's median,
   cleared of dark/bright lines thinner than 30 mm on the plane (old grout the
   decomposition took for shading), lightly blurred (two grout widths) and
   clipped to 0.3–1.6; so shadows keep their edges and the old pattern stays out.
   Rooms without it (no model, or uploaded before) use the photo's luminance
   blurred at about one tile size *in real-world mm* instead. Polished marble gets
   a soft reflection.

### Accuracy
On the synthetic sample room (known camera, 600 mm tiles) MoGe-2 gets the focal
length within ~1 % and the perspective right (the quad is a true rectangle on the
floor), but the absolute scale ~16 % small – single-photo metric depth is the
weakest link. One measurement in the UI removes that error.

## Run (development)
Backend (Python 3.12):
```
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv -r requirements.txt
# optional AI segmentation (recommended, NVIDIA GPU):
uv pip install --python .venv torch torchvision --index-url https://download.pytorch.org/whl/cu124
uv pip install --python .venv transformers huggingface_hub
uv pip install --python .venv --no-build-isolation "git+https://github.com/facebookresearch/sam2.git"
# optional metric geometry (recommended): real tile scale and plane orientation
uv pip install --python .venv "git+https://github.com/microsoft/MoGe.git"
# optional intrinsic shading (recommended): room lighting without the old surface's pattern.
# Its own deps minus opencv-python (opencv-python-headless provides cv2), then the
# three git packages without theirs:
# ACADEMIC USE ONLY (see "Model licences" below); MARBLE_INTRINSIC=off turns it off.
uv pip install --python .venv "timm==1.0.30" antialiased_cnns kornia scikit-image imageio beautifulsoup4 gdown matplotlib tqdm requests scipy
uv pip install --python .venv --no-deps "intrinsic @ git+https://github.com/compphoto/Intrinsic@1a93aaf" "altered_midas @ git+https://github.com/CCareaga/MiDaS@fb51e3a" "chrislib @ git+https://github.com/CCareaga/chrislib@9a4c63f"
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```
Model downloads (first use only): MoGe-2 ViT-L ~1.3 GB (Hugging Face cache; about
a minute and a half to load the first time), OneFormer Swin-L ~0.9 GB
(SegFormer-B5 ~340 MB only if it is chosen or OneFormer fails), SAM 2.1
small ~180 MB. The label model needs only `transformers` (installed above). The
intrinsic decomposition's five networks (v2.1) are ~1.7 GB in the torch hub cache
(`~/.cache/torch/hub/checkpoints/stage_*_v21.pt`, from the repo's GitHub
releases); their backbones are built locally (torchvision / timm), not with
`torch.hub.load`. ~10 s to load, ~0.9 GB of GPU memory in fp16, ~1.7 GB at peak.

Model licences (checked 2026-10-28 from the LICENSE files / Hugging Face model cards):
- **Intrinsic decomposition (compphoto/Intrinsic code and weights): academic use only**
  ("This software is for academic use only … The methods implemented as a part of this
  software may be covered under patents or patent applications"). It is **not cleared
  for commercial use**; `MARBLE_INTRINSIC=off` (or not installing it) restores the
  blurred-photo shading. Its helper `altered_midas` (a MiDaS fork) is MIT.
- SegFormer-B5 (`nvidia/segformer-*`, only the fallback / opt-in label model): NVIDIA
  Source Code License for SegFormer – non-commercial ("research or evaluation purposes
  only").
- OneFormer Swin-L (`shi-labs/oneformer_ade20k_swin_large`): MIT (model card).
- SAM 2.1 (`facebook/sam2.1-hiera-small`, `sam2` package): Apache-2.0.
- MoGe-2 (`Ruicheng/moge-2-vitl-normal`, `moge` package): MIT.
- Mask2Former (`facebook/mask2former-swin-large-ade-semantic`, opt-in): the model card
  says only "other"; not checked further.

Speed on a warm server (RTX 4050 laptop, 6 GB; `backend/scripts/bench_scan.py`,
1600 px photos, with the depth gate): upload → first finished result 1.8–5.0 s
(target < 10 s; labels ~0.22 s of it), tile switch 0.5–2.2 s (target < 3 s). The
intrinsic shading adds 0.9–1.2 s to the upload and ~0.1–0.2 s to a surface's first
render; its lighting is then cached in process, so tile switches skip it (2026-10-28,
same machine: first result 2.1–6.7 s without it, 3.2–8.1 s with it; switch 0.7–2.8 s
without, 0.6–2.3 s with). The first upload after a server start also
loads the models (~15–20 s once downloaded, ~10 s more for the intrinsic networks).

Benchmark: start a server with its log in a file (in the background as here, or
in a second terminal), then run the script on photos:
```
cd backend
mkdir -p storage/bench
.venv/Scripts/python -m uvicorn app.main:app --port 8010 > storage/bench/server.log 2>&1 &
.venv/Scripts/python scripts/bench_scan.py --log storage/bench/server.log ../samples/rooms/*.jpg
```
It prints per-stage times (geometry, labels, planes, objects, alphas, quads,
shading, compose), upload → first result and tile-switch time, and writes `bench.json`,
`bench.md` and every composite to `storage/bench/<timestamp>/`. It adds three
"bench tile" products to the server's catalogue (set `MARBLE_STORAGE` for the
server to keep them out of your dev data). `scripts/make_scenes.py` re-renders
the synthetic sample rooms.

Frontend:
```
cd frontend
npm install
npm run dev        # http://localhost:5173 (proxies /api and /files to :8000)
```
Or `npm run build` and open http://localhost:8000 (the backend serves `frontend/dist`).

Tests: `cd backend && .venv/Scripts/python -m pytest` – includes ray-cast
synthetic rooms with known camera pitch, roll, focal length and height, so the
geometry is checked against ground truth.

Env vars:
- `MARBLE_SHOP_KEY` – the shop key. When set, listing every product
  (`?all=true`), shop uploads and deletes need it in the `X-Shop-Key` header (403
  otherwise); customer uploads and their own listing stay open. Unset = open (dev;
  the server logs a warning at startup). Set it in production;
- `MARBLE_STORAGE` – data folder (default `backend/storage`);
- `MARBLE_SEGMENTER=classic` – skip SAM 2 (clicks and object outlines use the
  classical path); `MARBLE_SAM_MODEL` (default `facebook/sam2.1-hiera-small`);
- `MARBLE_GEOMETRY=classic` – skip MoGe-2 (this also turns the room scan off);
  `MARBLE_MOGE_MODEL` (default `Ruicheng/moge-2-vitl-normal`);
- `MARBLE_LABELER=off` – skip the label model, i.e. no automatic scan (manual
  editor only); `MARBLE_LABEL_MODEL` – the label model's checkpoint id: default
  `shi-labs/oneformer_ade20k_swin_large` (OneFormer, ~0.22 s per photo, ~1 GB of
  GPU memory at peak), `facebook/mask2former-swin-large-ade-semantic` (Mask2Former,
  ~0.17 s; less accurate on our test rooms) or
  `nvidia/segformer-b5-finetuned-ade-640-640` (SegFormer-B5, ~0.1 s, ~0.8 GB; the
  previous default; other SegFormer ADE20K checkpoints work too). If the chosen
  model fails to load or to label a small test image, SegFormer-B5 is used (with a
  warning in the log).
- `MARBLE_INTRINSIC=off` – skip the intrinsic decomposition (renders light the tile
  from the blurred photo instead); `MARBLE_INTRINSIC_WEIGHTS` – the release passed
  to `intrinsic.pipeline.load_models` (default `v2.1`).

The models run on CUDA when available (the label and intrinsic models in fp16) and
on the CPU otherwise (slow, no 10 s promise); when the GPU runs out of memory the
label and intrinsic models retry once and then process that photo on the CPU (the
next photo uses the GPU again).

## Project layout
```
backend/app/main.py              FastAPI endpoints, serves /files and frontend/dist
backend/app/models.py            SQLModel tables (Marble, Room) + tiny SQLite migration
backend/app/storage.py           local file storage under backend/storage
backend/app/pipeline/segment.py  SAM 2 / classical click segmentation
backend/app/pipeline/depth.py    MoGe-2 metric point map per room (optional)
backend/app/pipeline/labels.py   OneFormer / Mask2Former / SegFormer labels -> floor/wall/ceiling/countertop/object (optional)
backend/app/pipeline/intrinsic.py intrinsic decomposition -> room shading map, cached per room (optional)
backend/app/pipeline/layout.py   room planes (floor, ceiling, walls, countertops) from labels + points
backend/app/pipeline/objects.py  object outlines at full resolution (SAM 2 + GrabCut)
backend/app/pipeline/coverage.py per-surface alphas: straight seams, objects cut out
backend/app/pipeline/scan.py     room scan: surfaces as quads + grid origins, cache
backend/app/pipeline/geometry.py surface plane estimation, homographies, quad validation
backend/app/pipeline/texture.py  slab photo -> tiled texture at real scale
backend/app/pipeline/render.py   texture onto the masked surface with lighting
backend/scripts/bench_scan.py    timing benchmark through the API (see above)
backend/scripts/make_scenes.py   renders samples/rooms/scene_*.jpg
frontend/src/pages/              Catalogue, RoomView (result), Visualize (manual editor), ShopUpload
frontend/src/components/         CanvasEditor, BeforeAfter, SurfaceChips, AdjustPanel, OwnTileForm
frontend/src/homography.ts       browser twin of geometry.py for the live grid
samples/                         synthetic marbles and rooms (scene_*.jpg: ray-cast, not real photos)
```

## API
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/marbles` | multipart: image, name, width_mm, height_mm, finish, `surfaces` (comma list of floor, wall, countertop; default all three), `source` (`shop` / `customer`), `session_id` (required for customer tiles); `source=shop` needs the shop key (`X-Shop-Key`, when `MARBLE_SHOP_KEY` is set) |
| GET | `/api/marbles` | shop products; `?session_id=` adds that session's own tiles; `?all=true` everything (shop view; shop key) |
| DELETE | `/api/marbles/{id}` | remove a product (shop key) |
| POST | `/api/rooms` | multipart: image → `id`, `image_url`, `width`, `height`, `scan` (runs MoGe-2, the room scan and the intrinsic shading when installed) |
| GET | `/api/rooms/{id}/scan` | `status` (`ok` / `unavailable`), `surfaces` [{`id` (`floor`, `wall-1`…, `counter-1`, `counter-1-edge`), `kind`, `label`, `quad`, `width_mm`, `height_mm`, `offset_mm`}] |
| POST | `/api/rooms/{id}/compose` | `{layers: [{surface_ids, marble_id, layout, grout_mm, grout_color, rotation_deg, finish?}]}` (1–3 layers, each surface in one layer; a countertop brings its front edge) → `image_url`; 409 without a scan, 400 if the product is not offered for a surface |
| POST | `/api/rooms/{id}/scan/surfaces` | `{kind, mask_id, quad, quad_width_mm, quad_height_mm?, replaces?}`: add a hand-selected surface (from `/segment`) to the scan, or replace one of the same kind; cut against the scan's objects → the new scan |
| POST | `/api/rooms/{id}/segment` | `{points, labels, surface}` → mask id, overlay, quad, `quad_width_mm`, `quad_height_mm`, `geometry_source` (`points` / `vanishing` / `fallback`), `focal_px` |
| POST | `/api/render` | room, mask, marble, quad, `quad_width_mm` (+ optional `quad_height_mm`), layout, grout, rotation → result image URL; 400 for a crossed or degenerate quad |

## Known limits
- **The scan still needs validation on real furnished-room photos.** So far it has
  been checked on ray-cast synthetic rooms (`samples/rooms/scene_*.jpg`:
  flat-coloured boxes) and one real empty corner (walls and ceiling, no floor).
  With OneFormer the boxes, rug and counter there are labelled almost exactly
  (tile on objects 0–930 px per photo, from 886–4,752 px with SegFormer), but on
  the older flat `synthetic_room.jpg` a flat-drawn purple "sofa" rectangle is
  labelled floor and gets floor tile (SegFormer had it right). The synthetic
  kitchen counter (500 mm high) is below the countertop height range, so it gets
  no countertop surface.
- A table or chair foot that looks like the floor can get ~2 cm of floor tile: its
  3D points lie on the floor plane.
- The depth gate (a surface's tile only where MoGe's point lies on its plane) removes
  things the labels missed only where they stand more than ~3–4 % of the plane's
  distance off it (about 4–6 cm above a floor seen from 1.4 m): the lowest strip of
  an object's foot stays tiled, and where MoGe itself blurs an object into the floor
  (seen on a synthetic cabinet foot) the gate cannot help. Patches without valid
  MoGe points get no tile.
- Thin label spurs (labeller noise along an object) can leave small slivers of
  tile or of old surface next to objects.
- A chimney breast or pilaster is tiled (it reaches as high as the wall behind
  it), but low built-ins labelled wall are not; a wall seen only in a low gap
  under furniture, apart from its main part, is left untiled.
- Countertops are only found 600–1200 mm above the floor in MoGe's scale
  (single-photo metric depth can be 15–30 % off).
- Without MoGe-2 the floor scale assumes the photo was taken from ~1.4 m; the
  measure tool corrects it.
- Each selected surface is one flat plane (no L-shaped rooms, stairs or
  countertop front edges in one selection).
- Reflections only mirror what stands on the surface's far edge.
- **Licence:** the intrinsic decomposition (on by default when installed) is for
  academic use only and may be patented – not cleared for commercial use. Set
  `MARBLE_INTRINSIC=off` (or don't install it) for a commercial deployment; renders then
  use the blurred-photo shading. The SegFormer fallback label model is non-commercial too
  (see "Model licences").
- The intrinsic shading is an estimate: on a synthetic hard-edged cast shadow (light
  x 0.45) the new tile gets ~0.74 of the lit brightness (the blurred-photo fallback
  ~0.83), and a large old pattern can leave a faint residue (0.1–3 % contrast on
  the synthetic 600 mm checkerboards, which the photo shows at ~86 %). Very bright
  window light is clipped at 1.6x.
- The shop key is one shared secret (no shop accounts); uploaded rooms and renders
  are never cleaned up.
