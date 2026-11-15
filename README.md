# Marble Visualizer

Shopkeepers upload photos of their marble slabs and tiles with the real size;
customers pick a product, upload or take a photo of their room, and within a few
seconds see it laid on the right surfaces (floor, walls or countertops) in correct
perspective and real-world scale, with furniture and rugs left in front and clean,
straight edges along cabinets and walls. A surface can be split into parts with
different tiles (or none), and a wrong surface can be corrected with rough loops that
the model snaps to the real edges.

## Using it
**Shop page** (`/#shop`; the **shop icon** in the top bar of the customer page takes
you there; asks for the shop key when `MARBLE_SHOP_KEY` is set and keeps it in that
browser) – upload a straight, evenly lit photo of one slab or tile with:
- its real size in mm (this sets how big the pattern appears in rooms),
- its finish (polished / honed / matte),
- **the sections it is offered for** – floor, wall and/or countertop (one tile can
  be in more than one; the customers see it under each of them),
- for a **countertop**, how its edge looks: the **thickness** (12–100 mm, the form
  offers 20 / 30 / 40 / 60), the **overhang** (how far the slab reaches over its
  base, 0–40 mm; it decides how deep the shadow under it falls) and the **edge
  profile** (*eased* – a rounded, lit corner – or *square*). The thickness is
  what the countertop's front face is drawn with.

The shop is told when a photo is too coarse to show its pattern (fewer pixels
than millimetres): the slab's detail is spread over the surface, and a bigger
photo would show it better.

Two ways to add it:
- **Add to catalog** – the tile goes straight to the catalogue the customers see.
- **Save to my tiles** – the tile is kept in the shop's own library (*My tiles*),
  out of the customers' catalogue, to be used another time.

**My tiles** (the shop's library) is where the shop keeps its slabs for later:
- **Add to catalog…** puts a saved tile into the catalogue (its details come up
  first, so the same slab can be offered in another size); the catalogue gets its
  own copy of the photo, so the saved tile stays as it is;
- **Edit** changes what is stored (name, size, finish, sections, and the photo);
- **Forget** removes it from the library (the catalogue keeps its own copy).

**Catalog** (the products the customers see) has the same buttons:
- **Edit** changes a product of the shop's own (name, size, finish, sections, and
  the photo) – a customer's upload is shown too, but not changed;
- **See it in a room** opens the customer view with that tile picked, so the shop
  can put it in a room photo right away;
- **Delete** removes it from the catalogue.

**Section** (above the two lists) filters them: *All / Floor / Wall /
Countertop*. A tile that is in more than one section is listed under each of them.

**History** (the same page) says what the shop changed on its photos, newest first:
a tile saved, changed, given a new photo, published to the catalogue or forgotten
(with the photo it was about). Only the shop sees it.

The customers never see the library: only the shop page lists it. After a tile is
added the form is empty again, and a reload does not bring the picture back (the
browser would otherwise put the chosen file back into the input).

**See it in your room** (the customer page at `/`, phone first)
1. **Catalogue**: three tabs, *Floor tiles / Wall tiles / Countertops*. Each
   product has *See it in my room*. *Try my own tile* takes a photo of the
   customer's tile plus its size (presets 300×600, 600×600, 600×1200, 800×800 or
   custom mm) and floor, wall or countertop; it is visible only in that browser session and to
   the shop, never to other customers, and is not kept across visits.
   A tile of the shop's can also be opened straight from the shop page (*See it
   in a room*): the link `#tile=<id>` opens it in the room view.
2. **Photo**: take one (phones open the camera) or upload one. The browser
   shrinks it to 1600 px on the long side; *Scanning your room…* finds the floor,
   walls, ceiling, countertops and everything standing in front of them.
3. **Result**: a before/after slider. Chips choose *All walls* (default) or one
   wall (*Wall 1*, *Wall 2*, … numbered left to right) / one countertop. The
   product tray and the category tabs switch tile or category without uploading
   again; a floor tile and a wall tile (and a countertop slab) can be shown
   together, each removable. *Adjust* holds pattern, direction and joint width /
   colour. *Download* saves the result; *New photo* starts over with another room.
4. **Split into parts** (below the chips; pick one wall / countertop first when there are
   several): tap two points on the photo and the straight line through them splits the
   whole surface; draw as many lines as needed (2, 4, 6… parts). *Pick part* (or tap a part
   in the list), then pick its tile from the tray, *No tile here* (the photo stays) or
   *Main tile*. The lines and part tiles are saved with the room's scan; parts share the
   surface's perspective and tile grid. A line within a few degrees of the surface's own
   vertical / horizontal (a wall's; a floor's tile rows) snaps onto it. *Line n ×* removes a
   line (merged parts keep their tile if both halves had the same one, else go back to the
   main tile), *Remove all* the split. A drawn line has a white dot at each end: drag a dot
   to move that end (turn the line), or drag the line itself to move it whole; it snaps
   like a new line and the parts keep their tiles. *Undo* / *Redo* (Ctrl+Z / Ctrl+Y, or
   Ctrl+Shift+Z) step through every split change – lines drawn, moved or removed, part
   tiles – for the surface being split (up to 50 steps). A surface takes up to 12 lines.
   The address bar holds the room's link (`#room=…&kind=…&layers=…`): a reload, or the
   link sent on, reopens the room with its tiles, splits and part tiles.
5. **Fix a surface** opens the manual editor (below) when the scan missed or got
   a surface wrong; the corrected surface replaces the one picked in the chips (or
   the only one of its kind) and is kept with the room for later tile switches.
   With several walls / countertops and *All* picked, it first asks *Which wall is
   wrong?* (*Wall 1*, *Wall 2*, … or *Add a missing wall*). If the scan found nothing for
   the chosen product, the page says so and offers the same editor.

**Manual editor** ("Fix a surface"; the only mode when the scan is unavailable)
1. Pick the surface type. Fixing a scanned surface starts from the scan's own
   outline of it (and its quad); adding a missing one starts empty.
2. Correct the outline with rough loops; the model draws the exact edge inside each
   loop (SAM 2 + GrabCut, see `pipeline/lasso.py`):   - **Add** – circle a part that is missing (a corner, a strip along the wall); what
     looks like the surface is added. An object circled whole (a rug, a loose board) is
     added whole, to tile over it; an object the loop only crosses (the bucket next to
     the gap) stays out. What you add stays even where the scan called it an object.
     The tile over such an object is lit like the surface around it, so the object
     does not show through. When the scan wrongly made part of the surface one piece
     with a large object (the wall strip above a window, labelled as the window), a loop
     there only "crosses" that object and Add takes nothing: switch **Snap to edges** off
     and draw the shape exactly.
   - **Edge** – press and drag a straight line exactly along an edge (wall meets ceiling,
     a skirting, a counter's end, a wall meeting a pillar). Beside the drawn line only,
     the tile then stops exactly on it: what spills over is trimmed (up to 6 % of the
     photo's short side past the line) and gaps up to it are filled (up to 3 %; farther,
     e.g. a doorway, is left alone). The side with more of the surface is kept. No model
     is involved; what it fills is kept at save even over "objects".
   - **Cut** – circle furniture or anything else that should not be tiled; it comes out
     along its edges and the surface around it inside the loop stays.
   - **Redraw** – circle the whole surface, just outside its edges.
   - **Click** – the old way: click the surface (right-click / Shift+click excludes);
     starts a new selection.

   Loop shapes (Add / Cut / Redraw) are drawn as a **Circle** (freehand) or with **Points** (tap the corners; the
   points join into lines; tap the first point or *Finish shape* to close it; on a
   keyboard Enter / Backspace / Escape). **Snap to edges** (on) lets the model fit the
   shape to the photo; off, the shape is used exactly as drawn (manual correction: an
   exact shape is also kept as drawn at save, objects or not). A loop drawn close to the
   photo's edge counts as reaching it, so no strip is left along it. With the room's 3D
   points (MoGe), what a Redraw takes must lie on the surface's plane: a window reveal, a
   niche or furniture coloured like the wall stays out. Add is not depth-checked: it is
   your word. Fix each wall on its own: one selection is rendered with one perspective,
   so a selection reaching round a corner gets the wrong perspective on the second wall.
   *Undo* steps back one edit, *Back to scan* (or *Clear*) starts over. On a phone the
   editor shrinks the photo to the screen's height, so drawing never needs scrolling.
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

The side panel says how the perspective was estimated. The tile *size* is always
an estimate - a photo's depth is not exact - so measuring one edge you know is
recommended; the editor says so, and the result screen points at it.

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
   each countertop region gives a horizontal top (600–1200 mm above the floor) and
   **its front faces**: the surface's own front edge is read off the photo and
   straightened, so an L-shaped worktop gets one face per arm (one plane for the
   whole worktop matches neither and the tile's edge lands in the wrong place).
   The tile then wraps the edge by the **slab's thickness** (20–40 mm); the cabinet
   or the concrete below keeps the photo. The countertops are also **looked for in
   the room**: a worktop the labeller did not name (OneFormer calls a concrete
   worktop on open shelving a "shelf") is found from the depth – the object pixels'
   heights above the floor, and a horizontal plane per peak – so it is a surface and
   not furniture. Small surfaces (a table, a box) and the shelves under a worktop
   are left out. Small
   "object" specks on the open floor that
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

Results are cached in `storage/scans/{room}/` (`scan.json` with each surface's quad,
split lines and part tiles, `labels.png`, one alpha PNG per surface, `shading.npy`). A
tile switch only re-renders (**compose**): every chosen surface is rendered with its
layer's product and look into one image (floor, then walls, then countertops). Before
rendering, each surface's outline is **straightened** (`pipeline/straighten.py`): long,
nearly straight stretches (a cabinet base, a wall line, a window edge) become one clean
anti-aliased straight edge, on the photo's own line where LSD finds one along the whole
stretch (kept 1 px inside it), else through the middle of the wobble without tiling more
of an object than before; a short piece beyond a notch (a cup in front of a cabinet
base) joins the line on the other side; consecutive edges meet in sharp corners; curves
stay as they are. A **split** surface is rendered part by part
(`pipeline/partition.py`): each part's alpha is the surface's times its side of every
line, anti-aliased, so two tiles meet on a clean straight edge without a seam, and all
parts share the surface's plane and grid origin.

**A countertop's edge** (`pipeline/slab_edge.py`) is the part that makes a worktop read
as a slab rather than a decal:
- the **seam** is where the top's plane and the front face's meet – a straight line in
  the picture. The fitted face is tilted by a few degrees, so the seam *slopes* in 3D;
  the band is therefore measured from the seam line itself, per pixel (one height for
  the whole arm left the band's top edge wandering up to 17 px below the seam – the
  wobbly line along a worktop);
- the **band** is the slab's thickness below the seam, and the thickness is the
  **product's**: the scan keeps the geometry of the seam and the band is computed when
  the room is composed, so the same room can be shown with a 20 mm and a 40 mm slab
  without being scanned again;
- the face is **lit a shade darker** than the top it belongs to (every surface is lit
  to its own median, so a face and its top would otherwise end up the same tone), the
  top corner **catches the light**, a **hairline** sits under the slab and it casts a
  **shadow** on the base below (deeper with the overhang);
- where two arms of a worktop meet, the corner is drawn: a **crease** where the
  material wraps around it (the inside corner of an L), a **lit corner** where the two
  faces stand away from each other (the tip of a peninsula).

`MARBLE_SLAB_EDGE=on` turns this on; it is off by default until the side-by-side
with the reference island is signed off (`docs/acceptance-countertop.md`).

The texture is sampled **anisotropically** by default (`MARBLE_MIP=aniso`): the blur
level comes from the *minor* axis of a pixel's footprint and the texture is sampled
along the major one, so a surface seen at a grazing angle (the far end of a worktop)
keeps its detail across. The isotropic sampler kept only 47–54 % of the detail such a
surface could show. It is only used where the surface is actually seen at an angle; a
surface square to the camera is sampled the cheap way.

Without the label model or MoGe-2 (or if the scan fails) the room has no scan and
the customer gets the manual editor.

### Manual editor and rendering
1. **Segmentation** – SAM 2 (`facebook/sam2.1-hiera-small`) turns the clicks
   into a mask, preferring the whole surface over a single tile. Loops
   (`pipeline/lasso.py`) are decided by GrabCut in the loop's box: outside the loop
   nothing changes, inside the user's intent is the prior, SAM 2 (box and point prompts)
   sharpens it; objects in an Add / Cut loop are told apart with SAM point prompts and
   count as circled whole (meant) or crossed (drawn over). Without the AI packages a
   flood-fill + GrabCut fallback is used.
   A **countertop drawn by hand** gets its slab's face too, as the automatic scan
   gives it: the selection's front edge is split into straight runs (one per arm
   of an L), each run gives a vertical face plane, and the slab's thickness
   (the product's own) is drawn below it (`pipeline/slab_edge.py`).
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
   blurred at about one tile size *in real-world mm* instead. Where the tile covers
   an object the user added to the surface (a rug or board tiled over), the lighting
   is filled in from the surface around it, so the object does not show through.
   Polished marble gets a soft reflection.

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
npm run test       # the browser's own tests (vitest)
```
Or `npm run build` and open http://localhost:8000 (the backend serves `frontend/dist`).

Tests: `cd backend && .venv/Scripts/python -m pytest` – includes ray-cast
synthetic rooms with known camera pitch, roll, focal length and height, so the
geometry is checked against ground truth. The browser's tests are
`cd frontend && npm run test`: the units of the maths the browser reimplements
(the homography, the split parts) and their parity with the backend. The
expectations come from the backend itself:
`cd backend && .venv/Scripts/python scripts/make_parity.py` writes
`frontend/src/__fixtures__/parity.json` (rerun it after changing any backend
maths, and the frontend test points at what moved).

The render path is guarded the same way: `backend/tests/reference/` holds what it
produced before the slab-edge work, and `tests/test_reference.py` compares it
pixel by pixel. Re-freeze it after a deliberate change with
`cd backend && .venv/Scripts/python scripts/freeze_reference.py --update` (the
test tells you when it differs, and by how many pixels).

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
- `MARBLE_SLAB_EDGE=on` – the slab-edge rendering (a countertop's front face reads
  as a slab: its own tone, a highlight on the top corner, the crease where two
  arms meet, a contact shadow on the base below). **Off by default** until the
  side-by-side with the reference island is signed off
  (`docs/acceptance-countertop.md`); the numbers are in there, the judgement is
  yours;
- `MARBLE_GLOSS` – the soft reflection: `on` (default) is the finish's own
  strength, `off` is none, a number in [0, 1] is a multiplier of it;
- `MARBLE_SHADING_MODE` – how the room's light is applied to the tile: `full`
  (default) is the decomposed shading, cleaned and blurred a little; `lowfreq`
  blurs it much harder (the old pattern's residue cannot survive it); `flat`
  lights the tile evenly (the diagnostic);
- `MARBLE_MIP` – how the texture is sampled: `aniso` (default) takes the blur
  level from the *minor* axis of a pixel's footprint and samples along the major
  one, so a surface seen at a grazing angle keeps its detail across; `tri` is the
  isotropic trilinear (the blur level from the longer axis), which kept only
  47–54 % of the detail such a surface could show.
- `MARBLE_LABEL_FOLDING` – how the labeller's classes become the app's six codes:
  `top1` (default) – every query votes for the code of its *best* class, so the classes it
  hedges with are dropped; `sum` – every class votes for its code and a code's classes are
  added up. With "sum" the object bucket (a hundred class probabilities added up) always
  wins, and a kitchen counter – which the model calls "cabinet" *and* "counter" at the
  same time – is never recognised as one. `backend/scripts/compare_foldings.py` compares
  the two over real photos.
- `MARBLE_PROMOTE_COUNTERS=on` – also look for the worktops the labeller called
  something else (a kitchen unit it calls "cabinet"), by their height and their place
  in the picture. Off by default: it does not hold up on real kitchens yet (see
  "Known limits"). The worktops found in the room itself (which need no labelled
  counter to start from) are on by default: `MARBLE_WORKTOPS=off` turns them off.
- `MARBLE_STRAIGHTEN=off` – keep surface outlines as computed (default on: long, nearly
  straight stretches of an outline are rendered as one clean straight edge, on the photo's
  own line where it has one; curves stay).
- `MARBLE_EDGE_REFINE=off` – plain 1 px safety cut around objects on floors / walls
  (default on: the cut follows the photo's edges and thin tile slivers next to objects
  are dropped).
- `MARBLE_TRAINING_LOG=off` – stop collecting fine-tuning data. Default on: each
  room's automatic scan is copied once to `storage/training/{room_id}/auto/`, and every
  "Fix a surface" writes `storage/training/{room_id}/fixes/{time}-{surface}-{n}/`
  (`mask.png` = the user's selection, `start.png` = the scan outline they started
  from, `edits.json` = their loops, `added.png` / `cut.png` = what their add / cut
  loops changed, `meta.json` = kind, replaced surface, quad, mm sizes, room image,
  origin, number of loops). The room photo itself stays in `storage/rooms/`. These are
  customers' photos: cover them in your privacy / consent wording.
  `backend/scripts/export_training.py` turns the log into a dataset (photo, user mask,
  the scan's replaced alpha, scanned and corrected label maps (pixels the user circled
  in with *Add* count as the surface even where the scan said object), the loops and
  their masks for a later SAM fine-tune, `manifest.jsonl`;
  `--kind`, `--since`, `--out`). `backend/scripts/finetune_labeler.py <dataset>`
  fine-tunes the label model on it (backbone frozen by default, fits a 6 GB GPU; loss on
  the app's 6 codes, edges weighted up; held-out rooms scored before and after, in
  `report.json`) and saves to `storage/models/<family>-finetuned-<time>/`; point
  `MARBLE_LABEL_MODEL` at that folder to use it. Needs ≥ 100 fixes by default.

The models run on CUDA when available (the label and intrinsic models in fp16) and
on the CPU otherwise (slow, no 10 s promise); when the GPU runs out of memory the
label and intrinsic models retry once and then process that photo on the CPU (the
next photo uses the GPU again).

## Project layout
```
backend/app/main.py              FastAPI endpoints, serves /files and frontend/dist
backend/app/models.py            SQLModel tables (Marble, SavedTile, Event, Room) + tiny SQLite migration
backend/app/storage.py           local file storage under backend/storage
backend/app/pipeline/segment.py  SAM 2 / classical click segmentation
backend/app/pipeline/lasso.py    loop edits of a selection (redraw / add / cut): SAM 2 + GrabCut inside the loop
backend/app/pipeline/partition.py  split lines -> parts of a surface, anti-aliased part alphas
backend/app/pipeline/straighten.py straight, clean surface edges at render time (snapped to the photo's lines)
backend/app/pipeline/depth.py    MoGe-2 metric point map per room (optional)
backend/app/pipeline/labels.py   OneFormer / Mask2Former / SegFormer labels -> floor/wall/ceiling/countertop/object (optional)
backend/app/pipeline/intrinsic.py intrinsic decomposition -> room shading map, cached per room (optional)
backend/app/pipeline/layout.py   room planes (floor, ceiling, walls, countertops) from labels + points
backend/app/pipeline/objects.py  object outlines at full resolution (SAM 2 + GrabCut)
backend/app/pipeline/coverage.py per-surface alphas: straight seams, objects cut out
backend/app/pipeline/scan.py     room scan: surfaces as quads + grid origins, cache
backend/app/pipeline/slab_edge.py  the seam between a worktop's top and its front face, and the band below it
backend/app/pipeline/geometry.py surface plane estimation, homographies, quad validation
backend/app/pipeline/config.py   the MARBLE_* switches and the slab edge's constants
backend/app/pipeline/texture.py  slab photo -> tiled texture at real scale
backend/app/pipeline/render.py   texture onto the masked surface with lighting
backend/app/pipeline/sharpness.py how sharp is the tile, against the slab's own texture
backend/scripts/bench_scan.py    timing benchmark through the API (see above)
backend/scripts/freeze_reference.py  the reference renders: what the render path produces today
backend/scripts/diagnose_top.py    the countertop: how straight is its edge, how thick is its band,
                                   and how sharp is the tile on it (against the slab's own texture)
backend/scripts/make_scenes.py   renders samples/rooms/scene_*.jpg
backend/scripts/make_parity.py  the backend's maths as fixtures for the browser's tests
backend/scripts/compare_foldings.py  the two ways of folding the labeller's classes, side by side
frontend/src/pages/              Catalogue, RoomView (result, split mode, room link), Visualize (manual editor), ShopUpload
frontend/src/components/         CanvasEditor (loops, points, edge line, quad), SplitEditor (draggable lines), BeforeAfter, SurfaceChips, AdjustPanel, OwnTileForm
frontend/src/homography.ts       browser twin of geometry.py for the live grid
frontend/src/scale.ts           image px per screen px (the canvas may have no layout)
frontend/src/restore.ts         the room link and what it reopens with
frontend/src/roomUpload.ts      shrinking the photo and sending its EXIF head
frontend/src/__tests__/         the browser's tests (vitest)
frontend/src/partition.ts        browser twin of partition.py: part keys, part map, line snapping
samples/                         synthetic marbles and rooms (scene_*.jpg: ray-cast, not real photos)
docs/e1-sharpness.md             the experiment: what makes the countertop soft (the mip choice)
docs/acceptance-countertop.md    the countertop's acceptance: the numbers, on the two real kitchens
```

## API
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/marbles` | multipart: image, name, width_mm, height_mm, finish, `surfaces` (comma list of floor, wall, countertop; default all three), `source` (`shop` / `customer`), `session_id` (required for customer tiles); `thickness_mm` (12–100, default 20), `overhang_mm` (0–40, default 20) and `edge_profile` (`square` / `eased`, default `eased`) say how the slab's edge looks; `source=shop` needs the shop key (`X-Shop-Key`, when `MARBLE_SHOP_KEY` is set) |
| GET | `/api/marbles` | shop products; `?session_id=` adds that session's own tiles; `?all=true` everything (shop view; shop key) |
| GET | `/api/marbles/{id}` | one product, by its id (the ids are random: the way a photo's URL works) |
| PUT | `/api/marbles/{id}` | `{name?, width_mm?, height_mm?, finish?, surfaces?, thickness_mm?, overhang_mm?, edge_profile?}` → change a product of the shop's own (shop key) |
| POST | `/api/marbles/{id}/photo` | multipart: image → a new photo for a product (the old one goes; shop key) |
| DELETE | `/api/marbles/{id}` | remove a product (shop key) |
| GET | `/api/shop/tiles` | the shop's own tiles (its library, not the customers' catalogue; shop key) |
| POST | `/api/shop/tiles` | multipart: image, name, width_mm, height_mm, finish, surfaces, thickness_mm, overhang_mm, edge_profile → a saved tile (shop key) |
| PUT | `/api/shop/tiles/{id}` | `{name?, width_mm?, height_mm?, finish?, surfaces?, thickness_mm?, overhang_mm?, edge_profile?}` → change a saved tile (shop key) |
| POST | `/api/shop/tiles/{id}/photo` | multipart: image → a new photo for a saved tile (the old one goes; shop key) |
| POST | `/api/shop/tiles/{id}/publish` | the same fields as the PUT, optional → a catalogue product (its own copy of the photo; shop key) |
| DELETE | `/api/shop/tiles/{id}` | forget a saved tile (shop key) |
| GET | `/api/shop/history` | what the shop changed on its photos, newest first (shop key) |
| POST | `/api/rooms` | multipart: image → `id`, `image_url`, `width`, `height`, `scan` (runs MoGe-2, the room scan and the intrinsic shading when installed); `exif_head` (optional, the first 64 KB of the original photo) gives the server the photo's real focal length, which the browser's re-encode drops |
| GET | `/api/rooms/{id}` | the room (photo, size) with its current scan: reopening a room from its link |
| GET | `/api/rooms/{id}/scan` | `status` (`ok` / `unavailable`), `surfaces` [{`id` (`floor`, `wall-1`…, `counter-1`, `counter-1-edge`), `kind`, `label`, `quad`, `width_mm`, `height_mm`, `offset_mm`, `splits`, `parts`}] |
| POST | `/api/rooms/{id}/compose` | `{layers: [{surface_ids, marble_id, layout, grout_mm, grout_color, rotation_deg, finish?}]}` (1–3 layers, each surface in one layer; a countertop brings its front edge) → `image_url`; 409 without a scan, 400 if the product is not offered for a surface |
| POST | `/api/rooms/{id}/scan/surfaces` | `{kind, mask_id, quad, quad_width_mm, quad_height_mm?, replaces?}`: add a hand-selected surface (from `/segment`) to the scan, or replace one of the same kind; cut against the scan's objects → the new scan |
| POST | `/api/rooms/{id}/segment` | `{points, labels, surface}` → mask id, overlay, quad, `quad_width_mm`, `quad_height_mm`, `geometry_source` (`points` / `vanishing` / `fallback` / `manual`), `focal_px` |
| POST | `/api/rooms/{id}/segment/loop` | `{polygon, mode: redraw/add/cut, base_mask_id?, surface, snap?}` (`snap: false` = apply the shape exactly): edit a selection with a rough loop (add / cut need `base_mask_id`) → the same answer as `/segment`; the new mask records its parent, so the save knows what was added / cut |
| POST | `/api/rooms/{id}/segment/edge` | `{line: [x1, y1, x2, y2], base_mask_id, surface}`: the Edge tool – beside the drawn segment the selection's edge is made exactly straight (past the line trimmed up to 6 % of the photo's short side, gaps up to it filled up to 3 %, the side with more of the selection kept) → the same answer as `/segment`; 400 for a line too short or far from the selection, 422 if nothing changed. What it fills is kept at save like an add |
| PUT | `/api/rooms/{id}/scan/surfaces/{surface_id}/splits` | `{lines: [[x1, y1, x2, y2]…] (≤ 12), parts: {key: marble_id \| null}}`: split a surface with straight lines into parts (key: one `+`/`-` per line, the side of each line) and set each part's tile (null = none; unlisted = the layer's) → the new scan |
| POST | `/api/rooms/{id}/scan/surfaces/{surface_id}/selection` | a scanned surface as an editable selection: its outline as a mask, its own quad and size (the start of "Fix a surface") |
| POST | `/api/render` | room, mask, marble, quad, `quad_width_mm` (+ optional `quad_height_mm`), layout, grout, rotation, `surface` → result image URL; 400 for a crossed or degenerate quad. A `surface` of `countertop` also draws the slab's face below the front edge (as the automatic scan does) |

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
- Thin label spurs (labeller noise along an object) can leave small slivers of old
  surface next to objects; tile slivers under 3 px wide are removed. Render-time
  straightening only redraws long, nearly straight stretches (about 8 % of the photo's
  short side, or a shorter piece in line with one across a notch): shorter ragged
  stretches stay, and where two straight edges now meet in one corner a very thin
  sliver between them (e.g. floor behind a board lying against a cabinet) is left
  untiled. An edge snapped to a line of the photo may tile a few pixels the labels call
  an object (the photo is trusted there).
- A chimney breast or pilaster is tiled (it reaches as high as the wall behind
  it), but low built-ins labelled wall are not; a wall seen only in a low gap
  under furniture, apart from its main part, is left untiled.
- **Countertops** are found from the labeller's "counter" class **and from the room**
  (the depth's height peaks over the object pixels), because the labeller often
  calls a kitchen unit "cabinet" or a concrete worktop a "shelf" and never "counter"
  - then the worktop was not found at all. A worktop the labeller did not name is
  a horizontal plane at counter height that covers a good part of the picture; a
  free-standing table or a box is left out, and so are the shelves under a
  worktop. Its front edge is read off the photo and straightened (an L-shaped
  worktop gets one face per arm), and the tile wraps it by the **slab's
  thickness** (the product's own, 12–100 mm): the cabinet or the concrete below
  keeps the photo. The height range is wide (the depth's metric scale is off by
  15–30 %), so the counter's *size* is an estimate like the floor's, and the edge
  can be a few millimetres off the real one (the depth of a surface seen edge-on is
  unreliable).
  A countertop's **open end** (where the worktop stops and the slab's end face
  would show) is not drawn: it needs the worktop's depth at that end, which
  nothing measures, and a face drawn where there is none is worse than a missing
  one.
- **The slab's edge is behind a switch** (`MARBLE_SLAB_EDGE`, off by default)
  until the side-by-side with a reference island is signed off; the measurements
  are in `docs/acceptance-countertop.md`.
- **A slab's photo can be too coarse to show its pattern.** The shop is told when
  the photo has fewer pixels than millimetres; the detail is then spread over the
  surface and no renderer can bring it back.
- Without MoGe-2 the floor scale assumes the photo was taken from ~1.4 m; the
  measure tool corrects it. The photo's own focal length is used when the file
  carries one (the browser sends the photo's first 64 KB, where the EXIF block
  is); both that focal and the one the geometry model estimated are stored with
  the room, so they can be compared over time.
- Each selected surface is one flat plane (no L-shaped rooms, stairs or
  countertop front edges in one selection); a hand selection reaching round a corner
  renders the second wall with the first wall's perspective.
- Split lines are straight lines in the photo (so on the plane); parts are picked by
  tapping a spot of the surface itself (tapping an object in front picks nothing; the
  part list always works). Many lines slow composing (8 lines, up to 25 parts: ~2.5 s).
- A room's link (`#room=…`) opens the room, its photo and tiles for anyone who has the
  link (room ids are random, not guessable); a customer's own tile is not shown as the
  main tile in another browser (parts already set to it still render).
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
