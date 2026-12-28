# Marble Visualizer

A platform for marble and tile sellers. Every seller has an account with its
own catalogue; nobody else sees it. The admin sees every seller's catalogue,
and everything the sellers upload goes into the training corpus. The sellers
and the admin are the only people who use the app: nothing works without
signing in, and the customer has no account of their own. One thing works without:
a phone that scanned the QR on a seller's screen may look at that seller's tiles.

In the showroom, with the customer beside them, a seller uploads a photo of the
customer's room and the two see a tile laid on the floor, the walls or a
countertop in correct perspective and real-world scale, with furniture and rugs left in front and clean, straight edges along
cabinets and walls. A surface can be split into parts with different tiles (or
none), and a wrong surface can be corrected with rough loops that the model
snaps to the real edges.

`README.md` is the product, API, setup and environment reference; `CLAUDE.md`
has the implementation notes; `AGENTS.md` is the short list of what is easy to
get wrong.

## Using it
**Seller page** (`/#seller`; the **Sign in** link in the top bar leads there; a
seller signs up at `/#login` and is active at once) - upload a straight, evenly
lit photo of one slab or tile with:
- its real size in mm (this sets how big the pattern appears in rooms),
- its finish (polished / honed / matte),
- **the sections it is offered for** - floor, wall and/or countertop (one tile
  can be in more than one; it is listed under each of them),
- for a **countertop**, how its edge looks: the **nominal thickness** (12-100 mm,
  entered directly with -/+ controls in 1 mm steps and common presets), the
  **overhang** (how far the slab reaches over its base, 0-40 mm, also entered
  directly) and the **edge profile**: *square* (a crisp, sharp corner, the default
  for new products), *eased* (the corners just softened - about a pixel in a room
  photo), *bevel* (a 45° chamfer on top), *half bullnose* (a rounded top) or *full
  bullnose* (a rounded front). A cross-section previews the choices, to scale. The
  thickness is what the countertop's front face is drawn with; the room's own scale
  is still an estimate until it is measured in the editor.

The seller is told when a photo is too coarse to show its pattern (fewer pixels
than millimetres): the slab's detail is spread over the surface, and a bigger
photo would show it better.

**Adding a tile from a photo.** The photo may show the tile lying on a table or a floor,
at an angle: the background is removed and the tile straightened, like a document scanner,
but its colours are never touched. On a phone, *Scan with the camera* shows the tile's
outline live (green when the phone is still); on a PC, a chosen photo with a background
opens the same corner editor by itself. The four corners can be dragged (or moved with the
arrow keys); *Whole photo* and *Use the photo as it is* keep today's upload. The tile is cut
from the full-resolution photo, so it is stored at up to 2048 px. A blurred photo is warned
about (it is never refused), and so is a size whose shape differs from the photo's. The
camera opens only on https or on `localhost`: to try it on the Android emulator or a phone
on a USB cable, run `adb reverse tcp:8000 tcp:8000` and open `http://localhost:8000`
(`http://10.0.2.2:8000` works, but without the camera). `docs/acceptance-tile-scan.md`
records what it did on real images.

**Add to catalog** puts the tile in the seller's own catalogue.

**Catalog** (the seller's products):
- **Edit** changes a product (name, size, finish, sections, and the photo);
- **See it in a room** opens the room page with that tile picked, so the
  seller can put it in a room photo right away;
- **Delete** removes it from the catalogue.

**Section** (above the list) filters it: *All / Floor / Wall / Countertop*. A
tile in more than one section is listed under each of them.

**Your account** (the same page) holds the name, the shop's name and the
password.

**Admin page** (`/#admin`; the admin's link in the top bar) - every seller, with
what they have uploaded; every **room** (newest first: how many of its surfaces
someone fixed by hand, how many fixes are logged, and whether it is in the
benchmark - *Only rooms fixed by hand* narrows the list, *Open* opens the room);
every product with whose it is; and the **training corpus**: what has been kept from the sellers, ready to be
turned into a dataset. The admin can deactivate a seller, make one an admin, and
reset a password.

**Demo rooms** (`/#demo-rooms`; the admin's link in the top bar) - rooms the sellers
can use without a photo of their own. Take or upload a photo: it is scanned, and
nobody has it yet. *Check and edit* opens it in the room view, where wrong surfaces are
fixed like in any room. Then give it a name and a kind of room, and choose who has it:
tick *Every seller*, or pick a seller under *Who has which* and tick their rooms (*All* /
*None*; each seller shows how many they have). A seller finds them on the first screen,
by kind of room, and one click opens a copy of their own: no scan runs, only the
tile is drawn, and what they do to the copy never reaches the demo room or another
seller. Deleting a demo room leaves the copies already made.

**This room is correct** (the admin only, under a room's *Fix a surface* / *New
photo* buttons) saves the room, every surface as it is now, to the real-room
benchmark (below, under the training log). Fix every wrong surface first: the
benchmark trusts it completely. It shows how many rooms are saved, says when the
room was fixed again after it was saved (*Save again*), and *Remove* takes it out.

The **admin page's Rooms** do the same without opening a room: they start with who
uploaded rooms, a name opens that seller's photos, and each photo has a **tick**. Click
it when every surface is right: green means saved, and the label model is trained on it;
click again to take it out. Amber means the room was fixed again since: it is left out of
the training until it is ticked again. The rooms kept to judge a model
(`backend/scripts/*_holdout.json`) say so: they are never trained on, ticked or not.

**Sign out** is at the right end of the top bar on every page while signed in (and
in *Your account*).

**The room page** (at `/` once signed in, phone first; signed out, every address
shows the sign-in page)
1. **Catalogue**: the seller's own tiles, added on the seller page. There is no
   public catalogue: a product belongs to its seller.
2. **Photo**: take one (phones open the camera) or upload one. The browser
   shrinks it to 1600 px on the long side; *Scanning your room…* finds the floor,
   walls, ceiling, countertops and everything standing in front of them.
3. **Result**: a before/after slider. Chips choose *All walls* (default) or one
   wall (*Wall 1*, *Wall 2*, … numbered left to right) / one countertop; the mouse
   over the photo or over a chip lights that surface and shows its name. With one wall
   chosen, the tile picked (and its grout and pattern) is that wall's alone, so every
   wall can have its own; with *All walls*, one tile goes on all of them. The
   product tray and the category tabs switch tile or category without uploading
   again; a floor tile and a wall tile (and a countertop slab) can be shown
   together, each removable. *Adjust* holds pattern, direction and joint width /
   colour. For a countertop it also shows the slab-edge controls: thickness,
   overhang (in 5 mm steps, with presets) and the five corner profiles. Those are a
  room-preview override; the
   catalogue product keeps its own values. *Download* saves the result; *New
   photo* starts over with another room.
4. **Split into parts** (below the chips; pick one wall / countertop first when there are
   several): tap two points on the photo and the straight line through them splits the
   whole surface; draw as many lines as needed (2, 4, 6… parts). *Pick part* (or tap a part
   in the list), then pick its tile from the tray, *No tile here* (the photo stays) or
   *Main tile*. While drawing, two faint dotted lines show the surface's halves, up-down
   and across: a line drawn close to one goes exactly onto it. The lines and part tiles are saved with the room's scan; parts share the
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
     there only "crosses" that object and Add takes nothing: leave **Snap to edges** off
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
   keyboard Enter / Backspace / Escape). They start as Points with **Snap to edges** off.
   On, it lets the model fit the shape to the photo; off, the shape is used exactly as drawn (manual correction: an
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
   length. Or type the width of the yellow area directly. In a room with a scan,
   that size is the whole room's: every surface is drawn at the scale it gives
   (the photo's own estimate of a room's size is often 15-30 % off).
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
7. **Lighting** — an intrinsic decomposition splits the photo into albedo (the old
   tiles, grout, paint colour) and diffuse shading (shadows, darker corners, window
   light); only the shading is kept, for every later render of the room. The model
   is **Marigold IID Lighting v1.1** (`prs-eth/marigold-iid-lighting-v1-1`, through
   `diffusers`, fp16, ~2 s per photo on a laptop GPU; CreativeML Open RAIL++-M), on
   by default. `MARBLE_INTRINSIC=off` (or the model failing to load) lights the tile
   from the photo's luminance blurred in real-world millimetres instead.
   `scripts/compare_intrinsic.py` renders a room with and without the model.

Results are cached in `storage/scans/{room}/` (`scan.json` with each surface's quad,
split lines and part tiles, `labels.png`, one alpha PNG per surface, and `shading.npy`
+ `shading.json` - the lighting and the model that made it; a map from another
model than today's is ignored, and `scripts/relight_rooms.py` recomputes them). A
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
  **product's**: the scan keeps the geometry of the seam and the slab is built when the
  room is composed (`pipeline/countertop.py`), so the same room can be shown with a
  20 mm and a 60 mm slab without being scanned again. The face covers the cabinet
  behind it; only what stands in front of it (by its depth) keeps its pixels. A slab
  thinner than the photo's own edge sits on the platform: the old edge shows below it;
- the **overhang**: 20 mm is the photo's own front edge. A bigger one moves the slab's
  front out by the difference (the top fills the strip in front of the old edge); a
  smaller one keeps the edge (the photo cannot show what is under it) and only
  shortens the shadow under the slab;
- the **profile** is a cross-section: every pixel's view ray meets the slab's profile,
  and the light follows the turning surface - a bevel's bright strip, a bullnose's
  rounding, a full bullnose's darker underside;
- the face is **lit a shade darker** than the top it belongs to (every surface is lit
  to its own median, so a face and its top would otherwise end up the same tone), a
  **hairline** sits under the slab and it casts a **shadow** on the base below (deeper
  with the overhang);
- where two arms of a worktop meet, the corner is drawn: a **crease** where the
  material wraps around it (the inside corner of an L), a **lit corner** where the two
  faces stand away from each other (the tip of a peninsula).

The slab edge is on by default. `MARBLE_SLAB_EDGE=off` is the explicit rollback
switch. The slab face's top and bottom boundaries are anti-aliased so a straight
geometric seam does not become a jagged raster edge. The measurements and the
side-by-side acceptance are in `docs/acceptance-countertop.md`.

An **L-shaped worktop** is one top with a front face per arm; each face keeps to its
own arm, and the arms end at their corner. The worktops the label model did not name
(it calls a concrete worktop "shelf") are found in the room, but only among the
objects a worktop is mistaken for - never a basin, a toilet or a stove, whatever
their height. Rooms scanned before these fixes (`scan_version` below 3) can be
scanned again with `cd backend && .venv/Scripts/python scripts/rescan_rooms.py --run`
(a dry run without `--run`; the rooms a customer worked on are left alone).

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
   texture with mip-mapping (no moiré in the distance). By default the lighting
   comes from the old surface's luminance, low-pass filtered on the surface plane
   at about one tile size *in real-world mm* and normalised to the surface's
   median. With the lighting model (on by default), its cached diffuse
   shading replaces that fallback: it is cleared of dark/bright lines thinner
   than 30 mm on the plane (old grout the decomposition took for shading),
   lightly blurred (two grout widths) and clipped to 0.3–1.6, so shadows keep
   their edges and the old pattern stays out. With `MARBLE_INTRINSIC=off`, any
   cached model shading is ignored too. Where the tile covers
   an object the user added to the surface (a rug or board tiled over), the lighting
   is filled in from the surface around it, so the object does not show through.
   Polished marble gets a soft reflection.

### Accuracy
On the synthetic sample room (known camera, 600 mm tiles) MoGe-2 gets the focal
length within ~1 % and the perspective right (the quad is a true rectangle on the
floor), but the absolute scale ~16 % small – single-photo metric depth is the
weakest link. One measurement in the UI removes that error.

## Run (development)

A new PC, step by step (Ubuntu, then Windows with Postgres): [docs/setup.md](docs/setup.md).
What follows is the short version.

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
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

**The database** is Postgres: any server will do, and the app makes its own tables
when it starts. Once, make a login and two databases for it (the second is for the
tests), for example in `psql`:
```
create role marble login password '...';
create database marble owner marble;
create database marble_test owner marble;
```
and name them in the settings file (below):
```
MARBLE_DATABASE_URL=postgresql://marble:...@localhost:5432/marble
MARBLE_TEST_DATABASE_URL=postgresql://marble:...@localhost:5432/marble_test
```
Without `MARBLE_DATABASE_URL`, or with a database that does not answer, the server
does not start and says why. A change to a table is a revision in
`backend/migrations` (Alembic), applied when the app next starts: change the model
in `app/models.py`, then
`cd backend && .venv/Scripts/alembic revision --autogenerate --rev-id 0002 -m "what changed"`
and read what it wrote (the command compares the models with your own database, so
that must be reachable and up to date: start the app once first).

**Showing it on a phone.** The command above listens on this computer only
(`127.0.0.1`), so a phone cannot reach it. Two ways:
- *Same Wi-Fi, quick look:* add `--host 0.0.0.0` and open
  `http://<this computer's IP>:8000` on the phone (allow port 8000 for private
  networks in Windows Firewall). The camera tile scan needs https, so over
  plain http the seller gets "Choose a photo" instead.
- *A quick demo (https, a new address every time):* keep the server on
  `127.0.0.1:8000` and put a tunnel in front of it, e.g.
  `cloudflared tunnel --url http://127.0.0.1:8000`. Start uvicorn with
  `--forwarded-allow-ips 127.0.0.1` so it reads the caller's real address (the
  sign-in rate limits are per address: without it every seller is one caller)
  and the https scheme.

**A room photo from the phone.** The first screen on a computer shows a QR: scan it with
the phone, take or choose a photo there, and the room opens on the computer. A click on the
QR shows it large. The phone needs no sign-in; the code works once and ends after ten minutes.
*Visualize* on the phone opens the same app there, with this seller's tiles and demo rooms.
Once the photo is scanned its room opens on the phone by itself too: a copy, so the phone and
the computer can try different tiles. *Continue with your room* on the phone's first screen
leads back to it. For two hours the phone can lay tiles, split a surface and download the
picture; it cannot fix a surface, change a product or see the account, and it sees no room
but its own. The phone must reach the
app: open the page on the computer at the app's public (or Wi-Fi) address, or, where the
computer opens it as `localhost`, put that address in `.env.local`
(`MARBLE_PUBLIC_URL=https://<the app's address>`) and restart the server.

**Keeping it online from this PC** (a fixed address, up again after a restart):
1. *The address.* Buy a domain and add it to a (free) Cloudflare account. In the
   dashboard create a tunnel, run the install command it shows in a PowerShell opened
   as administrator (the tunnel is a Windows service from then on; the command holds a
   secret), and add a public hostname that points to `http://127.0.0.1:8000`. Make no
   cache rule for `/files` or `/api`: the app tells Cloudflare to keep neither, and a
   rule can overrule that (the photos are the sellers' own).
2. *The backup's folder.* Put `MARBLE_BACKUP_DIR=E:/marble-backup` in `.env.local`: a
   folder on another disk, or one a cloud service copies.
3. *The server and the nightly backup.* As administrator:
   `powershell -ExecutionPolicy Bypass -File backend\scripts\install_tasks.ps1`.
   It makes two scheduled tasks: the server starts with the PC, also when nobody signs
   in to Windows (`backend/serve.log`), and the backup runs at 03:00
   (`backend/backup.log`; `-BackupAt 21:30` for another time). `-Remove` takes both away.
   A server started by hand keeps the port: the task's waits until it stops.
4. *No sleep.* `powercfg /change standby-timeout-ac 0`.

After a backend edit, end the server's `python.exe`: the task starts it again in about
ten seconds. Cloudflare cuts a request after 125 s, and an upload waits its turn at the
GPU inside one request: about eleven uploads at the same moment reach that.

**Scanning on other PCs** (GPU workers). The app can leave the models to other machines:
each runs a small program that asks the app for rooms to scan and sends the scans back.
They connect to the app, nothing connects to them, so no router is touched; they need
no database and keep no photo. Any number may run, one a GPU, at home or rented.
Step by step, with the checks and what to do when something is wrong:
[docs/connect-gpu-pcs.md](docs/connect-gpu-pcs.md). In short:
1. *The app.* Make a key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`
   and put it in the app's `.env.local`, with the switch, then restart the app:
   ```
   MARBLE_GPU=workers
   MARBLE_WORKER_KEY=<the key>
   ```
   From then on the app loads no model itself: with no worker connected, an upload is
   told so (rooms scanned before still open, and their tiles change as always). To scan
   on the app's own PC too, run a worker there as well (its `MARBLE_SERVER` is
   `http://127.0.0.1:8000`).
2. *Each worker PC.* Get the code, make the Python environment with the ML extras (as
   above; Postgres and the frontend are not needed), and give its `.env.local`:
   ```
   MARBLE_SERVER=https://<the app's address>
   MARBLE_WORKER_KEY=<the same key>
   ```
   Try it: `cd backend`, `.venv/Scripts/python -m app.worker`. "connected to ..." means
   the app has answered; it stops with the reason when a model is missing. To start it with
   the PC, as administrator:
   `powershell -ExecutionPolicy Bypass -File backend\scripts\install_tasks.ps1 -Worker`
   (log: `backend/worker.log`).

The app's terminal (or `serve.log`) says who is there and which card did what:
```
19:04:12  INFO   workers   + office-pc (RTX 4060) joined (1 online)
19:05:40  INFO   workers   scan 4f2a: office-pc (RTX 4060) took it, waited 0.3s
19:05:58  INFO   workers   scan 4f2a: done by office-pc (RTX 4060) in 18.1s
19:06:03  INFO   app       image 4f2a: 1600x1200 drawn in 1.42s, 3.90s of CPU time (load 0.12s, outlines 0.35s, floor 0.41s, walls 0.46s, save 0.08s)
19:31:07  INFO   workers   - office-pc (RTX 4060) left after 26m: 1 scan (0 online: scans will be refused)
```
The finished image is drawn by the app, on its processor: the first time is the clock's, the CPU
time adds up all the cores (and whatever else the app did at that moment).
A worker stopped with Ctrl+C says goodbye and its room goes to another one at once. One
switched off, or without internet, "went silent" (told after 20 to 35 seconds): after 20
seconds another one takes the room. The scan switches (`MARBLE_LABEL_MODEL`, `MARBLE_WALL_TOPS`, ...) belong in the
workers' settings then, the drawing ones stay in the app's. After an update of the code,
update the workers too. Whoever has the key receives the sellers' room photos: give each
rented machine up with a new key.

**The backup** (`backend/scripts/backup.py`; `--to <folder>` for another place): a dump of
the database, the newest 14 kept, and a copy of the photos, the scans and the training
logs. The renders and the depth points are not in it, the app makes them again. To go
back, restore into an empty database and copy `files/` over `backend/storage/`:
```
pg_restore --no-owner -h localhost -U marble -d <an empty database> marble-<date>-<time>.dump
```

**The admin account** (the one that sees every seller's catalogue):
```
cd backend
.venv/Scripts/python scripts/create_admin.py --email admin@company.com --password "..."
```
The password can also come from `MARBLE_ADMIN_PASSWORD` (safer: a password on
the command line is visible in the process list) or be typed with `--prompt`.
It is idempotent: `--force` resets the password of an account that already exists.

The sellers sign themselves up at `/#login`.

**The settings file** (`.env.local` in the repository root, gitignored): the app
reads it when it starts, so a developer's own secrets do not have to be typed
into every shell. It holds `KEY=VALUE` lines:

```
MARBLE_ADMIN_EMAIL=admin@example.com
MARBLE_ADMIN_PASSWORD=...
```

What the shell already says wins - the file only fills in what is missing. The
admin's email and password are read from it, so
`.venv/Scripts/python scripts/create_admin.py` needs no arguments at all.

Model downloads (first use only): MoGe-2 ViT-L ~1.3 GB (Hugging Face cache; about
a minute and a half to load the first time), OneFormer Swin-L ~0.9 GB, SAM 2.1
small ~180 MB. The label model needs only `transformers` (installed above). The
Marigold lighting model is ~2 GB in the Hugging Face cache (downloaded on the first
upload, through `diffusers` from `requirements-ml.txt`).

Model licences (checked 2026-10-28 from the LICENSE files / Hugging Face model cards):
- **Marigold IID Lighting v1.1** (`prs-eth/marigold-iid-lighting-v1-1`, the default
  lighting model): CreativeML Open RAIL++-M - commercial use is allowed, under the
  licence's use-based restrictions (which must be passed on to whoever receives the
  model). Check the model card's licence before a commercial deploy.
- OneFormer Swin-L (`shi-labs/oneformer_ade20k_swin_large`): MIT (model card).
- SAM 2.1 (`facebook/sam2.1-hiera-small`, `sam2` package): Apache-2.0.
- MoGe-2 (`Ruicheng/moge-2-vitl-normal` at commit `cb0e8bb…`, `moge` package): MIT
  at that commit. On 2026-12-11 the author removed the weights from that repo and
  republished the same file (same sha256) as `microsoft/moge-2-vitl-normal` under
  CC BY-NC-SA 4.0 (non-commercial). The app loads the pinned MIT commit
  (`depth.DEFAULT_MOGE_REVISION`), never `main`.

Four licence questions that are **not settled** (none of the lines above clears
anything; each needs a person who can answer for it before the first paying seller
uses a deploy):
1. **OneFormer** (labels every upload): its code and model card say MIT, but the
   ADE20K site says its data is for non-commercial research, and a dataset card says
   BSD-3. Does the data's licence reach the weights?
2. **Mask2Former** (opt-in): its model zoo says CC BY-NC 4.0 while its model card
   says "other". Is it ever chosen on a commercial deploy?
3. **Marigold** (lighting): CreativeML Open RAIL++-M allows commercial use under its
   use restrictions, which must be passed on. Has the model card been read, and are the
   restrictions passed on, before the deploy?
4. **MoGe-2** (depth for every upload): the pinned commit says MIT, but the author
   relicensed the same weights CC BY-NC-SA 4.0 on 2026-12-11. Does the earlier MIT
   grant still cover a commercial deploy?
- Mask2Former (`facebook/mask2former-swin-large-ade-semantic`, opt-in): the model card
  says "other"; the Mask2Former model zoo says CC BY-NC 4.0, so treat it as
  non-commercial until somebody who can answer for it says otherwise.

Speed on a warm server (RTX 4050 laptop, 6 GB; `backend/scripts/bench_scan.py`,
1600 px photos, with the depth gate; measured 2026-10-28 with the earlier lighting
model): upload → first finished result 1.8–5.0 s (target < 10 s; labels ~0.22 s of
it), tile switch 0.5–2.2 s (target < 3 s). The Marigold lighting adds ~1.5–2 s to the
upload (2026-11-27: 162 rooms relit in 325 s) and ~0.1–0.2 s to a surface's first
render; its lighting is then cached in process, so tile switches skip it. The first
upload after a server start also loads the models (~15–20 s once downloaded, plus
Marigold's own load).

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
"bench tile" products to the server's database and storage (give the server
another `MARBLE_DATABASE_URL` and `MARBLE_STORAGE` to keep them out of your dev data). `scripts/make_scenes.py` re-renders
the synthetic sample rooms.

Frontend:
```
cd frontend
npm install
npm run dev        # http://localhost:5173 (proxies /api and /files to :8000)
npm run test       # the browser's own tests (vitest)
```
Or `npm run build` and open http://localhost:8000 (the backend serves `frontend/dist`).

Tests: `cd backend && .venv/Scripts/python -m pytest` (the tests that use the
database need `MARBLE_TEST_DATABASE_URL`, see above; the rest need no Postgres) –
includes ray-cast
synthetic rooms with known camera pitch, roll, focal length and height, so the
geometry is checked against ground truth. The browser's tests are
`cd frontend && npm run test`: the units of the maths the browser reimplements
(the homography, the split parts) and their parity with the backend. The
expectations come from the backend itself:
`cd backend && .venv/Scripts/python scripts/make_parity.py` writes
`frontend/src/__fixtures__/parity.json` (rerun it after changing any backend
maths, and the frontend test points at what moved).

The render path is guarded the same way: `backend/tests/reference/` holds the
ordinary render, and a folder per variant (`tests/render_cases.VARIANTS`: the eased
and half-bullnose profiles, a thick slab with an overhang, and `edge-off`, the
explicit edge-lighting rollback) the same scenes rendered that way.
`tests/test_reference.py` compares them pixel by pixel.
Re-freeze them after a deliberate change with
`cd backend && .venv/Scripts/python scripts/freeze_reference.py --update` (the
test tells you when it differs, and by how many pixels).

Env vars:
- `MARBLE_ENV_FILE` - a settings file to read instead of the repository's
  `.env.local` (a deployment keeps its own outside the repository);
- `MARBLE_ALLOWED_ORIGINS` - the origins the API answers to, comma separated.
  The app and its API are one origin, so nothing is needed by default; a
  frontend served from somewhere else lists its origin here. A wildcard is not
  possible: the browser refuses credentials with one, and the session travels
  in a cookie;
- `MARBLE_PUBLIC_URL` - the address a phone reaches the app at (`https://...`), used in the
  first screen's QR when the computer opened the app as `localhost`;
- `MARBLE_SECURE_COOKIES` - `1` marks the session cookies `Secure` (production
  behind TLS), `0` never does, `auto` (the default) only over https;
- `MARBLE_GPU` - `here` (the default: the models run in the app) or `workers` (they run on
  the machines that ask for work); `MARBLE_WORKER_KEY` - the key the workers show (at
  least 24 characters, the same on both sides); `MARBLE_SERVER` - on a worker, the app's
  address;
- `MARBLE_BACKUP_DIR` - where `scripts/backup.py` copies the database and the files;
  `MARBLE_PG_BIN` - Postgres' `bin` folder, when it is neither on the PATH nor where
  Windows installs it;
- `MARBLE_PBKDF2_ROUNDS` - the rounds the passwords are hashed with (600000 by
  default; a test lowers them);
- `MARBLE_LOGIN_LIMIT`, `MARBLE_LOGIN_WINDOW`, `MARBLE_LOGIN_ACCOUNT_LIMIT`,
  `MARBLE_SIGNUP_LIMIT`, `MARBLE_SIGNUP_WINDOW` - the rate limits on signing in
  and signing up (per caller and per account);
- `MARBLE_DATABASE_URL` - the Postgres database the rows are in
  (`postgresql://user:password@host:5432/name`). Required: there is no other
  database the app runs on. `MARBLE_TEST_DATABASE_URL` - the database the tests
  fill and empty (each test in a schema of its own, dropped when it ends); the tests
  never touch the first one;
- `MARBLE_STORAGE` - the folder for the files (photos, scans, renders; default
  `backend/storage`);
- `MARBLE_S3_BUCKET` - a bucket for the files that must outlive this machine's disk
  (S3, or any store that speaks its protocol). With it, every product photo is
  written there too, and each room's photo, scan and fine-tuning log are copied
  there in the background after every change; a file this machine does not hold (a
  new server, a wiped disk) is fetched back the first time it is asked for. A
  room's depth points and lighting map are not kept: they are made again from its
  photo. Unset (the default) the files are on this machine only.
  `MARBLE_S3_ENDPOINT` is the store's address (left out: AWS's own),
  `MARBLE_S3_ACCESS_KEY` and `MARBLE_S3_SECRET_KEY` its keys, `MARBLE_S3_REGION` its
  region (default `us-east-1`). The bucket stays private: the app serves the files;
- `MARBLE_SELLER_TRAINING_LOG=off` - stop collecting the sellers' training
  corpus (their uploads, their photo revisions and their edits). Default on:
  the corpus is the material a model would be trained on;
- `MARBLE_AUDIT_ADMIN`, `MARBLE_AUDIT_ADMIN_PASSWORD` - the account
  `scripts/audit_isolation.py` uses to check the admin's view (it checks the
  sellers' isolation without one);
- `MARBLE_SEGMENTER=classic` – skip SAM 2 (clicks and object outlines use the
  classical path); `MARBLE_SAM_MODEL` (default `facebook/sam2.1-hiera-small`);
- `MARBLE_GEOMETRY=classic` – skip MoGe-2 (this also turns the room scan off);
  `MARBLE_MOGE_MODEL` (default `Ruicheng/moge-2-vitl-normal`); `MARBLE_MOGE_REVISION`
  (the commit to load; the default model is pinned to its MIT commit, another model
  loads its `main` unless this is set); `MARBLE_GEOMETRY=da3` – Depth Anything 3
  instead (`depth-anything/DA3METRIC-LARGE` for the depth, `DA3-BASE` for the focal
  when the photo has no EXIF; both Apache-2.0), a candidate to replace MoGe-2 and
  not the default: its geometry is measurably less consistent on our rooms
  (`docs/depth-model-alternatives-2026-12-11.md`). Install it as
  `requirements-ml.txt` says. `MARBLE_DA3_RES` (default 504) is its input size;
- `MARBLE_LABELER=off` – skip the label model, i.e. no automatic scan (manual
  editor only); `MARBLE_LABEL_MODEL` – the label model's checkpoint id: default
  `shi-labs/oneformer_ade20k_swin_large` (OneFormer, ~0.22 s per photo, ~1 GB of
  GPU memory at peak), `facebook/mask2former-swin-large-ade-semantic` (Mask2Former,
  ~0.17 s; less accurate on our test rooms), or a fine-tuned folder whose name
  contains `oneformer` or `mask2former`. Any other id, or a chosen model that fails
  to load or to label a small test image, means no labeller (a warning in the log):
  the scan says "unavailable" and the manual tools still work. Nothing else is tried;
  SegFormer-B5, the old fallback, was non-commercial and has been removed.
- `MARBLE_INTRINSIC` – light the tile with the Marigold lighting model's shading; **on
  by default** (`auto`). `off`: new uploads do not create model shading and any cached
  `shading.npy` is ignored, so the tile is lit from the blurred photo instead. A
  room's cached shading records the model that made it (`shading.json`); one made by
  an earlier model is ignored until `scripts/relight_rooms.py` recomputes it.
- `MARBLE_LOG=debug` - everything in the log of the app or of a worker: every request, the
  steps inside a scan, the libraries' own lines. Without it only the workers, the scans, the finished images,
  the changes made by hand, the refused / failed / slow (over 5 s) requests, the warnings
  and the errors. `NO_COLOR=1` - no colour in the terminal (a log file never has any);
- `MARBLE_PRELOAD` – load the models (MoGe, the label model, SAM 2, Marigold) when the
  server starts, in the background, so the first upload does not wait for them
  (about 30 s). **On by default**; `off` loads each on first use (the tests set it).
- `MARBLE_MOGE_PARK` – keep MoGe-2 on the CPU between photos and move it to the GPU
  only while it runs (about 1 s per photo). **On by default**: on a 6 GB GPU the
  four models did not fit together, the driver paged GPU memory into system RAM and
  Marigold took 16-90 s per photo instead of 2.5 s. `off` keeps MoGe on the GPU (a
  larger card). Marigold's text encoder leaves the GPU too, once the fixed empty
  prompt is embedded (the output is identical).
- `MARBLE_SLAB_EDGE` – the slab-edge rendering (a countertop's front face reads
  as a slab: its own tone, the profile's light, the crease where two arms
  meet, a contact shadow on the base below). **On by default**; set it to `off`
  only as an explicit rollback. The acceptance measurements are in
  `docs/acceptance-countertop.md`;
- `MARBLE_BAND` – off by default; `MARBLE_BAND=on` re-tones the rim of old surface
  around objects in the room view to the new tile (experimental: it can roughen
  edges that were clean, see `docs/acceptance-edges.md`);
- `MARBLE_FLOOR_RECLAIM` – off by default; `on` gives the floor back the pieces the
  label model called wall that lie level on the floor's plane with no wall rising from
  them (the bright floor of a window bay). Read on every scan;
- `MARBLE_WALL_MERGE_GUARD` – off by default; `on` keeps a wall its own plane where the
  scan would join it to a near-parallel surface (a box 12 cm in front of it) as one plane
  that fits neither. Read on every scan;
- `MARBLE_BENT_WALL_MERGE` – off by default; `on` joins a second wall plane to the wall it
  repeats: most of its points lie within the larger plane's own band (a long wall the depth
  map bends was found as two walls, with a torn edge between them). Read on every scan;
- `MARBLE_WALL_TOPS` – off by default; `on` judges "a cabinet in front of a wall" by the two
  planes' tops as well as their middles, so a half wall under a beam on the same plane stays
  a wall (it only ever keeps a wall). Read on every scan;
- `MARBLE_LATE_WALL_CAP` – on by default: a room is offered at most four walls, counted among
  the walls the furniture rule left. `off` counts them in the plane search as before, where
  a plane later dropped as furniture could take a real wall's place (a bare room: five wall
  planes, the back wall the fifth by size, three walls offered). Read on every scan;
- `MARBLE_WALL_CROSSINGS` – on by default: a wall ends where it ends. Where one wall's plane,
  taken as infinite, passes through another wall, the second wall's pixels along that line were
  given to the first (a strip of the first wall's tile, in its own grid, down the middle of the
  second, with a bare patch at its foot); they are the second wall's. `off` leaves every pixel
  with its nearest plane as before. Read on every scan;
- `MARBLE_PILASTERS` – on by default: a pillar that is a flat piece of a wall (the label model
  calls it "column", an object) joins that wall and is tiled with it: flat, parallel to the
  wall, within 300 mm of its plane, beside it and behind no other wall's plane (not a pier seen
  through a doorway). A free-standing or round column stays an object. The same for a pillar
  the label model already calls wall but whose face stands in front of the wall's plane, so
  that no wall had it (a corner column between two tiled walls); such a face must stand 1 m tall
  (a skirting or a low cupboard front the model calls wall is left). `off` leaves both as before.
  Read on every scan;
- `MARBLE_WALL_MIN_BAND` – off by default (it failed the gate of 2026-12-21: on one benchmark room it
  tiled a stone door jamb beside a near wall, `docs/acceptance-bare-walls.md`); `on` gives every wall plane a band of at least 40 mm
  (half its distance, for a wall under 80 mm away). The band is a share of the plane's distance, so a wall the
  camera stands beside had almost none (a real room: the camera 181 mm from a wall, a band of 7 mm,
  the wall's own points 14 mm off its plane dropped, half the wall bare). Read on every scan;
- `MARBLE_WALL_LEFTOVERS` – on by default (`off` leaves such a piece as the photo): the scan tiles a pillar or a box the label
  model called wall but no wall plane held, as a box with a face to each side (the faces of one
  group, like the box a person marks in Fix a surface: soft, straight edges, at most three a room).
  Only a piece that stands before a wall it is parallel to (at most 1 m before it, no deeper than
  1.5 m) and 1 m tall is a box; any other piece stays bare. Off, the scan still records why each
  bare piece is bare (`scripts/bare_walls.py` lists them). Read on every scan;
- `MARBLE_WALL_PIECES` – on by default (`off` leaves the walls as the planes gave them): a wall is one wall.
  Of a wall's pieces the largest is the wall; a speck (under 0.1 % of the photo) and a piece
  that the floor's or another wall's tile cuts off from it (what is seen through the next wall's
  doorway, on this wall's plane) are taken from it and stay the photo. A wall that a pillar, a
  shelf, a worktop or a loft's slab cuts in two stays one wall. In the scan, and again when the
  room is drawn (straightening leaves slivers of its own). The benchmark counts what is left
  apart (`wall apart`). Read on every scan and every drawing;
- `MARBLE_CLEAN_SEAMS` – on by default (`off` draws the seams as before): when the room is drawn,
  the hairline of photo that straightening opens between two tiles that met in the scan is
  closed (the surface drawn first reaches under the next one's edge), and a corner's seam is
  moved onto the corner only where both walls stand beside it (a wall with a doorway at the
  corner took a tab of its neighbour's jamb). Nothing is tiled that the scan did not tile. Read
  on every drawing;
- `MARBLE_SEAM_ENDS` – off by default; `on` ends a seam where the surface ends: near a seam
  a plane takes a pixel labelled another surface only where its own pixels lie across the
  seam from it (past a wall's end, the floor seen through a doorway got a tab of wall tile).
  Seams with the ceiling are left as they are. Read on every scan;
- `MARBLE_SKIRTING` – off by default; `on` lets the room view draw a skirting: a 100 mm
  strip of the floor's tile standing upright along the foot of each wall
  (`pipeline/skirting.py`), which the compose request turns on or off (`skirting`, on
  when left out; off carries the wall's tile down to the floor line). Either way the
  walls are closed down to their floor line and the floor under them. A wall whose
  frame does not meet the floor where the photo shows it (more than 50 mm off) is left
  as it was, and there is no band where no wall stands above it (a door's threshold). While the switch
  is off the room view is drawn as before, whatever the request says. Read on every
  compose; the benchmark's drawn outlines follow it (its result records `skirting`);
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
- `MARBLE_EDGE_TRUST=off` – reserved (`pipeline/edges.py`). Nothing reads it yet: the two
  rules it was made for (moving an object's outline onto the photo's edge, dropping the
  safety ring there) were measured and parked, see `docs/acceptance-edges.md`.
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
  `--kind`, `--since`, `--out`, `--exclude-rooms scripts/benchmark_holdout.json` to leave
  out the benchmark's holdout rooms; it may be given more than once). `--finished` is the
  one to train on: one sample per room saved with **This room is correct**, with all its
  corrections in one label map and a `preview.jpg` to check.
  `backend/scripts/split_countertop.py` draws, once, the finished kitchens kept for the
  test. `backend/scripts/finetune_labeler.py <dataset>`
  fine-tunes the label model on it (backbone frozen by default, fits a 6 GB GPU; loss on
  the app's 6 codes, edges weighted up; held-out rooms scored before and after, in
  `report.json`) and saves to `storage/models/<family>-finetuned-<time>/`; point
  `MARBLE_LABEL_MODEL` at that folder to use it. Needs ≥ 100 samples by default. The whole
  way, on another PC's GPU too: [docs/train-on-another-gpu.md](docs/train-on-another-gpu.md).
- **The real-room benchmark** (`backend/scripts/benchmark.py`) is the judge of any such
  change. A room whose every surface a person corrected in the editor is frozen as
  ground truth, in `storage/benchmark/`: signed in as the admin, open the room (the
  admin page's **Rooms** show each seller's rooms, what was fixed by hand and whether each
  is in the benchmark; the tick there is the same button), press **This room is correct** under the room (it says when the room was fixed again after it was saved,
  and can save it again or remove it), or run `--add <room>`. `--run` scans each photo as
  an upload does, in memory, and scores it per kind: IoU, missed surface, extra tile,
  the outline's F-score, and tile on objects. It also charges each wrong pixel to the
  label model (its own code was already wrong there) or to the steps after it.
  `--compare A.json B.json` gives the difference between two runs, for example with
  and without a fine-tuned `MARBLE_LABEL_MODEL`. Train the label model only where
  the benchmark charges the errors to it.
  It also measures the edges, each on the scan's alphas and on the alphas the room view
  draws (`services/drawing.py`'s `drawn_outlines`, the compose's own call): the outline
  within 1, 2 and 3 px, the floor/wall seam (distance, gap, climb), the untiled halo
  around objects and its counterweight, object pixels that got tile. Every edge number
  is given over all edges and over the edges a person drew (from the fix records in
  `storage/training/`; "too few to judge" under 100 px); summaries are medians and, in
  `--compare`, counts of rooms that moved. `--split holdout` / `--split tuning` runs one
  half of `backend/scripts/benchmark_holdout.json` (12 rooms nothing is tuned on; the
  fine-tune refuses to train on them), `--split countertop` the test kitchens;
  `--gate OLD.json NEW.json`, given for `countertop` and for `holdout`, says PASS or FAIL for a
  new label model; `--timing` times every step of an upload in
  memory. The baseline is `docs/benchmark-2026-12-06.md`.
- **The straight-edge probe** (`backend/scripts/edge_probe.py --split tuning --out storage/diag/edge-probe`, read-only) measures how far each drawn outline wobbles, what lies across it and which step made the wobble; the result is `docs/edge-probe-2026-12-06.md`.

The models run on CUDA when available (the label model and the lighting model in
fp16) and on the CPU otherwise (slow, no 10 s promise). The server loads all four at
startup, in the background (`MARBLE_PRELOAD`, ~30 s), so the first upload does not
wait for them. On a 6 GB GPU they only fit because MoGe-2 waits on the CPU between
photos (`MARBLE_MOGE_PARK`) and Marigold's text encoder leaves the GPU once it has
embedded its empty prompt: past the card's memory, Windows pages it into system RAM
without an error and Marigold goes from ~2.5 s to 16-90 s per photo. When the GPU
runs out of memory while labelling, the label model retries once and then labels
that photo on the CPU (the next photo uses the GPU again); a lighting model that
cannot be loaded on the GPU stays on the CPU until the server restarts.

## Project layout
The folder map, where new code goes, the layer rules and the gates before a commit are in
[`docs/PROJECT.md`](docs/PROJECT.md): one page, kept true by `backend/tests/test_project_doc.py`.

## API
Every route but signup, login, logout and health needs a session (401 without one); the
two a phone calls after scanning a QR need that QR's code instead. That code also starts the
phone's visit (a cookie of its own, two hours): with it the phone may call the routes that
list the tiles and the demo rooms, upload a room, and show, split and compose a room of its
own visit. Every other route answers a visit 403.
A product and a room belong to whoever added them: somebody else's answers 404, on
every route that takes its id, and only the admin has every seller's.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/signup` | `{email, password, display_name?, shop_name?}` -> a seller account, signed in (the session is an httpOnly cookie) |
| POST | `/api/auth/login` | `{email, password}` -> the account, signed in (the same answer for a wrong email and a wrong password) |
| POST | `/api/auth/logout` | end the session at once |
| GET | `/api/auth/me` | the signed-in account (401 when nobody is signed in) |
| PATCH | `/api/auth/me` | `{display_name?, shop_name?}` -> the account |
| POST | `/api/auth/me/password` | `{current_password, new_password}` -> the password is changed and the other sessions end |
| GET | `/api/marbles` | the caller's own catalogue (signed in; 401 otherwise). There is no public catalogue |
| POST | `/api/marbles` | multipart: image, name, width_mm, height_mm, finish, `surfaces` (comma list of floor, wall, countertop), `thickness_mm` (12-100, default 20), `overhang_mm` (0-40, default 20) and `edge_profile` (`square` / `eased` / `bevel` / `half_bullnose` / `full_bullnose`, default `square`) -> a product of the caller's own catalogue (signed in; 401 otherwise); optional corners (four [x, y], 0..1): the tile is cut out and straightened |
| GET | `/api/marbles/{id}` | one product, if the caller may see it (signed in; somebody else's answers 404) |
| PUT | `/api/marbles/{id}` | `{name?, width_mm?, height_mm?, finish?, surfaces?, thickness_mm?, overhang_mm?, edge_profile?}` -> change a product of the caller's own |
| POST | `/api/marbles/{id}/photo` | multipart: image -> a new photo for a product of the caller's own (the old one goes); optional corners (four [x, y], 0..1): the tile is cut out and straightened |
| DELETE | `/api/marbles/{id}` | remove a product of the caller's own |
| POST | `/api/seller/tile-scan/detect` | multipart: image -> `{corners, found, aspect, blur_px, sharp}`: where the tile is in the photo (nothing is stored) |
| POST | `/api/seller/tile-scan/preview` | multipart: image, corners, aspect -> a small JPEG of the tile cut out and straightened (nothing is stored) |
| GET | `/api/admin/sellers` | every account, with what each has uploaded (admin only) |
| PATCH | `/api/admin/sellers/{id}` | `{role?, is_active?, display_name?, shop_name?}` (admin only) |
| POST | `/api/admin/sellers/{id}/reset-password` | `{password}` (admin only) |
| GET | `/api/admin/marbles` | every seller's products, `?seller_id=` to pick one (admin only) |
| GET | `/api/admin/training` | what the training corpus holds (admin only) |
| GET | `/api/admin/room-sellers` | who uploaded rooms, the latest upload first: [{`owner_id`, `seller`, `email`, `rooms`, `saved` (as correct), `changed` (fixed again since), `last_at`}] (admin only) |
| GET | `/api/admin/rooms` | every room, or one seller's (`?seller_id=`), newest first, a page at a time (`limit`, default 50, from `offset`): `rooms` [{`id`, `image_url`, `created_at`, `owner_id`, `seller`, `preset`, `preset_name`, `tiles` [{`surface`, `name`}: what was laid on it], `last_render_url` (its last finished picture), `scan_status`, `surfaces`, `hand_surfaces`, `fixes`, `in_benchmark`, `changed_since`, `held_out` (kept to judge a model, never trained on)}], `total`, `benchmark_rooms` (admin only) |
| GET | `/api/admin/tile-use` | which tiles were laid on the most rooms, first: [{`marble_id`, `name`, `seller`, `rooms`, `last_at`}] (admin only) |
| POST | `/api/admin/rooms/{id}/preset` | `{name}` -> a demo room every seller has, made from any room as a copy of the admin's own: `{id, name, category, shared, image_url, width, height}` (admin only) |
| GET | `/api/admin/demo-rooms` | the demo rooms, newest first: [{`id`, `name`, `category`, `everyone` (every seller has it), `sellers` (the ids of those it was given to), `image_url`, `width`, `height`, `scan_status`, `surfaces`, `hand_surfaces`}] (admin only) |
| PUT | `/api/admin/demo-rooms/{id}` | `{name, category?, everyone?}` -> make a room of the admin's own a demo room, or change one; taking it back is `DELETE /api/rooms/{id}/preset` (admin only) |
| PUT | `/api/admin/sellers/{id}/demo-rooms` | `{room_ids}` -> this seller has exactly these demo rooms, and the ones every seller has (admin only) |
| GET | `/api/admin/rooms/{id}/label-check` | the model check: per kind (`floor`, `wall`, `countertop`) what the label model called it against what the scan tiles as it, at the photo's full size (`model_px`, `ours_px`, `both_px`, `model_only_px`, `ours_only_px`, the same as `_pct` of the photo, `kept`, `agreed`, `iou`), `source` (`model`, or `scan-labels` for a scan that kept no `classes.png`), and the maps as small grey PNGs (`codes_png`, `ours_png`, `classes_png`) with `class_names`; 409 without a scan (admin only) |
| GET | `/api/admin/benchmark/{room_id}` | whether the room is in the real-room benchmark: `in_benchmark`, `frozen_at`, `hand_surfaces`, `rooms` (how many), `changed_since` (fixed again after it was saved) (admin only) |
| POST | `/api/admin/benchmark/{room_id}` | "This room is correct": save the room's surfaces, as they are now, as ground truth (again replaces); the same answer (admin only) |
| DELETE | `/api/admin/benchmark/{room_id}` | take the room out of the benchmark (admin only) |
| POST | `/api/rooms` | multipart: image -> `id`, `image_url`, `width`, `height`, `preset` (null), `scan` (runs MoGe-2, the room scan and the room's lighting, Marigold by default; one room at a time: `ticket`, optional, 8-64 letters, digits, `-` or `_`, is what `/api/scan-queue/{ticket}` is asked with while the upload waits); `visit` (optional, from `/api/phone-upload/{id}`): the phone the photo came from gets a copy of the scanned room; `exif_head` (optional, the first 64 KB of the original photo) gives the server the photo's real focal length, which the browser's re-encode drops |
| GET | `/api/rooms/{id}` | the room (photo, size, `preset`: `{name, shared}` or null, `mine`: whether it is the caller's own - the admin opens every room, only its owner keeps it as a preset) with its current scan: reopening a room from its link |
| POST | `/api/phone-upload` | a new code for the QR -> `id`, `code`, `public_url` (null unless `MARBLE_PUBLIC_URL` is set) |
| GET | `/api/phone-upload/{id}` | `{state, visit}`: `waiting`, `opened` (the phone has the page), `arrived`; `visit` is the phone's (null before it is there); 404 once it has ended |
| GET | `/api/phone-upload/{id}/photo` | the phone's photo, until the link is deleted |
| DELETE | `/api/phone-upload/{id}` | end the code; its photo goes with it |
| POST | `/api/phone-upload/opened` | the phone (header `X-Phone-Code`): its page is open -> `{ok, visit}`; the phone's visit starts (`visit` false where somebody else is signed in) |
| GET | `/api/guest/room` | the phone's visit: `{room}`, its newest room from a photo (the one it sent, once scanned; not a demo room) or null |
| POST | `/api/phone-upload/photo` | the phone (header `X-Phone-Code`): the photo as the request's body (JPEG, PNG or WebP, 25 MB at most); once per code |
| GET | `/api/scan-queue/{ticket}` | `{ahead}`: how many rooms are before the upload that carries this ticket (0: it is being scanned now; null: not in the line) |
| POST | `/api/workers/next` | a GPU worker asks for work (`Authorization: Bearer <MARBLE_WORKER_KEY>`, not a session; `lane` `scan` / `clicks`, `worker`, `version`, and for the log `run`, `card`; `hold=false`: answer at once) -> a zip with the job, or 204 after about 15 s without one |
| POST | `/api/workers/jobs/{job_id}/alive` | the worker is still at it -> `{wanted}` |
| POST | `/api/workers/jobs/{job_id}/done` | the job's answer, a zip -> `{wanted}` (false: another worker was first, or nobody waits any more) |
| POST | `/api/workers/bye` | the worker was stopped (`run`: the id of its run): its job goes to another one now |
| GET | `/api/presets` | the rooms the caller may start from: their own presets, then the demo rooms they have (`shared` true): [{`id`, `name`, `category`, `shared`, `image_url`, `width`, `height`}] |
| POST | `/api/presets/{id}/open` | start from a preset: a room of the caller's own, copied from it (no scan runs) -> the same answer as an upload |
| POST | `/api/rooms/{id}/preset` | `{name}` -> keep the caller's own room as a preset under that name (again: rename it) |
| DELETE | `/api/rooms/{id}/preset` | take the caller's own room off the presets (the room stays) |
| GET | `/api/rooms/{id}/scan` | `status` (`ok` / `unavailable`), `surfaces` [{`id` (`floor`, `wall-1`..., `counter-1`, `counter-1-edge`), `kind`, `label`, `quad`, `width_mm`, `height_mm`, `offset_mm`, `splits`, `parts`}] |
| POST | `/api/rooms/{id}/compose` | `{layers: [{surface_ids, marble_id, layout, grout_mm, grout_color, rotation_deg, finish?, thickness_mm?, overhang_mm?, edge_profile?}], skirting?}` (1-3 layers, each surface in one layer; a countertop brings its front edge; the optional edge fields are a room-preview override; `skirting`, true when left out, is read only with `MARBLE_SKIRTING` on) -> `{image_url, skirting}` (`skirting`: `on`, `off`, or `none` when the switch is off or the room has no walls in its frame); 409 without a scan, 400 if the product is not offered for a surface or the caller may not use it |
| GET | `/api/rooms/{id}/surface-map` | -> a grey PNG (at most 900 px on its long side): per pixel the surface seen there when every surface is laid, as the room view draws them (0 = none; else the surface's place in the scan's `surfaces` + 1, times 8). The browser lights up the surface under the mouse with it; 409 without a scan |
| POST | `/api/rooms/{id}/scan/surfaces` | `{kind, mask_id, quad, quad_width_mm, quad_height_mm?, replaces?, clad?, width_set?}`: add a hand-selected surface (from `/segment`) to the scan, or replace one of the same kind; cut against the scan's objects -> the new scan. `width_set: true`: the customer typed or measured `quad_width_mm`, and it sets the scale of the whole room (every surface is drawn with it; 400 when it is more than 5 times, or less than a fifth of, what the photo shows); without it the width is the editor's own estimate and the surface is saved at the room's measure. `clad: true` (walls only): the selection is an object (a box, a pillar) and is saved as one surface per face, each on its own plane from the depth points, grouped as one "Box N" (each surface's `group`); replacing any face replaces the whole object. The response adds `clad: {group, faces}`, or `{faces: 1, reason: "one_plane" \| "no_depth"}` when it was saved as one surface |
| POST | `/api/rooms/{id}/segment` | `{points, labels, surface}` -> mask id, overlay, quad, `quad_width_mm`, `quad_height_mm`, `geometry_source` (`points` / `vanishing` / `fallback` / `manual`), `focal_px` |
| POST | `/api/rooms/{id}/segment/loop` | `{polygon, mode: redraw/add/cut, base_mask_id?, surface, snap?}` (`snap: false` = apply the shape exactly): edit a selection with a rough loop (add / cut need `base_mask_id`) -> the same answer as `/segment`; the new mask records its parent, so the save knows what was added / cut |
| POST | `/api/rooms/{id}/segment/edge` | `{line: [x1, y1, x2, y2], base_mask_id, surface}`: the Edge tool - beside the drawn segment the selection's edge is made exactly straight (past the line trimmed up to 6 % of the photo's short side, gaps up to it filled up to 3 %, the side with more of the selection kept) -> the same answer as `/segment`; 400 for a line too short or far from the selection, 422 if nothing changed. What it fills is kept at save like an add |
| DELETE | `/api/rooms/{id}/scan/surfaces/{surface_id}` | take a surface out of the scan (one the scan should not have found, or two walls found as one: removed, then drawn again one by one). A clad object's faces go together, a countertop takes its front faces; a front face on its own is refused (400); an unknown surface is 404 -> the new scan |
| PUT | `/api/rooms/{id}/scan/surfaces/{surface_id}/splits` | `{lines: [[x1, y1, x2, y2]...] (<= 12), parts: {key: marble_id \| null}}`: split a surface with straight lines into parts (key: one `+`/`-` per line, the side of each line) and set each part's tile (null = none; unlisted = the layer's) -> the new scan |
| DELETE | `/api/admin/rooms/{id}` | admin only: remove a room and what was made from it (its photo, depth points, scan, the selections drawn on it, its fine-tuning log). The benchmark keeps its own copy; its renders and its copy in the bucket go too -> `{ok, in_benchmark}` |
| POST | `/api/rooms/{id}/scan/surfaces/{surface_id}/selection` | a scanned surface as an editable selection: its outline as a mask, its own quad and size (the start of "Fix a surface") |
| POST | `/api/render` | room, mask, marble, quad, `quad_width_mm` (+ optional `quad_height_mm`, `width_set`), layout, grout, rotation, `surface` -> result image URL; 400 for a crossed or degenerate quad, 404 for a product the caller may not use. A `surface` of `countertop` also draws the slab's face below the front edge (as the automatic scan does) |
| GET | `/api/health` | `{"ok": true}` - the server is up |
| GET | `/files/{kind}/{name}` | the file, to its owner and the admin only (404 otherwise): a product's photo (`marbles`) is its seller's; a room's photo, scan and renders (`rooms`, `scans/<room>/…`, `renders/<room>/…`) are whoever's uploaded the room. Everything else under the storage folder is the admin's alone |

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
- **A slab's photo can be too coarse to show its pattern.** The seller is told when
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
- A room's link (`#room=…`) opens the room for the seller who uploaded it and for the
  admin; for anybody else it is a room that is not there.
- Reflections only mirror what stands on the surface's far edge.
- **Licence:** the lighting model, Marigold, is Open RAIL++-M (commercial use under
  its use restrictions).
- The lighting model's shading is an estimate: it can brighten the floor near a
  window strongly and leave a faint trace of a large old pattern (seen on the
  synthetic checkerboard room in the comparison, `fall_image/`). Very bright window
  light is clipped at 1.6x.
- **A room's link only carries the tiles the person opening it may use.** A
  seller's product belongs to that seller, so a room link opened by another
  seller cannot re-compose with it: they see the message that the link needs a
  tile they cannot see.
- The sellers' photos and rooms are the sellers': only they and the admin may fetch
  them, and the API answers 404 (not 403) for an id that is not theirs, so an id
  cannot be probed.
- Uploaded rooms and renders are never cleaned up (the admin can delete a room,
  with its renders, from the admin page).
