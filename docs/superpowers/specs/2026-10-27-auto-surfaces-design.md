# Automatic surfaces + professional finish – design

Date: 2026-10-27. Status: draft for approval.

## Intent
Today a customer uploads a room photo, clicks a surface, checks a yellow quad and picks
a marble. It works, but it is manual and the edges are rough (jagged mask edges, e.g.
along the wall/ceiling line). The shop wants the opposite experience: the customer picks
a tile, uploads (or takes) a photo of their room, and within seconds sees the tile
installed on the right surfaces with a clean, professional finish – good enough that the
customer gets invested in the platform. The reference the shop pointed at is Roomvo
(the MSI visualizer): automatic wall/floor/ceiling detection, a Left/Right wall choice,
perfectly straight seams, real-size tiles, preserved lighting.

## Who uses it
- **Customers** of the shop, on phones (taking the photo on the spot) and on computers
  (uploading an existing photo) – both must work well.
- Their photos are **furnished, lived-in rooms**, not empty showroom corners.
- **The shop** maintains the catalogue.

## Goals
1. **Product-first journey** (decided by the user):
   1. Catalogue with three tabs: **Floor tiles / Wall tiles / Countertops**. Each product has
      "See it in my room".
   2. Upload or take one room photo. A short "scanning your room" step finds the
      surfaces automatically.
   3. Straight to a **before/after** result. Chips to choose **All walls** (default) or
      a single wall (Wall 1, Wall 2 …); a product tray plus the category tabs to switch
      tile or category **without re-uploading**; download.
2. **Placement follows the product type** (decided): floor tiles → floor; wall tiles →
   walls (all walls by default, one wall on request); countertop slabs → all detected
   countertops (added at the user's request), top surface plus the visible front edge
   in the same slab *(front edge: my call)*. Things on the counter (sink, hob,
   appliances, jars) stay in front like furniture.
3. **Customer's own tile** (decided), next to the shop's ready samples: photo + size
   (presets 300×600, 600×600, 600×1200, 800×800, or custom mm) + floor or wall.
   - Visible only to that customer and to the shop – never in the catalogue for other
     customers (decided).
   - Not remembered across visits; the customer keeps what they want by downloading the
     result (decided). It stays available for the rest of their visit.
4. **Professional finish** – what it means here:
   - Furniture, rugs, doors, windows, curtains and wall-hung items (paintings, TV,
     mirrors, switches) stay exactly as they are, in front of the new surface. **Rugs
     stay on top of new floor tiles** (decided).
   - Surface-to-surface edges (wall/floor, wall/ceiling, wall/wall corner) are perfectly
     straight, sharp and anti-aliased.
   - Surface-to-object edges follow the object closely, including thin legs, with no
     halo and no tile on the object.
   - Real lighting carries over: shadows under furniture, darker corners, window light.
   - Tiles are laid the way an installer would: real size, rows level, joints lined up
     with the wall corner / floor line.
5. **Speed**: first finished result **under 10 seconds** after upload (decided). Switching
   tile afterwards should feel quick (a few seconds at most).

## Anti-goals (what would make the shop wince)
- Tiles drawn over furniture or other objects.
- Jagged edges.

Consequence: when the system is unsure whether a pixel belongs to the surface, it leaves
it out. A small untiled strip is acceptable; tile over an object is not.

## Non-goals (for this project)
- **Paint** (dropped by the user).
- Ceiling products (the ceiling is detected only so wall edges can be cut against it).
- Embedding in the shop's own website: this is a **standalone website** (decided).
- Accounts/login, moderation of customer uploads.
- Choosing the cloud provider, hosting cost model, or deployment scripts.
- Perfection on extreme photos (fisheye, very dark, almost no visible surface): these
  should fail gracefully (see below), not be solved.

## Constraints
- Runs on a **cloud server with a GPU** (decided); the provider is still open. The
  10-second budget is for a single GPU of roughly the class in the dev PC (CUDA 12.4
  build).
- Existing stack stays: FastAPI + SQLModel/SQLite backend, React + Vite + TypeScript
  frontend, the `pipeline/` modules, and the conventions in `CLAUDE.md` (camera frame,
  quad order, `homography.ts` mirroring `geometry.py`, `_migrate` for new columns, lazy
  optional ML imports with classical fallback).
- MoGe-2 is already run once per room at upload and cached; reuse it (points, focal,
  normals) rather than adding a second depth model.
- Existing manual tools (click-to-select, quad drag, measure) stay as the "fix it" path
  when automatic detection gets something wrong. *(my call on their role)*
- Phone-first layout that also looks good on desktop. *(my call)*

## How it works – direction (my calls)
These are the proposed approach, not things the shop decided. The builder may choose
specific models/libraries within them.

1. **Room scan at upload** (once per room, cached like the geometry npz):
   - A pretrained indoor semantic-segmentation model (ADE20K-style classes; e.g. a
     Mask2Former/OneFormer/SegFormer checkpoint via `transformers`) labels every pixel:
     floor, wall, ceiling, and the "keep in front" classes (furniture, rug, door, window,
     curtain, painting, TV, mirror, plant, …). No custom training.
   - Wall pixels are split into separate walls by fitting planes to MoGe points/normals
     (RANSAC per orientation cluster). Walls are numbered left to right for the chips.
   - Countertop tops are horizontal planes fitted the same way; the front edge is a
     vertical plane meeting the top along a straight line.
   - The floor plane comes from MoGe as today; each wall gets a `Plane` in the same
     contract (quad + mm size), so `render.py` keeps working per surface.
2. **Clean surface boundaries**:
   - Where two detected planes meet, the edge is the projection of their 3D intersection
     line – a straight line – not the mask boundary. Wall/ceiling edges likewise.
   - Each surface becomes a polygon bounded by those lines and the image border, minus
     the "keep in front" objects.
3. **Clean object edges**:
   - Object masks are refined at full resolution (e.g. SAM 2 prompted from the semantic
     regions, or edge-aware refinement) and composited with a soft 1–2 px alpha edge.
   - Conservative by default: uncertain pixels go to the object, not the surface; a
     small safety shrink of the surface mask is acceptable.
4. **Rendering**: existing inverse mapping, mip-mapping, shading map and reflections,
   applied to every chosen surface in one composite. Tile layout aligns the grid with
   the wall base line / corner line and starts joints from the visible corner (builder
   decides the exact rule, as long as rows look level and joints meet corners cleanly).
5. **Speed**: scan (segmentation + MoGe + planes) once at upload; tile switches only
   re-render. Builder chooses render resolution and whether to do it on GPU so that the
   first result is under 10 s.

## Failure behaviour
- If no floor or no wall is found for the chosen tile type, say so in plain words and
  offer the manual select tool.
- If a wall is found but its plane is unreliable, it is left out of "All walls" rather
  than drawn wrong; the manual tool can add it.
- Every automatic result can be corrected with the existing manual tools.

## Calls made on review (mine – the shop can overrule)
- **Floor + wall together**: the result keeps one tile per surface type, like Roomvo –
  picking a wall tile keeps the floor tile already shown, and vice versa. Each can be
  removed again.
- **Categories**: a tile can be allowed on floor, wall or both (a set, not one enum).
  Existing marbles migrate as floor + wall + countertop. Countertops default to the
  continuous-slab layout.
- **Look controls**: pattern, direction, joint width/colour stay, tucked in an "Adjust"
  panel on the result screen with sensible defaults per tile; not shown up front.
- **Old vs new flow**: the product-first journey becomes the main customer page. The
  current manual editor stays reachable from the result ("Fix a surface"). A surface fixed or added by hand replaces/joins the automatic one and is
  kept with the room for later tile switches.
- **Customer tiles without accounts**: tied to the browser session (a random session id
  stored by the page); the shop sees all customer tiles in its Shop tab, marked as
  customer uploads.
- **10 s budget**: measured from the server receiving the photo to the result shown, on a
  warm server (models already loaded). Photos are downscaled in the browser before upload
  (long side ~2000 px); the download is at that render resolution.
- **No GPU / no model**: the scan still runs on CPU (slow, no 10 s promise); if the
  segmentation model is not installed, auto mode is off and customers get the manual
  tools. API tests use a stubbed scan, keeping the "no GPU models in tests" rule.

## Data changes
- Tiles get the allowed surfaces (any of floor / wall / countertop); existing data migrates through
  `models._migrate`.
- Customer-uploaded tiles are stored with a source flag and the session id.
- Room scan results (labels, wall planes) are cached per room next to the geometry npz.

## Left to the builder
- Exact segmentation model and checkpoint, object-mask refinement method.
- Wall clustering details, thresholds, how many walls to show at most.
- Tile start/centering rule within "joints meet corners, rows level".
- API shape for scan/result endpoints; frontend component structure.
- Test photos: assemble a small set of furnished room photos (phone and camera) with
  expected surfaces, and check against the anti-goals (no tile on objects, straight
  seams) and the 10 s budget.

## Done when
- From the catalogue, a customer can pick a floor tile, wall tile or countertop slab (or their own), upload or
  take a furnished-room photo, and see a before/after within 10 s on a warm GPU server,
  with no tile over furniture, rugs, wall-hung items or things on the counter and straight surface seams.
- "All walls" and single-wall chips work; switching tile or category does not
  re-upload; a floor tile and a wall tile can be shown together.
- A customer's own tile is visible to them and the shop only; the result can be
  downloaded.
- Manual tools still work as the correction path; backend tests still pass.
