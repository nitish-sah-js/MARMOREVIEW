# Things to know: how a tile gets onto a room photo

This page explains how Marble Visualizer puts a marble or tile design onto a customer's room photo:
what each model gives us, what our own code does with it, which function does what, and the
reasoning behind each step.

It has two parts that say the same thing at two depths:

- **Part 1** is for someone with little technical background. No code, plain words.
- **Part 2** is fully technical: modules, functions, data shapes, thresholds, the order things run in.

Everything here was read from the code as it stood on 2026-12-08. Where this page and the code
disagree, the code is right. For setup and the API see `README.md`; for the folder map see
`docs/PROJECT.md`; for every rule in detail see `CLAUDE.md`.

---

## The flow at a glance

There are two moments. The **upload** happens once per photo and does all the heavy thinking.
The **compose** happens every time the customer picks a tile, and only draws.

```
UPLOAD (once per photo, about 11 s on this machine)

  room photo
     |
     |-- depth model (MoGe-2) ----------> a 3D point for every pixel  (how far, in mm)
     |-- label model (OneFormer) -------> a name for every pixel      (floor / wall / object ...)
     |-- lighting model (Marigold) -----> a light map                 (where it is bright or in shade)
     |
     v
  our code: the room scan
     1. fit flat planes through the 3D points of each named area   (one floor, up to 4 walls ...)
     2. clean up what the label model got wrong                    (cabinets called wall, pillars ...)
     3. redraw the outlines of furniture precisely                 (outline model, SAM 2)
     4. decide, pixel by pixel, which surface owns it              (and how strongly: 0 to 1)
     5. give each surface a rectangle in real millimetres          (so tiles get the right size)
     |
     v
  saved: surfaces (floor, wall-1, wall-2, counter-1 ...) each with a soft mask and a plane


COMPOSE (every tile change, no model runs)

  chosen tile photo + its real size
     |
     v
  build one big repeating sheet of tiles at real scale   (with grout lines)
     |
     v
  for every pixel of the surface:
     - where on the real wall is this pixel, in mm?       (perspective)
     - which point of the tile sheet lies there?          (sample it, sharp near, soft far)
     - how bright was the old wall here?                  (keep the room's light and shadows)
     - how much of this pixel is surface?                 (soft edge, cut around furniture)
     |
     v
  finished picture
```

---

# Part 1. In plain words

## 1.1 The one-sentence version

We work out the shape of the room from one photo, find its flat surfaces, and then paint the
chosen tile onto each surface the way a camera would have seen it: smaller in the distance,
darker in the shade, and hidden behind the furniture.

## 1.2 Why a photo alone is not enough

A photo is flat. It does not say which part is the wall, how far away it is, or which way it
faces. To lay tiles that look real we need three things the photo does not give directly:

| We need to know | Why |
|---|---|
| **What** each part of the picture is | So tile goes on the wall and the floor, not on the sofa |
| **Where** it is in 3D | So a 60 cm tile is drawn 60 cm wide, and shrinks correctly with distance |
| **How it is lit** | So the new tile has the room's own shadows and does not look pasted on |

We get each of these from a trained AI model. Then our own code does the reasoning that turns
their raw answers into a clean result.

## 1.3 The four helpers (the AI models)

Think of four specialists who each look at the photo and answer one question.

**The depth helper (MoGe-2).**
It answers "how far away is every point?". For each pixel it gives a position in space, in
millimetres, measured from the camera. It also tells us how wide the camera's view was. This is
how we know the room's shape.

**The naming helper (OneFormer).**
It answers "what is this?". It knows 150 kinds of things (wall, floor, sofa, sink, shelf, door ...).
We only care about six groups, so we fold its answer into: *floor, wall, ceiling, countertop,
object, other*. "Object" means anything that must not be tiled.

**The outline helper (SAM 2).**
It answers "where exactly does this thing end?". The naming helper draws rough outlines. The
outline helper redraws the edge of furniture precisely, so the tile stops exactly at a chair leg.
The same helper powers the manual tools when a customer fixes a surface by hand.

**The lighting helper (Marigold).**
It answers "which part of the picture's brightness is light and shadow, and which part is the
surface's own colour?". We keep only the light and shadow. Later we put that light back onto the
new tile.

None of these helpers knows anything about tiles. They give opinions about the photo. Our code
decides what to do with them.

## 1.4 What our code does with their answers

**Step 1. Find the flat surfaces.**
A wall is flat. So we take all the 3D points the naming helper called "wall" and ask: which flat
sheet passes through most of them? Picture sliding a sheet of glass around until as many points
as possible touch it. That sheet is the wall. We repeat until every wall is found (at most four).
The floor, the ceiling and countertops are found the same way.

**Step 2. Fix the helpers' mistakes with common sense.**
The naming helper is often wrong in ways a person would not be. Our code has rules for the
common cases:

- A cupboard the helper called "wall" is not a wall: it stands in front of a real wall that
  rises higher behind it. It becomes an object.
- A flat pillar that is part of a wall is a wall, even if the helper called it a "column".
- A worktop the helper called a "shelf" is still a worktop if it is flat, level, big enough and
  at counter height.
- A sink is never a worktop.
- A wall stops where it stops. A flat sheet goes on forever, but a real wall does not, so a wall
  may not claim pixels far away just because its imaginary sheet happens to pass there.

**Step 3. Decide who owns each pixel.**
For every pixel we decide which surface it belongs to, and how much (a number from 0 to 1, so
edges are soft and not jagged). Where two surfaces meet, the meeting line is where their two
flat sheets cross. That line is perfectly straight even when the helpers' outlines are ragged.

Then we check each pixel against the depth: if the 3D point at that pixel is not actually on the
wall (it is a lamp standing 40 cm in front of it), the wall does not get that pixel.

**Step 4. Give every surface a real size.**
Each surface gets a rectangle measured in real millimetres. From then on we can say "this pixel
is 1,240 mm from the left corner and 600 mm above the floor". That is what lets tiles be drawn at
their true size.

All of this is saved. It is done once per photo.

## 1.5 How the tile is drawn

**First we make a sheet of tiles.**
The seller gave a photo of one tile and its real size, say 600 x 600 mm. We lay copies of it side
by side into one large sheet, with grout lines between them, each copy flipped or brightened very
slightly so the floor does not look like one stamp repeated. The sheet is built so that its right
edge continues into its left edge: it can repeat forever.

**Then, for every pixel of the wall, we ask four questions.**

1. *Where on the real wall is this pixel?* We know the wall's position in 3D, so we can convert
   the pixel to "so many mm across, so many mm up".
2. *What does the tile sheet show at that spot?* We read that colour. Far-away tiles cover few
   pixels, so we read a smoothed version there, otherwise the picture would shimmer.
3. *How bright was the old wall here?* We multiply the tile's colour by the room's light at that
   pixel. A shadow that fell on the old wall now falls on the new tile.
4. *How much of this pixel is wall?* At the edges and around furniture the answer is partial, and
   we mix tile and original photo in that proportion.

For a polished tile we also add a faint mirror image of what stands at the far end of the floor.

**The order matters.** We draw the floor first, then the walls, then boxes and pillars the
customer chose to clad, then countertops. Later things are drawn over earlier ones.

## 1.6 The rules of thumb behind the reasoning

These are the principles the code follows everywhere. They explain most of its behaviour.

| Rule | What it means in practice |
|---|---|
| **When unsure, it is the object's** | A thin untiled strip beside a chair is fine. Tile painted on a chair is not. |
| **A missing surface beats a guessed one** | If we cannot find a wall reliably, we offer none and the customer adds it by hand. |
| **The helpers suggest, geometry decides** | Names say roughly where a wall is. The straight edges come from the 3D planes. |
| **A room has one scale** | If the customer measures one wall, every surface is resized, not just that wall. |
| **All walls share one frame** | Tile joints run at the same height on every wall and meet at the corners. |
| **The slab belongs to the product** | A countertop's thickness and edge shape come from the chosen product, not the photo. |
| **The scan is done once, drawing is cheap** | Switching tiles never re-runs a model, so it is fast. |

## 1.7 Why it sometimes goes wrong

Almost every bad render traces back to one of these causes.

| What you see | Usual cause |
|---|---|
| Tile on furniture | The naming helper called part of the furniture "wall" and the depth was not clear enough to catch it |
| A bare patch on a wall | Something was judged to be an object (a shadow, a pipe, a stain), or the wall's foot was taken for furniture |
| Tiles too big or too small | The depth helper's idea of the room's size is off. Measuring one width in *Fix a surface* corrects the whole room |
| A strip with a different tile pattern down a wall | One wall claimed pixels that belong to another. This was the "wall crossing" bug fixed on 2026-12-08 |
| A pillar left in plaster | The pillar stands off the wall's plane, so no wall claimed it. Fixed on 2026-12-08 for flat pillars at least 1 m tall |
| Wobbly edge | The outline followed a ragged label and no straight photo line was found to snap to |
| Flat, pasted-on look | The lighting helper was off or failed, so the fallback (a blurred copy of the photo's brightness) was used |

A room that was uploaded before a fix keeps its old scan. The fix shows only on a fresh upload.

## 1.8 Small glossary

| Word | Meaning |
|---|---|
| **Plane** | A perfectly flat, endless sheet in 3D. A wall or floor is a piece of one. |
| **Mask / alpha** | A picture the size of the photo that says, per pixel, how much it belongs to a surface (0 = not at all, 1 = fully). |
| **Quad** | Four corner points in the photo that mark a real rectangle on a surface. |
| **Perspective** | The way a rectangle looks like a slanted four-sided shape in a photo. |
| **Scan** | Everything we worked out about one photo: its surfaces, masks and planes. |
| **Compose** | Drawing the chosen tiles onto the scanned surfaces. |
| **Grout** | The thin line between two tiles. |
| **Label** | The name the naming helper gave a pixel. |
| **Depth gate** | The check that a pixel's 3D point really lies on the surface before it gets tile. |

---

# Part 2. Technical

## 2.1 Layout and request flow

Backend is FastAPI in three layers, each importing only the ones below it:

| Layer | Folder | Role |
|---|---|---|
| Endpoints | `backend/app/api/` | Read the request, check the owner, call a service |
| Services | `backend/app/services/` | Room logic shared by endpoints |
| Pipeline | `backend/app/pipeline/` | Vision and rendering: arrays in, arrays out, no request |

The two calls that matter for tiling:

| Call | Endpoint function | What it does |
|---|---|---|
| `POST /api/rooms` | `api/rooms.py: create_room` | Stores the photo, runs depth, scan and lighting, returns the scan |
| `POST /api/rooms/{id}/compose` | `api/compose.py: compose` | Draws up to three layers (product + look + surface ids) into one JPEG |

The browser side: `frontend/src/lib/roomUpload.ts: prepareRoomUpload` shrinks the photo to the
server's 1600 px cap and sends the first 64 KB of the original as `exif_head` (the shrink drops
the EXIF block, and the focal length lives there). `frontend/src/api/rooms.ts` holds `createRoom`
and `compose`. `hooks/useRoomView.ts` is the room page's logic.

## 2.2 What each model gives and how the code uses it

| Model | Wrapper | Raw output | What we keep | Used by |
|---|---|---|---|---|
| **MoGe-2** (`Ruicheng/moge-2-vitl-normal`) | `depth.py: MogeEstimator.estimate` | `points` (h, w, 3) in metres, `mask`, normalised `intrinsics` | `RoomGeometry(points mm, valid, stride, focal_px)` on a grid of at most 400 samples per side, saved as `storage/geometry/{room}.npz` | Plane fitting, depth gate, wall frames, room scale, slab faces, cladding |
| **OneFormer Swin-L, ADE20K** (`shi-labs/oneformer_ade20k_swin_large`) | `labels.py: OneFormerLabeler.label_full` | Class probabilities for 150 classes at 1/4 of the input resolution | `labels` uint8 map of six codes at full size, plus `ClassHints` (class id per pixel, worktop-like mask, fixture mask, column mask) | Which points to fit each plane to, where objects are, worktop and pilaster rules |
| **SAM 2.1 small** (`facebook/sam2.1-hiera-small`) | `segment.py: SamSegmenter` | Masks for box or point prompts | Refined object outlines; editor selections; the tile-photo scan | `objects.refine_objects`, `lasso.apply_loop`, `tilequad.find_tile` |
| **Marigold IID Lighting v1.1** | `intrinsic.py: MarigoldDecomposer.shading` | Diffuse shading image | Luminance of the shading, divided by its median: linear, about 1 on a typically lit surface, saved as `storage/scans/{room}/shading.npy` with `shading.json` naming the model | `render.decomposed_shading_map` at compose time |

The six label codes (`labels.py`): `OTHER 0, FLOOR 1, WALL 2, CEILING 3, COUNTERTOP 4, OBJECT 5`.

All four models are optional and loaded lazily (`get_estimator`, `get_labeler`, `get_segmenter`,
`get_decomposer`). No labeller or no MoGe gives a scan with `status: "unavailable"` and only the
manual tools. No Marigold gives the blurred-photo lighting fallback. The GPU is 6 GB and shared,
so MoGe is parked on the CPU between photos and Marigold's text encoder leaves the GPU.

**Camera model.** Frame is x right, y down, z forward, millimetres. `Room.focal_source` is
`exif | moge | vanishing | default`. MoGe's points are only consistent with MoGe's own focal, so
every fit on the points uses `geo.focal_px`, never the room's EXIF focal.

## 2.3 Upload: `create_room`

In order (`api/rooms.py`, helpers in `services/scanning.py`):

1. `storage.decode_image(data, MAX_ROOM_SIDE)` then `storage.save_image("rooms", ...)`.
2. `scanning.exif_focal` reads `FocalLengthIn35mmFilm` from the upload, else from `exif_head`.
3. `scanning.estimate_geometry` runs MoGe (with the EXIF focal pinned when there is one) and saves the points.
4. `scanning.scan_room` runs the labeller (`label_full`), then `pipeline/scan.py: scan_room`, then `scan.save_scan` and `training.save_auto` (a copy of the models' untouched output, for fine-tuning).
5. `scanning.decompose_room` runs Marigold and `intrinsic.save_shading`.
6. A `Room` row is written and `scan.scan_block(room_scan)` is returned to the browser.

Any exception in step 4 gives `RoomScan("unavailable")`; the request still succeeds.

## 2.4 Labels: from 150 classes to six codes

`labels._Labeler` resizes the photo (short side 640), gets class scores at 1/4 resolution, folds
them into six code scores and upsamples those in row bands (`upsampled_argmax`).

How classes fold is `labels.folding_rule()` (`MARBLE_LABEL_FOLDING`):

- `top1` (default): every mask query votes for the code of its single best class.
- `sum`: every class votes. With this the object bucket (about a hundred classes) nearly always wins and a kitchen counter is never recognised.

`labels.class_hints` keeps what the six codes lose: the class id per pixel and three masks from
name lists, `WORKTOP_LIKE_NAMES` (shelf, cabinet, ...), `FIXTURE_NAMES` (sink, toilet, stove, ...),
`COLUMN_NAMES` (column, pillar).

## 2.5 The room scan: `pipeline/scan.py: scan_room`

This is the core reasoning. The order is fixed:

```
fit_room_planes        planes of floor, ceiling, walls, countertops
absorb_floor_specks    floor-like object specks on the floor plane go back to the floor
reclaim_floor_walls    (MARBLE_FLOOR_RECLAIM, off by default)
drop_furniture_walls   cabinets labelled wall become objects; walls capped at 4
join_pilasters         a flat pillar on a wall joins that wall
refine_objects         object outlines redrawn at full resolution
surface_alphas         a float alpha per plane
_surfaces              a quad in mm and a tile-grid origin per surface
```

### 2.5.1 Planes: `layout.py: fit_room_planes`

A plane is `{X : normal @ X == distance}` with `distance > 0`, in the camera frame.

All tolerances are **relative to the plane's distance**, because a monocular depth error of e %
moves a point off its plane by e % of that distance whatever the viewing angle:
`TOL_FRAC = 0.015` (RANSAC scoring), `SUPPORT_TOL_FRAC = 0.03` (pixel support), `MAX_BAND = 0.10`.

| Surface | Function | Method |
|---|---|---|
| Floor | `_fit_floor` | RANSAC on FLOOR points, then `_refine` with an adaptive band (3 sigma of the residuals). Its band is the depth-noise estimate the other planes reuse |
| Ceiling | `_fit_ceiling` | Level plane (within `LEVEL_DEG` 10 of the floor normal) |
| Walls | `_fit_walls` | Sequential RANSAC on WALL points, normals within `WALL_TO_FLOOR_DEG` 10 of perpendicular to the floor. Near-parallel planes merge (`_same_plane`: 8 degrees and max(150 mm, 4 %)), with two optional guards (`MARBLE_WALL_MERGE_GUARD`, `MARBLE_BENT_WALL_MERGE`) |
| Wall pixels | `_PixelPoints.assign` | Each WALL pixel goes to the plane with the smallest relative residual, if within max(3 %, band) |
| Wall extent | `_whole_walls` | A plane is infinite, a wall is not. A piece of wall A's support apart from its largest piece, surrounded by wall B's support (`CROSSING_INSIDE` 0.5 of the wall-labelled pixels within `CROSSING_RING_PX` 5) and lying in B's band (`CROSSING_ON_PLANE` 0.7), is given to B. `MARBLE_WALL_CROSSINGS`, on by default |
| Countertops | `_fit_counters` | Horizontal top per COUNTERTOP region, plus one vertical front face per straight run of its front boundary (`_edge_planes`): an L-shaped worktop has two |
| Unnamed worktops | `_worktop_planes` | Heights of worktop-like OBJECT pixels above the floor are histogrammed, a level plane fitted per peak; must be flat, big (600 x 250 mm), band-shaped; never a fixture |

Walls are numbered left to right by the mean column of their support. Every plane is a
`ScanPlane(id, kind, normal, distance, support, band, own, columns, proud)`.

### 2.5.2 Label clean-up rules

| Function | Rule | Why |
|---|---|---|
| `absorb_floor_specks` | Floor-like OBJECT specks on the floor's plane become floor | Stains and reflections on the floor |
| `drop_furniture_walls` | A "wall" in front of another wall that rises more than 300 mm higher is furniture; wall pieces below counter height (else 900 mm) apart from the wall's largest piece become OBJECT. Walls are counted here (`MAX_WALLS` 4, the largest of those left) | Cabinets and open shelves labelled wall |
| `join_pilasters` | An OBJECT piece the model calls column, flat, parallel to a kept wall, within `PILASTER_REACH_MM` 300 of its plane and behind no other wall, becomes that wall and is recorded in `ScanPlane.proud` | A pilaster is part of its wall |
| `_proud_wall_pieces` | The same for WALL-labelled pixels no wall supports that stand in front of the nearest wall's plane and reach `PILASTER_MIN_HEIGHT_MM` 1000 (stacked pieces add up) | A pillar between two walls was left in plaster |

### 2.5.3 Object outlines: `objects.py: refine_objects`

The label map's OBJECT outlines are at 1/4 resolution. Next to surfaces they are redrawn at full
size: SAM 2 box prompts, then a GrabCut snap to the photo (`SamRefiner`), or GrabCut alone
(`ClassicRefiner`). Removal is conservative: only an edge ring or pixels the depth proves are on a
plane may leave an object.

### 2.5.4 Coverage: `coverage.py: surface_alphas`

Output: one float32 alpha (0 to 1, photo size) per plane.

For the shell (floor, walls, ceiling):

1. **Eligibility.** A plane may own a pixel near its own kind's label *and* within `SEAM_BAND_PX` 24 of its own support (`_near`). So a labelled area with no fitted plane is left alone instead of being claimed by a neighbour.
2. **Depth pre-check.** A pixel whose point passes another eligible plane's gate and not this one's is taken out of this plane's eligibility, so a plane in front does not grab a pixel and then lose it to its own gate.
3. **Ownership.** `_ownership`: among eligible planes, the one the pixel's ray hits first wins. Seams are therefore the straight line where two planes intersect. 4 x 4 supersampling anti-aliases them.
4. **Object cut.** `refined_object_alpha` (photo-guided, never more than the `SAFETY_PX` 1 cut) and a `COARSE_SAFETY_PX` 2 margin around countertops. `remove_slivers` drops thin tile islands beside objects.
5. **Depth gate.** `depth_gate`: full alpha where the point is within max(3 %, plane band) of the plane, falling to 0 over a further third (4 %). The ceiling is never gated. `proud` pixels are exempt.
6. **Pilaster close.** A wall with `proud` takes leftover wall-labelled pixels within `PROUD_CLOSE_PX` 6 of it.

Countertops split their own labelled region between the top and its front faces
(`_ownership(..., farthest=True)`), each face only along its own arm's columns (`_face_columns`).
The front face's alpha is the slab band (`ScanPlane.own`), where depth is no evidence because the
face is seen edge-on.

### 2.5.5 Surfaces: `scan.py: _surfaces`

Each plane with at least `MIN_SURFACE_PX` 100 pixels at alpha 0.5 becomes a
`ScanSurface(id, kind, label, plane, offset_mm, alpha, splits, parts, edge, source, group)`.

- `geometry.plane_from_fit` builds the `Plane(quad, width_mm, height_mm, source, focal_px)`: a quad `tl, tr, br, bl` in image pixels covering the mask, and its size in mm. `u` runs right, `v` runs down the quad. A quad that is off screen or fails `quad_is_valid` drops the surface.
- `offset_mm` is the tile grid's origin in plane coordinates. For a wall: on its floor line and its corner with the neighbouring wall (`_wall_offset`). For the floor: the largest wall's origin carried over (`_transfer`). For a countertop: on the seam with its front face.
- A front face keeps the geometry of its band in `edge` (both planes, gravity, the arm's columns, the model's focal), so the slab can be rebuilt for any product thickness later.

**The contract between estimation and rendering is only the quad and its mm size.** The renderer
never sees the camera model.

Saved atomically by `scan.save_scan` under `storage/scans/{room}/`: `scan.json` (written last),
`labels.png`, `classes.png`, one alpha PNG per surface.

## 2.6 Compose: `api/compose.py: compose`

No model runs here.

1. **Scale.** `scaling.room_scale(room)` gives `k` (real mm per model mm, 1 until the customer measures). `roomscale.scaled_scan`, `scaled_frames`, `scaled_geometry` apply it. This is the one place the scale enters the room view.
2. **Jobs.** Each layer names a product and surface ids; `auth.owned_marble` checks the caller may use it and that the product is offered for that surface kind. A countertop pulls in its `-edge` faces. Jobs sort by `drawing.render_key`: floor, walls, clad objects, countertops.
3. **Shared inputs.** The photo, its LSD lines (`drawing.photo_lines`), the cached shading (`intrinsic.load_shading`), the OBJECT mask (`drawing.covered`), the points.
4. **Wall frames.** `geometry_cache.wall_frames` then `level.wall_frames`: every plain wall's plane is refitted to the points under it and held upright by gravity (`level._upright`), its quad rebuilt from that plane, its grid put on the one floor line and its corner. Nothing is stored, so nothing goes stale.
5. **Outlines.** `drawing.drawn_room` then `_outlines_as_before` (or `_outlines_with_skirting`): each plain surface's alpha goes through `straighten.straighten_alpha`; `level.join_walls` closes the crack between a hand-made wall and its neighbour; `level.corner_seams` puts the seam of two walls on the line where their planes meet.
6. **Draw.** Per job, `drawing.parts` splits a surface along its split lines (each part its own tile, or none), and `render.render_surface` draws each part. Countertops go through `countertop.render_worktop`. Clad faces are drawn with `covered=None` and one shared light reference (`cladding.group_light`).
7. **Optional last steps.** Skirting bands (`MARBLE_SKIRTING`, off by default) and `band.retone` (`MARBLE_BAND`, off by default).
8. The JPEG is saved under `storage/renders/` and its URL returned.

## 2.7 The renderer: `render.py: render_surface`

Signature in short: `render_surface(room_bgr, mask, plane, texture, finish, rotation_deg, offset_mm,
shading, grout_mm, shading_key, covered, shading_gain, object_is_surface, light_ref, reflect)`.

**1. Region.** The bounding box of the alpha, padded 3 px.

**2. Inverse mapping: `plane_coords`.**
`Plane.homography()` is `quad_homography(quad, width_mm, height_mm)`: the 3 x 3 matrix `H` that
maps plane millimetres `(u, v, 1)` to image pixels. For every pixel of the box:

```
(u, v, w) = H^-1 . (x, y, 1)      u, v = u / w, v / w        # mm on the surface
u, v      = u - offset_u, v - offset_v                       # move the grid's origin
u, v      = rotate(u, v, rotation_deg)                       # turn the grid
```

Pixels beyond the plane's horizon (wrong sign of `w`) are invalid. Inverse mapping means every
output pixel is computed exactly once, with no holes.

**3. Sampling: `sample_plane`.**
Texture coordinates are `tx = u * px_per_mm`, `ty = v * px_per_mm`, wrapped modulo the texture
size, so the tiled plane is infinite. The footprint of one image pixel on the texture comes from
the gradients of `tx, ty` (the Jacobian). A mip pyramid (`_mip_pyramid`, up to 7 levels) prevents
shimmer on distant tiles.

- `MARBLE_MIP=aniso` (default), `_sample_aniso`: the blur level comes from the footprint's **minor** axis and up to 4 taps are taken along the major one. A floor seen at a grazing angle stays sharp across the view direction.
- Otherwise `_sample_trilinear`: one tap, level from the longer axis.

It also returns `mm_per_px`, how many millimetres one pixel covers, which the lighting uses.

**4. Lighting.** The tile's colour is multiplied by a factor around 1.

- With Marigold shading: `_cached_shading_map` then `decomposed_shading_map`. Take the log of the shading; fill pixels under covered objects from the surface around (`_fill_covered`); remove lines thinner than `SHADING_LINE_MM` 30 on the plane (old grout and seams, by grey closing then opening, `_remove_lines`); a mild low-pass of about two grout widths on the plane (`_plane_blur`); then `factor = exp((L - median) / 2.2)`, clipped to 0.3 to 1.6. The division by 2.2 turns a linear light ratio into an sRGB factor. Cached per surface, so a tile switch skips it.
- Without it: `shading_map`. The photo's LAB lightness, log, blurred about 900 mm on the plane so the old pattern does not leak through, normalised to the surface's median, strength 0.8, same clip.
- `MARBLE_SHADING_MODE=flat` skips lighting (a diagnostic).

Normalising to the surface's own median is why the old surface's colour does not matter: only its
light variation carries over. `light_ref` replaces that reference for the faces of one clad object.

**5. Covered objects.** `covered` marks OBJECT pixels inside the surface (the customer laid tile
over them). Their light is filled from around, unless they are at least `COVER_SELF_FRAC` 0.5 of
the surface: then the object itself is being clad and keeps its own light.

**6. Reflection.** `reflection_layer` mirrors the photo about the surface's far edge, blurred,
fading with distance. Strength by finish: polished 0.16, honed 0.05, matte 0. It only brightens
(`max(reflection, tile)`), so veins are never painted over.

**7. Blend.** `out = photo * (1 - alpha) + tile * alpha`. A float alpha is used as is; a bool mask
gets a 0.8 px Gaussian edge.

## 2.8 The texture: `texture.py: build_texture`

Reached through `products.product_texture(marble_id, layout, grout_mm, grout_color)`, an
`lru_cache` of 16 (product changes must call `products.clear_textures`).

1. `crop_to_aspect` centre-crops the seller's photo to the slab's real aspect.
2. Resolution is `px_per_mm = min(photo px / slab mm, 1024 / longest side mm)`.
3. Layouts (`LAYOUTS`):
   - `straight`: 4 x 4 slabs form one period.
   - `staggered`: every second row is rolled by half a slab.
   - `continuous`: one slab cross-faded at its edges (`make_seamless`), no joints.
4. `_slab_variant` flips each slab at random and shifts its brightness by up to 3 %, with a fixed seed, so the result is the same every time.
5. `_draw_grout` paints joints with sub-pixel width by alpha coverage.

The result is `TiledTexture(image, px_per_mm)`, periodic in both directions.

## 2.9 Straight edges: `straighten.py: straighten_alpha`

Run at draw time, not at scan time (`MARBLE_STRAIGHTEN=off` disables it). Long near-straight
stretches of an outline (Douglas-Peucker edges merged while they fit one line) are redrawn as one
straight edge. The edge snaps to an LSD line of the photo when one runs along the whole stretch,
else to a robust fit. It may never move onto what `drawing.not_this_surface` forbids (objects and
other surfaces).

## 2.10 Countertops and the slab

`countertop.render_worktop` is the one place a worktop is drawn: its top and all its front faces
as one slab, described by `SlabSpec(thickness_mm, overhang_mm, profile)`.

- The slab is built **at compose time** by `countertop.build_slab` from the seam geometry the scan kept, so one room can be shown with a 20 mm and a 40 mm slab.
- `slab_edge.slab_face` gives the band at the product's thickness below a front moved out by the overhang, and the profile's light (`PROFILES`: square, eased, bevel, half_bullnose, full_bullnose).
- `slab_edge.band_alpha` measures the band from the seam *line* per pixel (the seam slopes in 3D), giving a one-pixel anti-aliased edge.
- `countertop.occlusion` cuts the face by depth: only what stands clearly in front of the face's plane hides it.
- `render.edge_lighting` adds the edge's tone, the corner crease, the hairline under it and the cast shadow.

## 2.11 The manual path: "Fix a surface"

When the scan is wrong the customer edits a selection in `Visualize`:

| Tool | Endpoint | Pipeline function |
|---|---|---|
| Click | `POST .../segment` | `segment.SamSegmenter.segment`, else flood-fill plus GrabCut |
| Circle / Points loop (redraw, add, cut) | `POST .../segment/loop` | `lasso.apply_loop`: GrabCut inside the loop with SAM 2 as the prior; a redraw is depth-gated (`gate_by_depth`), an add never is |
| Edge | `POST .../segment/edge` | `lasso.apply_edge`: a straight line, no model |
| Start from a scanned surface | `POST .../scan/surfaces/{sid}/selection` | The surface's alpha as the selection |
| Preview | `POST /api/render` | `api/editor.py: render`, the same `render_surface` |
| Save | `POST .../scan/surfaces` | `api/rooms.py: add_scan_surface` |

At save, `selections.edits` walks the chain of mask records so that what the customer explicitly
added skips the object cut. `training.log_fix` records the fix for fine-tuning.

"This is a box or pillar: tile every side" sends `clad: true`. `faces.split_faces` finds the
object's planar faces by sequential RANSAC with an absolute mm band; `cladding.clad_faces` and
`cladding.save_clad` store them as `wall-N` surfaces sharing one `group`.

Split lines (`partition.py: part_alphas`, keys from `key_at`) cut a surface into parts with their
own tiles. `frontend/src/lib/partition.ts` mirrors the key logic.

## 2.12 Scale: two kinds of millimetres

- Everything fitted from or stored with the depth model is in the **model's** mm: the points, `scan.json`, `ScanSurface.edge`.
- Products and what the customer types are **real** mm.
- `Room.scale` converts, and only in `api.compose.compose`, `/api/render` and `selections.selection_block`.

"Width of yellow area" typed or measured in the editor (`width_set: true`) is a statement about
the whole room: `scaling.in_room_scale` asks what the model takes that quad's width for
(`roomscale.measure`) and sets `scale = typed / measured`. Values outside 0.2 to 5 are refused.
Fits are always made on unscaled points, because their thresholds were tuned on the model's output.

## 2.13 Conventions that must hold

- Quads are `tl, tr, br, bl`, clockwise on screen.
- `frontend/src/lib/homography.ts` mirrors `geometry.py` and the renderer's rotation and offset, so the grid preview matches the render. A parity fixture (`scripts/make_parity.py`) holds them together.
- An id is never an authorisation: every lookup re-checks the owner and answers 404 for someone else's row.
- Scan files are written atomically; hold `scan.room_lock(room_id)` around any load-modify-save.
- The scan errs towards objects.

## 2.14 The switches that change the result

All are `MARBLE_*` environment variables; the README lists every one.

| Switch | Default | Effect |
|---|---|---|
| `LABEL_MODEL` | OneFormer Swin-L | Which label model |
| `LABEL_FOLDING` | `top1` | How 150 classes fold into six codes |
| `GEOMETRY` | auto | `classic` turns MoGe off (vanishing-point geometry, no scan) |
| `INTRINSIC` | on | Marigold lighting; off gives the blurred-photo fallback |
| `MIP` | `aniso` | Texture sampler |
| `STRAIGHTEN` | on | Straight outline edges at draw time |
| `EDGE_REFINE` | on | Photo-guided object edge and sliver removal |
| `WORKTOPS` | on | Find worktops the labeller did not name |
| `LATE_WALL_CAP` | on | Count the four walls after the furniture rule |
| `PILASTERS` | on | Join flat pillars to their wall |
| `WALL_CROSSINGS` | on | A wall ends where it ends |
| `FLOOR_RECLAIM`, `WALL_MERGE_GUARD`, `BENT_WALL_MERGE`, `WALL_TOPS`, `SEAM_ENDS` | off in code | Wall and floor refinements; this machine's `.env.local` turns them on |
| `BAND`, `SKIRTING` | off | Rim re-toning; skirting strip |

## 2.15 What is stored per room

| Path under `backend/storage/` | Content | Written by |
|---|---|---|
| `rooms/{id}.jpg` | The photo, at most 1600 px | `create_room` |
| `geometry/{id}.npz` | MoGe points, valid mask, stride, focal | `scanning.estimate_geometry` |
| `scans/{id}/scan.json`, `labels.png`, `classes.png`, `<surface>.png` | The scan | `scan.save_scan` |
| `scans/{id}/shading.npy`, `shading.json` | Marigold light map and its model name | `intrinsic.save_shading` |
| `masks/{mask}.png`, `.json` | Editor selections and their edit chain | `selections.save_mask` |
| `training/{id}/auto/`, `fixes/` | The models' original output and each manual fix | `training.save_auto`, `log_fix` |
| `renders/{id}.jpg` | Every composed picture | `compose`, `/api/render` |

## 2.16 How we know it works

- **Unit tests** (`backend/tests/`, 854 passing on 2026-12-08): ray-cast synthetic rooms with true labels and true 3D points (`tests/synthetic.py: Scene`), so geometry is checked against ground truth.
- **Reference images**: `tests/test_reference.py` and `test_compose_reference.py` compare renders pixel by pixel. Any change that moves a pixel fails until re-frozen on purpose.
- **Real-room benchmark** (`scripts/benchmark.py`): 36 rooms a person corrected, 12 of them a holdout that is never tuned on. It scores wall, floor and countertop overlap (IoU) and tile-on-object. On 2026-12-08: mean wall IoU 0.8364, floor 0.9256, countertop 0.5912, tile-on-object 15.08 %.

## 2.17 Function index

| Stage | File | Function | Job |
|---|---|---|---|
| Upload | `api/rooms.py` | `create_room` | Orchestrates the whole upload |
| Upload | `services/scanning.py` | `estimate_geometry`, `scan_room`, `decompose_room` | Run MoGe, the scan, Marigold |
| Depth | `pipeline/depth.py` | `MogeEstimator.estimate` | 3D points and focal |
| Labels | `pipeline/labels.py` | `label_full`, `class_hints`, `folding_rule` | Six-code label map and class hints |
| Scan | `pipeline/scan.py` | `scan_room`, `_surfaces`, `save_scan` | The scan's order; quads and grid origins; storage |
| Planes | `pipeline/layout.py` | `fit_room_planes`, `_fit_walls`, `_whole_walls`, `_fit_counters`, `_worktop_planes` | Planes of every surface |
| Rules | `pipeline/layout.py` | `absorb_floor_specks`, `drop_furniture_walls`, `join_pilasters` | Correct the labels with geometry |
| Objects | `pipeline/objects.py` | `refine_objects` | Precise object outlines |
| Coverage | `pipeline/coverage.py` | `surface_alphas`, `depth_gate`, `_ownership` | Which pixel belongs to which surface |
| Quads | `pipeline/geometry.py` | `plane_from_fit`, `quad_homography`, `quad_is_valid` | Plane to editable quad in mm |
| Lighting | `pipeline/intrinsic.py` | `MarigoldDecomposer.shading`, `load_shading` | The room's light map |
| Compose | `api/compose.py` | `compose` | Draws the layers |
| Order | `services/drawing.py` | `drawn_room`, `parts`, `render_key`, `covered` | Outlines, split parts, draw order |
| Frames | `pipeline/level.py` | `wall_frames`, `join_walls`, `corner_seams` | One frame for all walls |
| Scale | `pipeline/roomscale.py` | `scaled_scan`, `measure` | The room's one scale |
| Edges | `pipeline/straighten.py` | `straighten_alpha` | Straight outline edges |
| Texture | `pipeline/texture.py` | `build_texture` | The repeating tile sheet |
| Render | `pipeline/render.py` | `render_surface`, `plane_coords`, `sample_plane`, `decomposed_shading_map`, `shading_map`, `reflection_layer` | Perspective, sampling, light, blend |
| Worktop | `pipeline/countertop.py` | `render_worktop`, `build_slab` | The slab as one piece |
| Slab | `pipeline/slab_edge.py` | `slab_face`, `band_alpha` | The slab's front band and profile |
| Editor | `pipeline/lasso.py` | `apply_loop`, `apply_edge` | Manual selection edits |
| Cladding | `pipeline/faces.py`, `services/cladding.py` | `split_faces`, `clad_faces`, `save_clad` | Tile every side of a box |
| Splits | `pipeline/partition.py` | `part_alphas`, `key_at` | Parts of a surface with their own tile |
