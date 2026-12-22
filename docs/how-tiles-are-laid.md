# How a tile gets onto a room photo

From the models' output to the finished picture: every step, the file and function that does it,
and the switch that turns it on or off. Written 2026-12-22 against the code as it is now.

> **In one sentence.** Three models read the photo once when it is uploaded (depth, labels, light);
> the **scan** turns their output into surfaces (floor, walls, worktops), each an *alpha mask* plus a
> *plane* in millimetres; when the seller picks a tile, **compose** draws each surface's outline,
> maps the tile through its plane and lights it with the room's light.

---

## Contents

1. [The big picture](#1-the-big-picture)
2. [Stage 1 – the upload: three models read the photo](#2-stage-1--the-upload-three-models-read-the-photo)
3. [The label model in detail](#3-the-label-model-in-detail)
4. [Stage 2 – the scan: from labels to surfaces](#4-stage-2--the-scan-from-labels-to-surfaces)
5. [What the scan saves](#5-what-the-scan-saves)
6. [Stage 3 – compose: from surfaces to the picture](#6-stage-3--compose-from-surfaces-to-the-picture)
7. [Inside `render_surface`: one surface, one tile](#7-inside-render_surface-one-surface-one-tile)
8. [Countertops: the slab](#8-countertops-the-slab)
9. [When a person fixes a surface](#9-when-a-person-fixes-a-surface)
10. [The model check (seeing the model against the scan)](#10-the-model-check)
11. [Every switch](#11-every-switch)
12. [Every file, in one table](#12-every-file-in-one-table)
13. [The tests that hold it](#13-the-tests-that-hold-it)

---

## 1. The big picture

```mermaid
flowchart LR
    P[Room photo] --> U["Upload<br/>api/rooms.py create_room"]
    U --> M1["Depth model<br/>MoGe-2<br/>depth.py"]
    U --> M2["Label model<br/>OneFormer<br/>labels.py"]
    U --> M3["Light model<br/>Marigold<br/>intrinsic.py"]
    M1 -->|3D points in mm| S["Scan<br/>pipeline/scan.py scan_room"]
    M2 -->|codes + classes per pixel| S
    S -->|surfaces: alpha + plane + grid origin| D[("storage/scans/{room}/<br/>scan.json + PNGs")]
    M3 -->|shading.npy| D
    T[Seller picks a tile] --> C["Compose<br/>api/compose.py draw"]
    D --> C
    C --> R["render_surface per surface<br/>pipeline/render.py"]
    R --> O[Finished picture<br/>renders/{room}/...jpg]
```

The three stages, and when each runs:

| Stage | Runs | Main code | Output |
|---|---|---|---|
| 1. Models | once per photo, at upload | `services/scanning.py` | depth points, label map + classes, lighting map |
| 2. Scan | once per photo, right after the models | `pipeline/scan.py` `scan_room` | `RoomScan`: surfaces with alpha, plane, grid origin |
| 3. Compose | every time a tile, grout or pattern changes | `api/compose.py` `draw` | the finished JPEG |

The one rule that ties stage 2 to stage 3: **the render never sees the camera or the models.** It only
gets, per surface, an **alpha** (where the tile goes, 0 to 1 per pixel), a **plane** (`geometry.Plane`:
a quad on screen plus its real width and height in mm) and a **grid origin** (`offset_mm`, where the
first tile joint is). Change the models or the scan and the renderer does not change, and the reverse.

---

## 2. Stage 1 – the upload: three models read the photo

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as api/rooms.py create_room
    participant Q as services/scan_queue.py
    participant S as services/scanning.py
    participant G as GPU worker (optional)
    B->>R: POST /api/rooms (photo, exif_head, ticket)
    R->>R: save photo, read focal length from EXIF
    alt MARBLE_GPU=here (default)
        R->>Q: wait for this GPU's turn (one room at a time)
        Q->>S: estimate_geometry -> scan_room -> decompose_room
    else MARBLE_GPU=workers
        R->>G: job on services/job_board.py (POINTS, SURFACES, LIGHT)
        G-->>R: one zip, checked by gpu._checked
    end
    S-->>R: RoomGeometry + RoomScan
    R-->>B: the room with its scan block
```

| Step | Model | File / function | What comes out | Kept in |
|---|---|---|---|---|
| Focal length | none (EXIF) | `scanning.exif_focal` | the photo's focal length, or none | `Room.focal_px`, `focal_source` |
| Depth | **MoGe-2** (pinned revision) | `pipeline/depth.py` `get_estimator().estimate` via `scanning.estimate_geometry` | `RoomGeometry`: a 3D point in mm for every `stride`-th pixel, its `valid` mask, MoGe's own focal | `storage/geometry/{room}.npz` |
| Labels | **OneFormer Swin-L** (ADE20K) | `pipeline/labels.py` `label_full` via `scanning.scan_room` | a **code** per pixel and the model's **class** per pixel (`ClassHints`) | `labels.png` (after the scan's fixes), `classes.png` (the model's own) |
| Object outlines | **SAM 2** (else GrabCut) | `pipeline/objects.py` `get_refiner` | used inside the scan (section 4, step 7) | – |
| Light | **Marigold IID Lighting** | `pipeline/intrinsic.py` via `scanning.decompose_room` | the room's light without its colours (linear shading) | `storage/scans/{room}/shading.npy` + `shading.json` |

If the depth model or the label model is missing or fails, the scan is `"unavailable"` and only the
manual editor works. Without the light model the render lights the tile from the blurred photo instead
(section 7). `training.save_auto` keeps a first copy of the scan for fine-tuning.

---

## 3. The label model in detail

`pipeline/labels.py`. The model knows the 150 ADE20K classes ("wall", "floor", "cabinet", "sink",
...). The app needs only six **codes**:

| Code | Value | ADE20K classes folded into it (`class_lut`) |
|---|---|---|
| `OTHER` | 0 | sky, building |
| `FLOOR` | 1 | floor |
| `WALL` | 2 | wall |
| `CEILING` | 3 | ceiling |
| `COUNTERTOP` | 4 | countertop, counter, kitchen island |
| `OBJECT` | 5 | **everything else** (cabinet, shelf, sink, table, person ...) |

```mermaid
flowchart TB
    A["Photo, shrunk to 640 px short side<br/>_input"] --> B["The model: class x mask probabilities<br/>at 1/4 size (_scores, semantic_scores)"]
    B --> C{"Folding rule<br/>MARBLE_LABEL_FOLDING"}
    C -->|"top1 (default): each query votes<br/>for its best class's code"| D[6 code scores]
    C -->|"sum: every class votes,<br/>a code's classes add up"| D
    D --> E["upsampled_argmax<br/>codes at full size"]
    B --> F["The best class inside the winning code<br/>(_classes, with_classes=True)"]
    F --> G["ClassHints: classes, worktop_like,<br/>fixtures, columns"]
    E --> H[label map: codes]
```

Why the classes are kept too (`ClassHints`): the codes lose what an object *is*. The scan needs to
know that an object is worktop-like (`WORKTOP_LIKE_NAMES`: shelf, cabinet, counter ...), a fixture
that is never a worktop (`FIXTURE_NAMES`: sink, toilet, stove ...), or a column (`COLUMN_NAMES`).

Why `top1` is the default: with `sum`, the hundred-plus object classes added together always beat
"counter", so a kitchen worktop the model called "cabinet" and "counter" at once was never a countertop.

The model is chosen by `MARBLE_LABEL_MODEL` (`labeler_class`: OneFormer or Mask2Former by name). A
fine-tuned model (`scripts/finetune_labeler.py`) plugs in the same way.

---

## 4. Stage 2 – the scan: from labels to surfaces

`pipeline/scan.py` `scan_room(image, labels, geo, focal, refiner, hints)`. The label map is corrected
step by step with the depth points; the corrected map is what is saved as `labels.png`.

```mermaid
flowchart TB
    L["label map (codes)<br/>+ ClassHints + depth points"] --> P1
    P1["1 fit_room_planes<br/>layout.py"] --> P2["2 promoted worktops -> COUNTERTOP"]
    P2 --> P3["3 absorb_floor_specks"]
    P3 --> P4["4 reclaim_floor_walls (off)"]
    P4 --> P5["5 drop_furniture_walls + wall cap"]
    P5 --> P6["6 join_pilasters"]
    P6 --> P7["7 refine_objects<br/>objects.py (SAM 2)"]
    P7 --> P8["8 surface_alphas<br/>coverage.py"]
    P8 --> P9["9 _one_piece<br/>pieces.py"]
    P9 --> P10["10 _surfaces: quads + grid origin<br/>geometry.py"]
    P10 --> P11["11 _leftovers<br/>leftover.py, clad.py"]
    P11 --> OUT["RoomScan: surfaces, labels,<br/>classes, leftovers"]
```

### Step 1 – planes: `layout.fit_room_planes`

Each kind of surface becomes one or more **planes** in 3D (a normal and a distance, in the depth
model's mm) with its **support** (the pixels on it).

| Kind | How it is found | Function |
|---|---|---|
| Floor | RANSAC on the FLOOR pixels' points; it also measures the depth noise (`band`) every other plane uses | `_fit_floor` |
| Ceiling | RANSAC, level with the floor | `_fit_ceiling` |
| Walls | upright planes (by gravity from the floor); near-parallel ones joined; numbered left to right | `_fit_walls`, `_same_plane`, `_one_bent_wall` (`BENT_WALL_MERGE`), merge guard (`WALL_MERGE_GUARD`), `_with_min_band` (`WALL_MIN_BAND`) |
| Wall crossings | where wall A's infinite plane passes through wall B, B's strip goes back to B | `_whole_walls` (`WALL_CROSSINGS`) |
| Countertops the model named | the top's level plane + one upright **front face** per straight arm of its front edge | `_fit_counters`, `_fit_counter`, `_edge_planes`, `_front_boundary`, `_straight_runs`, `_seam_band`, `_front_extent` |
| ... grown | an arm the model called "cabinet", on the same plane and touching it | `_grow_on_plane` |
| ... promoted | (off) worktops called "cabinet" at the found height | `_promote_counter_tops` (`PROMOTE_COUNTERS`) |
| Worktops the model did **not** name | heights of worktop-like object pixels above the floor, histogrammed; a level, flat, big, band-shaped plane per peak; the topmost of a stack | `_worktop_planes`, `_keep_topmost`, `_band_shape`, `_worktop_size` (`WORKTOPS`) |
| One worktop, not two | counters on one plane, joined through countertop/object pixels, within 1 m | `_merge_counters` |
| L-shaped worktops | each arm cleaned in its own columns, grown along its seam, clipped at the corner | `_shape_arms` |

Ids: `floor`, `ceiling`, `wall-1..n`, `counter-1..n`, `counter-1-edge`, `counter-1-edge2` ...

### Steps 2 to 6 – the label map corrected

| # | What | Why | Function | Switch |
|---|---|---|---|---|
| 2 | Worktop pixels the model called something else become COUNTERTOP (never a fixture) | so the object cut keeps them | `scan_room` | – |
| 3 | Floor-coloured OBJECT specks on the floor plane go back to floor | small mislabels on the floor | `layout.absorb_floor_specks` | – |
| 4 | WALL pieces lying flat on the floor's plane become floor | the model calls a floor's far end wall | `layout.reclaim_floor_walls` | `FLOOR_RECLAIM` (off) |
| 5 | "Walls" in front of a taller wall (cabinets), and wall pieces under the counter, become OBJECT; at most 4 walls, counted after this | cabinets labelled wall | `layout.drop_furniture_walls` | `WALL_TOPS` (off), `LATE_WALL_CAP` (on) |
| 6 | A flat pillar parallel to a wall, close to it, joins that wall (`proud`) | a pilaster is part of the wall | `layout.join_pilasters`, `_proud_wall_pieces` | `PILASTERS` (on) |

### Step 7 – object outlines: `objects.refine_objects`

The model's object outlines are coarse (1/4 resolution). Next to a surface they are redrawn at full
size: SAM 2 with a box prompt, snapped with GrabCut (else GrabCut alone); a huge region (touching
furniture) is prompted piece by piece along its outline (`SamRefiner.refine_tiled`). Removal is
careful: only the edge ring, or pixels the depth proves are not on the surface. **The scan errs
towards objects**: an unsure pixel stays the object's.

### Step 8 – where the tile may go: `coverage.surface_alphas`

This turns planes into **alphas** (float 0..1 per pixel, anti-aliased).

```mermaid
flowchart TB
    A["Each shell plane (floor, walls, ceiling)"] --> B["Eligible: near its kind's label<br/>AND near its own support<br/>(never onto an orphan label of another kind)"]
    B --> C["Seam ends (SEAM_ENDS, off):<br/>a plane stops where its surface ends"]
    C --> D["Depth: a pixel whose point lies on another<br/>eligible plane, not this one, is that plane's"]
    D --> E["First hit along the camera ray wins<br/>straight, supersampled seams (_ownership)"]
    E --> F["Objects and countertops cut out<br/>with SAFETY_PX (object_alpha / refined_object_alpha)"]
    F --> G["Depth gate: tile only where the point<br/>is within the plane's tolerance (depth_gate)"]
    G --> H["Pilaster closes its hairline (PROUD_CLOSE_PX)"]
    H --> I["remove_slivers: thin strips and islands<br/>next to objects -> 0"]
    I --> J["Countertop top / faces split the<br/>COUNTERTOP region, each face in its arm's columns"]
```

`MARBLE_EDGE_REFINE=off` turns off the photo-guided object edge and the sliver clean-up.

### Step 9 – a wall is one wall: `pieces.one_piece_walls`

A plane is infinite, so wall seen through a doorway could be "Wall 1" a room away. Each wall keeps its
largest piece; specks and pieces cut off from it by the room's shell (another wall's or the floor's
tile) are taken away and stay bare (`WALL_PIECES`, on).

### Step 10 – quads and the tile grid: `scan._surfaces`

| What | How | Function |
|---|---|---|
| Each surface's quad | `geometry.plane_from_fit`: a rectangle on the fitted plane around the mask, as `tl tr br bl` on screen, with its width and height in mm; dropped if not valid or off screen | `plane_from_fit`, `quad_is_valid`, `_quad_from_homography` |
| Gravity | from the floor, else the ceiling | `_gravity` |
| A wall's grid origin | the wall's floor line and its corner with the next wall, so joints line up round a corner | `_wall_offset`, `_corner`, `_meet` |
| The floor's grid | turned to the largest wall, origin on that wall's floor line | `_transfer` |
| A worktop's faces | each face's grid starts on its own seam, at the corner it shares with another face | `_arm_origin` |
| A face's slab geometry | the top's plane, the face's plane, gravity, the arm's columns, the focal | `ScanSurface.edge` |

### Step 11 – the wall left bare: `leftover.py`

Wall-labelled pixels under no surface are judged one piece at a time, each with one reason
(`no_floor`, `no_depth`, `low`, `beyond`, `on_wall`, `not_flat`, `not_a_box`, `too_many` ...). A piece
that is a box standing before a found wall is clad like a person's box (`clad.clad_faces`, its faces
as `wall` surfaces of one `group`, `source="scan"`). `WALL_LEFTOVERS` (on). Never fails the scan.

---

## 5. What the scan saves

`scan.save_scan` writes atomically into `storage/scans/{room}/` (`scan.json` last; hold
`scan.room_lock` around a load-modify-save):

| File | What |
|---|---|
| `scan.json` | every surface: id, kind, label, quad, `width_mm`, `height_mm`, `offset_mm`, splits, parts, `edge`, `made_by`, `group`; `scan_version`; `leftovers` |
| `{surface}.png` | the surface's alpha |
| `labels.png` | the label map **after** the scan's corrections |
| `classes.png` | the label model's **own** class per pixel (scan version 3 and later) |
| `shading.npy` + `shading.json` | the room's light (stage 1) |

The data classes are `scan.ScanSurface` and `scan.RoomScan`; `scan.scan_block` is what the API returns.

---

## 6. Stage 3 – compose: from surfaces to the picture

### What the browser sends

The room view (`pages/RoomView.tsx`, logic in `hooks/useRoomView.ts`) keeps, per surface kind, the tile
for all walls and each wall's own (`lib/surfaceTiles.ts`). `composeLayersOf` groups equal tiles into
**layers** (at most 20) and calls `api.compose` ->

```
POST /api/rooms/{id}/compose
{ "layers": [ { "marble_id", "surface_ids": [...], "layout", "rotation_deg",
                "grout_mm", "grout_color", "finish",
                "thickness_mm"?, "overhang_mm"?, "edge_profile"? } ],
  "skirting": true }
```

### What the server does: `api/compose.py` `draw`

```mermaid
flowchart TB
    A["own_room: only the owner or the admin"] --> B["room scale: roomscale.scaled_scan<br/>(the customer's measurement, Room.scale)"]
    B --> C["each layer: owned_marble + the product<br/>is offered for that surface kind"]
    C --> D["jobs sorted by drawing.render_key<br/>floor, walls, clad boxes, countertops"]
    D --> E["load: photo, photo_lines (LSD), shading,<br/>covered (OBJECT pixels), room points"]
    E --> F["wall frames: geometry_cache.wall_frames<br/>(level.wall_frames) x room scale"]
    F --> G["outlines: drawing.drawn_room<br/>(section 6.1)"]
    G --> H{"each surface,<br/>in drawing order"}
    H -->|floor / plain wall| I["drawing.parts (splits)<br/>-> render_surface"]
    H -->|clad box face| J["render_surface with group_light<br/>no mirror, covered=None"]
    H -->|countertop| K["countertop.render_worktop<br/>top + faces as one slab"]
    I --> L["skirting bands (SKIRTING, off)"]
    J --> M
    K --> M
    L --> M["band.retone (BAND, off)"]
    M --> N["save renders/{room}/{id}.jpg<br/>room_record: tiles used, last picture"]
```

### 6.1 The outlines: `drawing.drawn_room`

The scan's alphas are a little ragged. Before anything is drawn, the plain walls' and the floor's
outlines are cleaned **together** (`_outlines_as_before`):

| # | What | Function | Switch |
|---|---|---|---|
| 1 | Long near-straight edges redrawn straight, snapped to a line of the photo, never onto an object | `straighten.straighten_alpha` with `not_this_surface` | `STRAIGHTEN` |
| 2 | Give back a crack of photo straightening opened between two tiles | `_no_new_cracks` | `CLEAN_SEAMS` |
| 3 | Close the strip of photo between a hand-made wall and its neighbour | `level.join_walls` | – |
| 4 | Put the seam of two walls at a corner on the line where their planes meet | `level.corner_seams` | – |
| 5 | The floor straightened, then cracks closed again in drawing order | `straighten_alpha`, `_no_new_cracks` | – |
| 6 | Every scanned wall one piece as it is seen | `_walls_whole` (`pieces.whole_as_seen`) | `WALL_PIECES` |

With the skirting on, `_outlines_with_skirting` runs instead (walls closed down to the floor line,
bands 100 mm tall, the floor closed up under them; `pipeline/skirting.py`, `room_edges.py`).

The **benchmark** (`scripts/benchmark.py`) and the **hover map** (`drawing.surface_map`,
`seen_places`) use these same outlines, so what is scored and what is highlighted is what is drawn.

### 6.2 The walls' one frame: `level.py`

Every wall's plane is refitted to the room's points and held upright by gravity (`wall_planes`), and
every wall gets its grid on **one floor line** and on its corner with the next wall (`wall_frames`).
So a joint 600 mm up is 600 mm up on both walls of a corner. Without depth points a wall is drawn
with its saved quad and `offset_mm`.

### 6.3 The room's one scale: `roomscale.py`

The depth model's millimetres are not exactly real millimetres. `Room.scale` (1 until the customer
measures something in "Fix a surface") converts them. `compose` is the one place it is applied
(`scaled_scan`, `scaled_frames`, `scaled_geometry`); every fit is made on the unscaled points.

---

## 7. Inside `render_surface`: one surface, one tile

`pipeline/render.py` `render_surface(photo, alpha, plane, texture, finish, rotation, offset_mm,
shading, grout_mm, ..., covered, light_ref, reflect)`.

```mermaid
flowchart LR
    A["alpha<br/>(where)"] --> S
    P["plane: quad + mm<br/>(how big, which way)"] --> S["sample_plane<br/>each pixel -> its point on the plane<br/>(inverse homography)"]
    T["texture: product photo<br/>tiled at real size + grout"] --> S
    S --> X["tile colour per pixel<br/>anisotropic sampling (MIP=aniso)"]
    X --> L{"room light"}
    L -->|"shading.npy exists"| L1["decomposed_shading_map<br/>(cached per surface)"]
    L -->|"no light model"| L2["shading_map<br/>blurred photo"]
    L1 --> Y["tile x light"]
    L2 --> Y
    Y --> R["+ reflection_layer<br/>(polished finish, reflect=True)"]
    R --> B["blend: photo x (1 - alpha) + tile x alpha"]
```

| Part | What it does | Code |
|---|---|---|
| The texture | the product photo cropped to its aspect, made seamless, tiled at its real mm size in the layout (straight, staggered ...), grout drawn in | `products.product_texture` -> `texture.build_texture`, `_draw_grout` (cached; `products.clear_textures()` on a product change) |
| Where each pixel lands on the tile | the plane's homography inverted per pixel, rotation and grid origin applied | `render.plane_coords`, `sample_plane` |
| Sharpness far away | the blur level from the minor axis of the pixel's footprint, sampled along the major one | `_sample_aniso` (`MIP=aniso`), `_sample_trilinear` |
| The room's light | the light model's shading, blurred over a few grout widths so the old tiles' joints do not print through | `decomposed_shading_map`, `_cached_shading_map` (`SHADING_MODE`) |
| ... without the light model | the photo's own luminance, blurred within the surface | `shading_map` |
| An object the tile covers | `covered` (OBJECT pixels): its light is filled in from the surface around, so the object does not show through, unless it is half the surface or more (the customer is cladding it) | `_fill_covered`, `COVER_SELF_FRAC` |
| A glossy finish | a faint mirror image of the room | `reflection_layer` (`GLOSS`) |
| The edge | the alpha as it is (already anti-aliased) | final blend |

**The two kinds of millimetres** (a known trap): everything from the depth model is in the model's mm;
products and what the customer types are real mm; `Room.scale` converts, only in compose, `/api/render`
and `selections.selection_block`.

---

## 8. Countertops: the slab

`pipeline/countertop.py` `render_worktop` is the one place a worktop is drawn (compose, the editor's
`/api/render`, the reference images and `scripts/diagnose_top.py` all call it). The top and all its
front faces are drawn as **one slab** of the product's thickness (`SlabSpec`: thickness, overhang,
profile; the product's own values, or the room view's preview override).

| Part | Code |
|---|---|
| The seam between top and face, the band below it at the product's thickness, its anti-aliased edge | `slab_edge.seam_rows`, `band_mask`, `band_alpha` |
| The overhang (front moved out), the edge profile's light (square, eased, bevel, bullnose) | `slab_edge.slab_face`, `PROFILES`, `profile_shape`, `profile_tone` |
| The light on the slab's edge: its tone, the corner, the shadow it casts | `render.edge_lighting` |
| What stands in front of a face cuts it, by depth | `countertop.occlusion` |
| The top straightened, but its own outline kept just above the seam | `straighten_alpha`, `SEAM_STRIP_PX` |

The slab is built **when the room is drawn** (`countertop.build_slab`), not when it was scanned, so one
room can be shown with a 20 mm and a 40 mm slab. Scans made before `edge` was kept use the band they
were made with.

---

## 9. When a person fixes a surface

The models are not always right; "Fix a surface" changes the scan, and the next compose draws the fix.

```mermaid
flowchart LR
    A["Fix a surface<br/>pages/Visualize.tsx"] --> B["/selection: the scan's outline<br/>as the start"]
    B --> C["clicks: segment.py (SAM 2)<br/>loops: lasso.apply_loop<br/>edge: lasso.apply_edge"]
    C --> D["POST .../scan/surfaces<br/>api/rooms.py add_scan_surface"]
    D --> E["selections.edits: what the person<br/>kept skips the object cut"]
    E --> F{"box or pillar ticked?"}
    F -->|yes| G["cladding.clad_faces<br/>faces.split_faces (one surface per face)"]
    F -->|no| H["one surface, made_by=hand"]
    G --> I[scan.json updated]
    H --> I
    I --> J["training.log_fix: the fix kept<br/>for fine-tuning the label model"]
```

A typed or measured width sets the room's scale (`scaling.in_room_scale`, section 6.3). Split lines
(`partition.py`, `PUT .../splits`) give parts of a surface their own tile (`drawing.parts`).

---

## 10. The model check

To see how far the label model and the final tiles agree: in the room view's **Menu**, the admin's
**"Model check: the label model against our scan"** (`GET /api/admin/rooms/{id}/label-check`,
`services/label_check.py`, `components/LabelCheckView.tsx`). Hovering a kind paints the model's pixels
light orange, ours light blue, stripes where both; the panel gives the numbers per kind at full size.
The model's side is `classes.png` folded to codes; ours is the room as it is drawn
(`drawing.seen_places`).

---

## 11. Every switch

All are `MARBLE_*` environment variables. "Per call" ones are read when asked (`pipeline/config.py`);
the others need a restart.

| Switch | Default | Stage | What it does |
|---|---|---|---|
| `LABEL_MODEL` | OneFormer Swin-L | 1 | which label model (restart) |
| `LABEL_FOLDING` | `top1` | 1 | how classes become codes |
| `LABELER` | `auto` | 1 | `off`: no label model, scan unavailable |
| `GEOMETRY` | MoGe-2 | 1 | `da3`: Depth Anything 3; `classic` (tests) |
| `INTRINSIC` | on | 1, 3 | the light model; off: lit from the blurred photo |
| `SEGMENTER` | SAM 2 | 2, 9 | `classic`: flood fill + GrabCut |
| `GPU` | `here` | 1 | `workers`: the models run on other PCs |
| `WORKTOPS` | on | 2 | find the worktops the model did not name (restart) |
| `PROMOTE_COUNTERS` | off | 2 | promote "cabinet" tops at the counter's height (restart) |
| `WALL_CROSSINGS` | on | 2 | `_whole_walls` |
| `WALL_MERGE_GUARD` | off | 2 | keep a box's plane apart from the wall |
| `BENT_WALL_MERGE` | off | 2 | join a bent wall's halves |
| `WALL_MIN_BAND` | off | 2 | a wall's band never under 40 mm |
| `FLOOR_RECLAIM` | off | 2 | step 4 |
| `WALL_TOPS` | off | 2 | step 5, by the walls' tops too |
| `LATE_WALL_CAP` | on | 2 | count the 4 walls after the furniture rule |
| `PILASTERS` | on | 2 | step 6 |
| `EDGE_REFINE` | on | 2 | photo-guided object edge, slivers removed |
| `SEAM_ENDS` | off | 2 | a plane stops where its surface ends |
| `WALL_PIECES` | on | 2, 3 | a wall is one wall |
| `WALL_LEFTOVERS` | on | 2 | bare boxes clad by the scan |
| `STRAIGHTEN` | on | 3 | straight outlines |
| `CLEAN_SEAMS` | on | 3 | no crack between two tiles |
| `SKIRTING` | off | 3 | the 100 mm strip along the walls' feet |
| `BAND` | off | 3 | re-tone the rim around objects |
| `MIP` | `aniso` | 3 | texture sampling |
| `SHADING_MODE` | `full` | 3 | `lowfreq`: a harder blur of the light; `flat`: no room light (a diagnostic) |
| `GLOSS` | `on` | 3 | the reflection: `off`, or a multiplier 0 to 1 |
| `SLAB_EDGE` | on | 3 | the countertop's edge lighting |

---

## 12. Every file, in one table

**Stage 1 – models** (`backend/app/`)

| File | Role |
|---|---|
| `api/rooms.py` | `create_room` (upload), `add_scan_surface`, splits, removal |
| `services/scanning.py` | `scan_upload`, `estimate_geometry`, `scan_room`, `decompose_room`, `find_room`, `ok_scan` |
| `services/scan_queue.py` | one room at a time on this GPU |
| `services/gpu.py`, `services/job_board.py`, `services/wire.py`, `worker.py`, `api/workers.py` | the models on other PCs |
| `pipeline/depth.py` | MoGe-2 / DA3, `RoomGeometry` |
| `pipeline/labels.py` | the label model, codes, `ClassHints` |
| `pipeline/objects.py` | SAM 2 / GrabCut object outlines |
| `pipeline/intrinsic.py` | Marigold lighting |
| `training.py` | the scan's first copy and every fix, for fine-tuning |

**Stage 2 – scan** (`backend/app/pipeline/`)

| File | Role |
|---|---|
| `scan.py` | `scan_room`, `_surfaces`, `ScanSurface`, `RoomScan`, save / load |
| `layout.py` | planes; worktops; specks, furniture walls, pilasters |
| `coverage.py` | `surface_alphas`, `depth_gate`, object cut, slivers |
| `pieces.py` | a wall is one wall |
| `geometry.py` | `Plane`, quads, homographies, `plane_from_fit` |
| `slab_edge.py` | a countertop's seam and front faces |
| `leftover.py`, `clad.py`, `faces.py` | bare walls; boxes and their faces |
| `config.py` | the switches |

**Stage 3 – compose and render**

| File | Role |
|---|---|
| `frontend/src/hooks/useRoomView.ts`, `lib/surfaceTiles.ts` | the tiles per surface, the layers sent |
| `api/compose.py` | `compose`, `draw`, `surface_map` |
| `services/drawing.py` | `render_key`, `drawn_room`, outlines, `parts`, `covered`, `surface_map`, `seen_places` |
| `services/geometry_cache.py` | the points, the floor, the walls' frames, cached |
| `services/scaling.py`, `pipeline/roomscale.py` | the room's one scale |
| `pipeline/level.py` | walls' frames, `join_walls`, `corner_seams` |
| `pipeline/straighten.py` | straight outlines on the photo's lines |
| `pipeline/skirting.py`, `pipeline/room_edges.py` | the skirting |
| `services/cladding.py` | a box's faces and their light |
| `pipeline/partition.py` | split lines and parts |
| `products.py`, `pipeline/texture.py` | the tiled texture |
| `pipeline/render.py` | `render_surface`, light, reflection, edge light |
| `pipeline/countertop.py` | `render_worktop`, the slab |
| `pipeline/band.py` | the rim re-toned (off) |
| `services/room_record.py` | the tiles used, the last picture |

**Checks**

| File | Role |
|---|---|
| `services/label_check.py`, `components/LabelCheckView.tsx`, `lib/labelCheck.ts` | the model check |
| `app/benchmark.py`, `scripts/benchmark.py` | the real-room benchmark |
| `scripts/export_training.py`, `scripts/finetune_labeler.py` | the label model's fine-tune |

---

## 13. The tests that hold it

| What | Test |
|---|---|
| The renderer, pixel by pixel | `tests/test_reference.py` (`tests/reference/*.png`, `scripts/freeze_reference.py`) |
| The whole compose on ray-cast rooms | `tests/test_compose_reference.py` |
| Planes, worktops, labels | `test_layout.py`, `test_scan.py`, `test_countertop_bugs.py` |
| Alphas, walls, seams | `test_pieces.py`, `test_level.py`, `test_straighten.py` |
| Scale, slab, faces | `test_room_scale.py`, `test_slab_edge.py`, `test_faces.py` |
| The browser's maths matches the server's | `frontend/src/__tests__/` parity tests (`scripts/make_parity.py`) |
| The model check | `test_label_check.py`, `labelCheck.test.ts` |
| On real rooms | `scripts/benchmark.py --run`, results in `docs/benchmark-2026-12-06.md` |
