# Marble Visualizer – Product Overview

A plain-language and technical tour of what the product is, which AI models it uses and
why, how they work together, and how we plan to keep improving them.

---

## 1. What it is

**Marble Visualizer** lets a customer see a tile, marble slab or countertop *in their own
room* before buying it.

- **The shop** uploads a photo of each slab or tile together with its **real size in mm**,
  its finish (polished / honed / matte) and the **sections it is sold for** - floor,
  wall and/or countertop. One tile can be sold for more than one.
- **The customer** opens the catalogue, picks a product, and takes or uploads **one photo
  of their room**. Within a few seconds they see the product laid on the right surfaces:
  - in **correct perspective** (the tile lines converge like the real room's lines),
  - at **real-world scale** (a 600 × 600 mm tile looks 600 × 600 mm),
  - with **furniture, rugs, doors and windows left in front** of the new surface,
  - keeping the room's **original lighting** (shadows, darker corners, window light).
- The customer can switch tile or category without uploading again, change pattern,
  direction and joint (grout) width, compare before/after with a slider and download the
  result.
- The **tile size** is an estimate (a photo's depth is not exact); the editor says so
  and offers a one-measurement correction, which is what makes the result exact.
- If the automatic scan gets a surface wrong, a **manual editor** ("Fix a surface") lets
  the customer click the surface and drag a quad. This is also the fallback when the AI
  models are unavailable.

Customers can also try **their own tile** (photo + size). It is visible only to that
customer and the shop, never to other customers.

The shop keeps its own **tile library**: a slab is added once and stays there, out of
the customers' catalogue, until the shop publishes it - with another size or finish if
it wants to offer it that way. The library and the catalogue keep their own copy of
each photo, so forgetting a tile never takes the published one with it. The shop can
change a published product (its size, its sections, its photo), look at what it
changed and when, and put any tile straight into a room photo to show a customer.

## 2. Why this is hard (design goals)

| Challenge | What the product has to do |
|---|---|
| One ordinary photo, no camera data | Recover 3D layout and focal length from the image alone |
| Tiles must look the right size | Recover **metric** scale (mm) from a single photo |
| Real rooms are cluttered | Never tile over furniture, rugs, counter items; thin legs and edges must be respected |
| Surfaces meet at straight lines | Wall/floor, wall/ceiling and wall/wall seams must be straight, not jagged mask edges |
| It must still look like *their* room | Keep shadows and light, but remove the old tile/paint pattern |
| It must be fast | First result in **< 10 s** after upload, tile switch in **< 3 s** |

A guiding rule: **when the system is unsure whether a pixel belongs to the surface, it
leaves it out.** A small untiled strip is acceptable; tile on a sofa is not.

## 3. System architecture

```
 Browser (React + Vite + TypeScript)
   Catalogue -> RoomView (before/after, chips, adjust) -> Visualize (manual editor)
   homography.ts  = browser twin of geometry.py (live grid preview)
          |  HTTP/JSON  (/api, /files)
          v
 FastAPI backend  (main.py)  + SQLModel/SQLite (products, rooms)
          |
          v
 pipeline/
   depth.py      MoGe-2         -> metric 3D point per pixel + focal length
   labels.py     OneFormer      -> floor / wall / ceiling / countertop / object
   layout.py     RANSAC planes  -> floor, ceiling, walls, countertops
   objects.py    SAM 2 + GrabCut-> crisp object outlines
   coverage.py                  -> per-surface alpha (straight seams, objects cut out)
   scan.py                      -> surfaces as quads + tile-grid origin, cached
   intrinsic.py  Intrinsic decomp-> room lighting ("shading"), cached
   texture.py                   -> slab photo -> tiled texture at real size
   render.py                    -> texture warped onto each surface + lighting
   geometry.py, segment.py      -> manual-editor path (click -> mask -> plane)
          |
          v
 Local storage: uploads, renders, geometry/*.npz, scans/{room}/ (scan.json, alphas,
 labels.png, shading.npy), training/ (fine-tuning log)
```

**Key design rule:** estimation and rendering only meet at one small contract: a surface
is a **quad (4 image points) + its real size in mm**. The renderer never sees the camera
model, so geometry can be improved without touching rendering, and vice versa.

**Heavy work happens once.** The room scan runs at upload and is cached. After that, a
tile switch only re-renders ("compose"), which is why it takes about a second.

## 4. The models we use, and why

| Job | Model | Why this one | Fallback when missing |
|---|---|---|---|
| Metric depth + focal length | **MoGe-2** (ViT-L) | Gives a *metric* 3D point for every pixel plus the camera focal length from one photo – needed for real-world tile size and for plane fitting. MIT licence. | The photo's own focal length (its EXIF block), else vanishing-point geometry (LSD lines), else a level-camera assumption |
| What is each pixel? | **OneFormer Swin-L** (ADE20K, 150 classes) | Best accuracy on our test rooms (vs. Mask2Former, SegFormer-B5), ~0.22 s per photo. MIT licence. | SegFormer-B5 (non-commercial licence), or manual editor |
| Crisp object edges, click selection | **SAM 2.1 (small)** | Promptable segmenter: we give it a box or click and get a clean mask. Apache-2.0. | Flood-fill + GrabCut |
| Original lighting without the old pattern | **Intrinsic decomposition** (Careaga & Aksoy, v2.1) | Splits the photo into albedo (old tile, paint) and shading (shadows, light). We keep only the shading. **Academic use only – not cleared for commercial use.** | Blurred photo luminance (`MARBLE_INTRINSIC=off`) |

Classical computer vision fills the gaps: RANSAC plane fitting, GrabCut, LSD line
detection, homographies, mip-mapped texture sampling.

Every optional model is imported lazily and **fails over to a classical path** – the
product degrades (e.g. to manual editing) rather than breaking.

## 5. The algorithm, step by step

### 5.1 Room scan (once per room, at upload)

1. **Depth.** MoGe-2 returns a 3D point (in mm) for each pixel and the focal length.
   Cached as `storage/geometry/{room}.npz`.
2. **Labels.** OneFormer gives class probabilities per pixel. The 150 ADE20K classes are
   folded into six codes – `OTHER, FLOOR, WALL, CEILING, COUNTERTOP, OBJECT`. Every
   *query* votes for the code of its best class, so the classes it hedges with are
   dropped; an object split between two queries still beats a slightly stronger
   "wall". (Summing every class of a group instead would make the object bucket – a
   hundred class probabilities – always win, and a kitchen counter would never be
   recognised as one.) Scores are upsampled to full resolution.
3. **Planes.** The floor and ceiling are RANSAC planes fitted to their labelled 3D
   points. Wall points are split into up to four vertical walls (numbered left to
   right). Each countertop gives a horizontal top (600-1200 mm above the floor) plus,
   if visible, a vertical front edge - the *slab* (20-40 mm), not the cabinet below
   it. **The worktops are also found in the room, not only where the labeller named
   them**: the label model often calls a kitchen unit "cabinet" or a concrete worktop
   "shelf", so the depth map looks for a flat horizontal surface at counter height
   that covers a good part of the picture - a table or a box is left out, and so are
   the shelves under a worktop. Clean-up rules handle labeller mistakes: floor-like
   specks on the floor are given back to the floor; a "wall" standing in front of a taller
   wall (a kitchen cabinet) becomes an object; wall seen below a countertop stops at the
   worktop.
4. **Object outlines.** Each object next to a surface is redrawn at full resolution:
   SAM 2 prompted with its box, snapped to the photo with GrabCut. Pixels are only taken
   off an object at its very edge or where its 3D points lie on a room plane – when
   unsure, the pixel stays with the object.
5. **Surface alphas.** Near a seam, each pixel belongs to the plane its camera ray hits
   first, so seams are **straight lines** (supersampled, anti-aliased) regardless of how
   noisy the labels are. Objects are cut out with a small safety margin and a soft edge.
   A **depth gate** then keeps tile only where MoGe's 3D point actually lies on the plane,
   which removes things the labels missed (e.g. a chair standing on the floor).
6. **Quads and tile layout.** Each surface becomes a quad + real size. The grid origin is
   placed like an installer would: wall rows start at the floor line and columns at the
   wall corner; floor rows follow the largest wall's base line; countertop rows follow the
   front edge. Gravity direction comes from the floor plane, else the ceiling, else the
   wall corner line.
7. **Lighting.** The intrinsic decomposition separates albedo from shading. Only the
   shading is stored (`shading.npy`) and used for every later render of the room.

Results are cached in `storage/scans/{room}/`.

### 5.2 Compose / render (every tile switch)

1. **Texture.** The slab photo is cropped to its real proportions and tiled at real size
   (px per mm), with random flips and slight brightness variation, anti-aliased grout
   joints (straight or staggered) or a seamless continuous slab.
2. **Inverse mapping.** For every masked pixel, the surface's homography maps it back onto
   the plane and samples the texture with mip-mapping (no moiré in the distance).
3. **Lighting.** The cached shading is normalised to the surface's median, cleaned of thin
   dark/bright lines (old grout mistaken for shadow), lightly blurred, and clipped, then
   multiplies the new tile so shadows keep their edges but the old pattern stays out.
   Polished marble gets a soft reflection.
4. **Composite.** Floor, then walls, then countertops are blended into one image using the
   per-surface alphas, so furniture stays in front.

### 5.3 Manual editor path

Clicks → SAM 2 mask → a plane built from the best source available: **MoGe points**
(most trusted) → **vanishing points** from detected lines → **fallback** assumptions. The
plane goes to the browser as a quad, which draws the joint grid live while the user drags
corners. The user can type or measure one real length to fix the scale exactly.

## 6. How the models communicate

The models **never call each other**. Each stage writes arrays or files, and the next stage
reads them. The pipeline is the glue.

```
photo ──> MoGe-2 ──────────> 3D points (mm), focal ────────────────┐
  │                                                                  │
  ├──> OneFormer ──> 6-code label map ──┐                            │
  │                                      ├─> layout.py (RANSAC)      │
  │                      3D points ──────┘     planes + walls         │
  │                                               │                   │
  ├──> SAM 2 <── boxes from label regions         │                   │
  │      └─> object outlines ─> GrabCut snap      │                   │
  │                    │                          v                   │
  │                    └────────────> coverage.py: alphas <── 3D points (depth gate)
  │                                               │
  │                                               v
  │                                   scan.py: quads + mm size + grid origin
  │                                               │
  └──> Intrinsic ──> shading ─────────────────────┤
                                                  v
  shop slab photo ─> texture.py ─────────────> render.py ──> composite image
```

What flows where:

- **MoGe points → planes and scale**: plane fitting, real tile size, depth gate.
- **Labels → regions**: which pixels are candidates for floor/wall/counter, and which are
  objects to protect.
- **Labels + points together**: a label alone can be wrong (a cabinet labelled "wall"); 3D
  points check it (it stands in front of the wall). Points alone are blurry at edges;
  labels and SAM sharpen them.
- **Label regions → SAM prompts**: SAM refines each object's outline.
- **Shading → render**: lighting, independent of geometry.

Because the contract is just "quad + mm size + alpha + shading", each model can be swapped
or turned off with an environment variable (`MARBLE_SEGMENTER`, `MARBLE_GEOMETRY`,
`MARBLE_LABELER`, `MARBLE_LABEL_MODEL`, `MARBLE_INTRINSIC`) without changing the others.

## 7. The output

- A single **composite image** of the room with the chosen product on the chosen surfaces.
- **Before/after slider**, chips for *All walls* / *Wall 1* / *Wall 2* / countertops.
- A floor tile, a wall tile and a countertop slab can be shown **together**.
- **Adjust**: pattern (straight / staggered / continuous slab), direction (0° / 90° / 45°),
  joint width and colour.
- **Download** the result.

## 8. Fine-tuning plan

The pretrained label model (OneFormer on ADE20K) knows general rooms, not our six codes or
our users' rooms. We improve it with data collected in normal use:

1. **Collection (on by default, `MARBLE_TRAINING_LOG`).** For each room, the model's
   original automatic scan is copied once to `storage/training/{room}/auto/`. Every time a
   customer uses "Fix a surface", we record the customer's mask, the replaced surface,
   quad, sizes and the room image. Each fix is effectively a **free human label** saying
   "the model was wrong here, this is right".
2. **Dataset export.** `scripts/export_training.py` builds a dataset: photo, user mask,
   the scan's replaced alpha, scanned vs corrected label maps (`labels_fixed.png`, where 255
   = ignore), and a manifest. Filters: `--kind`, `--since`, `--out`.
3. **Training.** `scripts/finetune_labeler.py` fine-tunes the label model through the
   app's own load / scoring code, so training and inference stay identical. Backbone frozen
   by default (fits a 6 GB GPU), ADE20K head kept, loss computed on the 6 app codes with
   edges weighted up. Held-out rooms are scored before and after (`report.json`). Needs at
   least 100 fixes by default.
4. **Deployment.** The result is saved to `storage/models/<family>-finetuned-<time>/`.
   Point `MARBLE_LABEL_MODEL` at that folder to use it – no code change.

**Privacy:** these are customers' photos; privacy and consent wording must cover this, and
`MARBLE_TRAINING_LOG=off` turns collection off.

## 9. Accuracy, speed and known limits

**Speed** (warm server, RTX 4050 laptop GPU, 1600 px photos): upload → first result
1.8–5.0 s (target < 10 s), tile switch 0.5–2.2 s (target < 3 s). The first upload after a
server start loads the models (~15–20 s once downloaded). Intrinsic shading adds about
1 s per upload.

**Accuracy:** on a synthetic room with known camera, MoGe-2 gets focal length within ~1 %
and perspective right, but absolute scale ~16 % small – single-photo metric depth is the
weakest link. **One measurement in the UI removes that error.**

**Honest limits:**

- The scan has been checked on synthetic rooms and one real empty corner. **Validation on
  real furnished-room photos is still pending.**
- Table/chair feet that look like floor can get ~2 cm of tile; the depth gate cannot
  remove an object's lowest few centimetres.
- Countertops are only found 600-1200 mm above the floor in MoGe's scale (which can be
  15-30 % off), so a worktop seen edge-on is found at the wrong height - but it is
  still found, and the customer can correct the size with one measurement.
- A free-standing table or a big box at counter height is left untiled (it is not
  big enough to be a worktop), but a worktop that is *small* in the picture can be
  missed.
- Each selected surface is one flat plane (no L-shaped rooms or stairs in one selection).
- Intrinsic shading is an estimate; very bright window light is clipped.

## 10. Licences and open items

| Component | Licence | Commercial use |
|---|---|---|
| MoGe-2 | MIT | Yes |
| OneFormer Swin-L | MIT | Yes |
| SAM 2.1 | Apache-2.0 | Yes |
| Intrinsic decomposition | Academic use only, possibly patented | **Not cleared** – can be switched off (`MARBLE_INTRINSIC=off`) |
| SegFormer-B5 (fallback labeller) | NVIDIA non-commercial | **No** |

Open items:

- Validate the scan on real furnished-room photos.
- Decide on the intrinsic-decomposition licence (ask the authors) or ship with it off.
- Shop accounts (today a single shared shop key), and cleanup of stored rooms and renders.
- Collect enough "Fix a surface" data to run the first fine-tune.
