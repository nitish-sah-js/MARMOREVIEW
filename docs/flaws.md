# The flaws of the main feature, 2026-12-02

The main feature is: a customer uploads a room photo, and the app lays a tile on the floor,
the walls and the countertop, in the right perspective, with clean edges. This file says where
that fails, why, what was tried, and what failed. It is written to be taken to the research
literature, so each flaw is named the way a paper would name it (section 9).

Every statement carries one of three marks:

- **[code]** read in the code on 2026-12-02 (the file and the constant are named).
- **[measured]** a number from a run that is written down in `docs/`.
- **[not traced]** a likely cause that nobody has confirmed on the photo in question.

Nothing here is softened. Where something works, it is said in one line, because it matters
for the question "is this a dead end".

## 1. The verdict first

1. **The floor is found well and edged badly.** Median floor IoU is 0.991 on 36 real rooms,
   but only 76 % of the floor's outline lies within 3 px of the true one. [measured]
2. **The walls are mediocre on both counts.** Mean IoU 0.810; 63 % of the outline within
   3 px; 16 of 36 rooms under 0.80 IoU. [measured]
3. **The countertop is not a working feature.** In 4 of 12 kitchens it is not found at all,
   in 1 only half. Its size is a guess (15-30 % off). Its end caps are not drawn. [measured]
4. **The edge problem is not a bug that one more rule will fix.** Three separate plans ended
   at the same sentence: the limit is the outline itself. The evidence the scan has (a label
   map made at 160 px, a depth point every 4 px with a 3 % tolerance, and the photo's colour)
   cannot place an edge to a pixel. [measured, section 6]
5. **The room model has no skirting.** A real room has a 60-100 mm strip between floor and
   wall with two lines. Ours has two planes and one line. That is the cause of the gap and of
   the floor tile climbing the wall. No stage handles it. [code]
6. **It is not a dead end, but the current road is.** More hand-written rules on top of the
   same three sources of evidence will not get there. What has never been tried: fine-tuning
   the label model on our own corrections, a boundary or matting model at full resolution,
   and a model or a line-based step that gives the wall-floor line directly (section 8).

## 2. What runs, in order

At upload, once per room (`services/scanning.py`, `pipeline/scan.py: scan_room`): [code]

| # | Step | Model or method | File |
|---|---|---|---|
| 1 | A 3D point per pixel, and the focal length | MoGe-2 ViT-L (`Ruicheng/moge-2-vitl-normal`), one forward pass | `depth.py` |
| 2 | What each pixel is | OneFormer Swin-L trained on ADE20K (150 classes), folded to 6 codes | `labels.py` |
| 3 | The room's planes | RANSAC + least squares on the points of each label | `layout.py` |
| 4 | Worktops the label model did not name | histogram of object heights, a level plane per peak | `layout.py` |
| 5 | Clean-up of the labels | floor specks back to floor, cabinets labelled wall to object | `layout.py` |
| 6 | Object outlines at full size | SAM 2.1 small (box and point prompts), then GrabCut | `objects.py` |
| 7 | One alpha mask per surface | first plane hit by the ray, object cut, depth gate | `coverage.py` |
| 8 | A quad and a tile-grid origin per surface | homography from the plane | `scan.py`, `geometry.py` |
| 9 | The room's light without its pattern | Marigold IID Lighting v1.1 (a diffusion model) | `intrinsic.py` |

When the room is drawn (`api/compose.py`): the walls are put in one frame held upright by
gravity (`level.py`), each alpha's long near-straight edges are redrawn straight
(`straighten.py`), the tile is sampled through the homography and lit (`render.py`), a
countertop gets its slab face (`countertop.py`, `slab_edge.py`).

The manual editor ("Fix a surface") uses SAM 2 clicks, loops with GrabCut (`lasso.py`), and
the same render.

Four neural models share one 6 GB laptop GPU. Everything else is classical computer vision.

## 3. The maths, stage by stage

Camera frame: x right, y down, z forward, millimetres. Pinhole camera, one focal length `f`,
principal point at the centre. A pixel `(x, y)` is the ray `r = ((x - cx)/f, (y - cy)/f, 1)`.

### 3.1 Depth

MoGe-2 gives a metric 3D point `X` for every pixel and its own focal length. Only every
`stride`-th point is kept, `stride = ceil(max(h, w) / 400)`: on a 1600 px photo that is one
point every 4 px. [code: `depth.py`, `STORE_SIDE = 400`]

Known error: the metric scale is 15-30 % off, and worst on a surface seen edge-on. [measured:
`docs/acceptance-countertop.md`]

### 3.2 Labels

The photo is resized to 640 px on its short side. The model's scores come out at one quarter
of that: **160 cells on the short side**. On a photo whose short side is 1200 px one cell is
7.5 px wide, at 1600 px it is 10 px. [code: `labels.py`, `INPUT_SHORT_SIDE = 640`, scores at 1/4]

For a mask-classification model the score of class `c` at a cell is
`sum over queries q of P(c | q) * sigmoid(mask_q)`. The 150 classes are folded into six codes
(other, floor, wall, ceiling, countertop, object). Folding rule "top1": each query votes only
for the code of its best class. The six score maps are upsampled bilinearly to the photo's
size and the largest wins. [code: `semantic_scores`, `folding_rule`, `upsampled_argmax`]

ADE20K has no class for a skirting or baseboard, and none for "worktop" as such (it has
"counter", "countertop", "kitchen island", "shelf", "cabinet"). [code: the model's own
`config.json`, searched for "skirt", "base", "plinth"]

### 3.3 Planes

A plane is `{X : n . X = d}` with unit normal `n`, `d > 0`.

- RANSAC: 300 hypotheses over at most 4000 sampled points; a hypothesis is three points,
  `n = (b - a) x (c - a)`; a point is an inlier when `|n . X - d|` is under 1.5 % of its
  distance from the camera. [code: `layout.py`, `RANSAC_ITERS`, `TOL_FRAC`]
- Refit: least squares by SVD (the smallest singular vector of the centred inliers). The
  inlier band then adapts to the noise: 3 x the 0.9 quantile of the relative residuals,
  between 1.5 % and 10 %. [code: `_refit`, `_refine`]
- Floor and ceiling: one plane each. Walls: sequential RANSAC, up to 4, normal within 10
  degrees of perpendicular to the floor's; two walls within 8 degrees and
  max(150 mm, 4 %) are merged. [code]
- Worktop: a level plane 600-1200 mm above the floor. [code]

### 3.4 Who owns a pixel (the seams)

Near a seam the labels are ignored and geometry decides. A plane is eligible at a pixel that
is within 24 px of its own label kind and within 24 px of the plane's own support. Among the
eligible planes the pixel goes to the one its ray hits first: depth along the ray is
`d / (n . r)`, the smallest positive wins. Where neighbours disagree the pixel is supersampled
4 x 4. So a floor-wall seam is **the image of the line where the two fitted planes meet**: a
straight, anti-aliased line. [code: `coverage.py`, `_ownership`, `SEAM_BAND_PX = 24`]

That line is as good as the two plane fits and no better. It is never checked against the
photo when the scan is made.

### 3.5 The depth gate

A pixel keeps a surface's tile only if its 3D point is on that surface's plane. Residual
`res = |n . X - d| / d`. Tolerance `tol = max(3 %, the plane's band)`. Alpha is 1 under `tol`,
0 above `1.33 x tol`, a smoothstep between. The residual is known on the 4 px grid and
interpolated bilinearly. A region that is clearly off the plane (over 3 x tol) gets its outline
snapped to the photo by GrabCut; at most 32 regions, none over 2 % of the photo. A point MoGe
could not measure (glass, a mirror, the view out of a window) counts as "not on the plane".
[code: `depth_gate`, `_snap_gate`, `_residual`, `GATE_TOL_FRAC = 0.03`]

### 3.6 The object cut

- Object outlines are redrawn at full size: SAM 2 with the region's box and a point, then
  GrabCut (3 iterations) in a band of 1.4 % of the short side (at least 10 px). SAM's own
  masks come from 256 x 256 logits. A refined outline is accepted when it overlaps the label
  by IoU 0.5 or more. [code: `objects.py`]
- A labelled object pixel may be taken off the object on colour alone only within 1.5 px of
  the outline; deeper only when its depth point is within 1.5 % of a room plane. [code:
  `FREE_REMOVE_PX`, `PLANE_TOL_FRAC`]
- The tile then stays 1 px away from every object, plus a soft pixel (Gaussian, sigma 0.7).
  A guided filter (He et al., radius 3, eps 1e-3) may narrow that ring where the photo
  clearly shows surface. Tile slivers under 3 px wide next to an object are removed. [code:
  `coverage.py`, `SAFETY_PX = 1`, `refined_object_alpha`, `remove_slivers`]

The rule behind all of it: **an unsure pixel is the object's**. A bare strip is accepted,
tile on furniture is not.

### 3.7 Straightening (when the room is drawn)

Each surface's outline is simplified with Douglas-Peucker (tolerance max(1.2 % of the short
side, 4 px)). A piece at least max(8 % of the short side, 40 px) long that does not bend one
way is a straight run. Its line is the photo's own line when LSD (line segment detector, two
scales) finds one within 4 degrees and 1.5 tolerances along 75 % of the run, placed 1 px
inside the surface; else a robust fit through the wobble. The run is redrawn anti-aliased
(4 x supersampled polygon fill). [code: `straighten.py`]

### 3.8 Perspective and texture

A surface is a quad that is the image of a real rectangle `width_mm x height_mm`. The
homography `H` maps plane millimetres to pixels: `pixel ~ H [u, v, 1]`. The render goes the
other way: each masked pixel through `H^-1` to `(u, v)`, then into a periodic texture at
`px_per_mm`. Sampling uses a mip pyramid (up to 7 levels); the blur level comes from the
minor axis of the pixel's footprint (from the Jacobian of `H^-1`) and up to 4 samples are
taken along the major axis when the axis ratio is over 1.5 (anisotropic filtering). [code:
`geometry.py`, `render.py`, `MAX_ANISO_TAPS`]

### 3.9 Light

Marigold splits the photo into albedo and shading. Only the shading `S` is kept. For a
surface: `L = log S`; lines thinner than 30 mm on the plane are removed (old grout); a
low-pass of two grout widths; then `factor = exp((L - median L) / 2.2)`, clipped to 0.3-1.6.
The tile is multiplied by the factor. A polished finish adds a mirrored copy of the photo at
strength 0.16. Final pixel: `photo * (1 - alpha) + tile * alpha`. [code: `render.py`,
`decomposed_shading_map`, `render_surface`]

### 3.10 The countertop's slab

The front edge of a worktop is a geometric seam, not a depth reading: the top's plane meets a
vertical face plane, one face per straight run of the front boundary (an L has two). The
tile's band below the seam is the product's thickness, measured per pixel from the seam line.
The profile (square, eased, bevel, bullnose) is a cross-section the ray is intersected with.
[code: `layout.py`, `slab_edge.py`, `countertop.py`]

## 4. The numbers we have

The real-room benchmark, 36 rooms corrected by hand, run 2026-12-01
(`docs/benchmark-2026-12-01.md`): [measured]

| Kind | Rooms | IoU mean | IoU median | Missed | Extra (of photo) | Outline within 3 px |
|---|---|---|---|---|---|---|
| Floor | 34 | 0.926 | 0.991 | 6.8 % | 0.10 % | 0.763 |
| Wall | 36 | 0.810 | 0.851 | 8.6 % | 5.61 % | 0.633 |
| Countertop | 12 | 0.591 | 0.863 | 39.0 % | 0.16 % | 0.552 |

Three things about these numbers that make them kinder than the truth:

- A surface the person kept from the scan is its own truth. The 16 floors nobody redrew
  score 0.995. The 18 that a person bothered to redraw score **0.865**. The second number
  is the honest one for "floors that needed work".
- IoU counts area. A band 3 px wide along a 600 px seam is 1800 px in a photo of a million:
  0.2 %. It moves IoU in the third decimal and is the first thing a customer sees. **The
  benchmark does not measure the flaws in this file.** Only the outline column comes near.
- There is no measure at all of where the floor-wall seam is, of the bare strip at a
  skirting, or of how the picture looks.

## 5. The flaws

### 5.1 The floor's edge is ragged and has holes (crop 1)

What is seen: the far edge of the floor tile under a window is a staircase of blobs, with
bare white patches of the old floor inside it.

Why:

1. **The floor's edge is straight only where it meets a fitted wall plane.** Under a glass
   door, a low window, a doorway, or any wall the scan did not fit, there is no second
   plane, so there is no seam. The edge there is the label map's edge, cut by the depth
   gate. [code: `coverage.py`, the eligibility rule]
2. **The label map's edge is a 7-10 px cell upsampled.** It cannot be sharp. [code, 3.2]
3. **The depth gate cuts in blobs.** Its residual lives on a 4 px grid and is interpolated,
   so what it removes has the grid's shape. [code, 3.5] The staircase "2-4 px wide, the
   blocks of the scan's depth grid" was seen on real rooms. [measured:
   `docs/acceptance-edges.md`]
4. **Glass gives no depth.** A point MoGe gave up on counts as "not on the plane", so floor
   beside a window can be removed for lack of evidence. [code: `_residual`]
5. **Sunlit floor looks like another material.** GrabCut decides by colour; a bright patch
   of sun on a dark floor has the colour statistics of a different object. [not traced on
   this photo]
6. **The straightener does not touch it.** It redraws only runs at least 40 px long that are
   already within 4 px of a line. A ragged edge with 20 px teeth is neither. [code, 3.7]

Share of the blame, where measured: 79 % of the floor's wrong pixels are floor the label
model itself did not call floor; 12 % are floor it named and later steps removed. [measured]

### 5.2 A bare strip between the floor and the wall (crop 2)

What is seen: the wall tile stops a few centimetres above the floor, the floor tile stops at
the floor, and the old skirting shows between them as a pale band.

### 5.3 The floor tile climbs the foot of the wall (crop 3)

What is seen: the floor's tile continues up the lowest part of the wall, in the floor's
perspective, so it looks like a slab sticking out of the wall.

5.2 and 5.3 are **the same flaw with two outcomes**. The cause is structural:

- A real wall foot is three things: floor, a skirting 60-100 mm tall and 10-20 mm proud of
  the wall, and wall. It has two lines in the photo. In many homes the skirting is cut from
  the floor's own tile.
- Our room is two planes and one line. No stage knows a skirting exists. [code: the word
  appears in the pipeline only in comments]

Each stage then makes its own unrelated choice about that strip:

| Stage | What it does with a skirting | Mark |
|---|---|---|
| Label model | No class for it. It calls it wall or floor, by its look. A skirting of the floor's tile is likely called floor. | [code] for the missing class, [not traced] for the choice |
| Plane seam | The true floor-wall line is hidden behind the skirting. The fitted line lands somewhere in the strip. | [code] |
| Depth gate, floor | Tolerance is 3 % of the camera's height above the floor: about 42 mm at 1.4 m, zero only above 56 mm. The lowest 4-5 cm of anything standing on the floor passes as floor. | [code], distances illustrative |
| Depth gate, wall | 3 % of the wall's distance: 90 mm at 3 m. A skirting 15 mm proud is "on the wall". | [code], distances illustrative |
| Gate conflict | A pixel labelled floor whose point fails the floor's gate, where the wall is not eligible, belongs to nobody: bare. | [code] |
| Straightener | Snaps an edge to the nearest long photo line. A skirting offers two (its top, its bottom). Which one wins is chance. | [code] for the rule, [not traced] for the effect |

So in one room the strip ends up bare (5.2) and in the next it gets the floor's tile (5.3).
Which stage decided it on your two photos has not been traced; it needs the room ids.

How far a small plane error moves the seam (my arithmetic, focal 1000 px, camera 1.4 m up,
wall 3 m away): the floor line sits `f * h / Z = 467 px` below the horizon. Put the wall 1 %
too far (30 mm): 462 px. Put the floor 1 % too low (14 mm): 471 px. **A 1 % error in either
plane is a 5 px error in the seam.** The plane fit's own inlier band is 1.5 %. Monocular
depth also rounds the crease where two surfaces meet. So a seam several pixels off is what
the method gives, not an accident. (The 15-30 % scale error does not move the seam: it
scales both planes alike.)

Nobody has decided what the product should do with a skirting: tile it with the wall, tile
it as a skirting of the floor's tile (upright, in the wall's perspective), or leave it. That
decision is missing, and no code can be right without it.

### 5.4 The edges are not sharp or clean anywhere an object stands

What is seen: a rim of old surface around taps, pipes, buckets and furniture; with a dark or
a white tile it reads as a halo. Outlines wobble.

Why:

1. **The rule "an unsure pixel is the object's" costs a rim by design.** 1 px safety ring
   plus a soft pixel, around an outline that is itself 1-2 px off. [code, 3.6]
2. **SAM's masks are 256 x 256 logits.** Right object, edge off by a pixel or two, corners
   rounded. [code: `objects.py` docstring]
3. **GrabCut is a colour model.** It cannot tell a label's halo from an object that has the
   floor's own colour (a table leg on a wooden floor). So a pixel may only be taken off an
   object within 1.5 px, and the rim stays. [code]
4. **Chrome and mirrors carry no colour of their own.** They show the room. The photo's
   colour proves nothing there. [measured: the shower in `d26d3ac523a645e6`]

**The floor of this method is a rim of about 1.5-2.5 px.** [measured: `docs/acceptance-edges.md`]
That is the written conclusion of the work, not an estimate.

### 5.5 The countertop

The cluster with the most flaws.

| # | Flaw | State | Mark |
|---|---|---|---|
| 1 | **Not found at all** in 4 of 12 kitchens, half found in 1. The missed ones are bare concrete or stone slabs in kitchens under construction. The label model does not call them a counter, and the height-histogram search does not find them either. 94 % of the countertop's wrong pixels are already wrong in the label model's output. | open | [measured] |
| 2 | **Its size is a guess.** The depth is worst on a surface seen edge-on, which a worktop always is. A real 900 mm worktop came out at 925 mm in one photo and 664 mm in another. The band's height came out 11.9-35.2 mm for a 20 mm slab. | open; the customer's one measurement corrects it | [measured] |
| 3 | **End caps are not drawn.** They need the worktop's depth at its end, which nothing measures. A worktop with an open end shows a slab with no side. | open | [measured: `docs/acceptance-countertop.md`] |
| 4 | **A thin slab on a thick old edge.** The photo cannot show what is under its own edge. A slab thinner than the old edge sits on it, with the old edge below, shadowed. | by design, looks wrong | [code] |
| 5 | **A window sill or a big table at counter height** is geometrically a worktop. Guards by size and shape only. | not proven | [measured: old overview] |
| 6 | **A small worktop is skipped** (under 8000 px or 1.2 % of the photo). | accepted | [code] |
| 7 | **The old pattern shows through the light.** On a rough concrete worktop 42 % of the high frequencies near the camera came from the lighting, not from the tile. | open | [measured: `docs/e1-sharpness.md`] |
| 8 | **The slab photo is too small.** A 625 x 350 px photo of a 625 x 350 mm slab is magnified 1.8-3 x on the surface. No renderer can add detail that is not there. | open; needs bigger seller photos | [measured] |
| 9 | **The front edge is a few mm off.** The seam is taken from the surface's own boundary because the depth cannot place it. | accepted | [measured] |
| 10 | **The worktop search was tuned on two kitchens.** Every threshold in it (8000 px, 1.2 %, 50 % flat, 600 x 250 mm) was set on two rooms. On 12 it fails 4. | open | [code] + [measured] |

The countertop's median IoU (0.863) hides this. Read it as "7 work, 5 do not".

### 5.6 Walls the customer does not want, and walls dropped

- 53 % of the wall's wrong pixels are real wall the customer left out or deleted: the wall
  outside a doorway, a pillar in front of the room, the wall behind open shelves or under a
  worktop. The scan cannot know which walls are wanted. [measured]
- 31 % are wall the label model named and a later step removed (example: the lower half of a
  wall with a boxed-in pipe, 40 % of the wall gone). That is our own code throwing away a
  right answer. [measured]
- 15 % are wall the label model never named. [measured]
- Each surface is one flat plane. A curved wall, a niche or a chamfer is not modelled. [code]

### 5.7 Smaller flaws of the render

- Shading is an estimate: a hard cast shadow comes out at about 0.74 of the lit brightness;
  light above 1.6 x is clipped, so a sunlit patch is too dull. [measured: old overview; code]
- The reflection only mirrors what stands on the far edge of the surface. [measured: old overview]
- The far end of a surface is dimmer, so the tile has less contrast there. That is right
  physically and still reads as "soft". [measured: `docs/e1-sharpness.md`]

## 6. What was tried, and what failed

| When | What was tried | Result |
|---|---|---|
| 2026-11-14 | Folding the label classes by summing them | A kitchen counter was never recognised (the object bucket of ~130 classes always won). Replaced by "top1". Worked. |
| 2026-11-14 | Two other label models for the concrete worktop (Mask2Former, SegFormer) | Neither found it (1995 px and 386 px). The written conclusion: another model of the same kind would not fix it. |
| 2026-11-14 | Promoting "cabinet" pixels at counter height to worktop (`MARBLE_PROMOTE_COUNTERS`) | **Failed.** Where the model found no counter there was no height to promote at; where it did, the promoted band was the window sill. Off by default. |
| 2026-11-14 | Finding worktops by a histogram of object heights | Worked on the two kitchens it was built on. On the 36-room benchmark 4 of 12 kitchens still have no countertop. |
| 2026-11-14 | One front-face plane for a whole worktop | **Failed.** The band was 137 mm instead of 30 mm and hung over. Replaced by one face per arm. Worked. |
| 2026-11-14 | Fixing the worktop's staircase edge with the straightener | **Failed.** The photo's nearest lines were the shelf edges 40 px below, and the "never tile more of an object" guard undid it. Replaced by the geometric seam. Worked for straightness (0.3 px). |
| 2026-11-15 | Softness of the countertop: less gloss, low-frequency shading | **Not the cause** (1-2 % and no gain). The mip choice was. The anisotropic sampler fixed it. |
| 2026-11-29 | Releasing an object's label halo when the photo shows a colour step (three variants) | **Parked.** Every variant cut into a camouflaged table leg (22-155 px lost against a bound of 10). On the real fixture it released 17-19 % of the blocked pixels and lowered the halo by 5 %. |
| 2026-11-29 | Dropping the 1 px safety ring where the photo backs the outline | **Not landed.** Untiled rim down 31 % on five rooms, but it broke all eight camouflage runs: 50 % tile on a real object's pixel. |
| 2026-11-30 | Hiding the rim instead: re-toning it to the tile's colour (`MARBLE_BAND`) | **Failed its own bound.** Target: old surface left under 0.1. Result: 0.13-0.31 in every room. It added new defects in all five rooms (white fringes on objects, a clean wall edge turned into a staircase). Off by default. |
| 2026-11-30 | Four follow-ups to the re-tone (only pixels that look like the old surface; skip straightened stretches; only objects that differ from the surface; only thin fixtures) | **None landed.** Each fixed one room and broke another. |
| - | Fine-tuning the label model on our own corrections | **Never run.** The script exists (`scripts/finetune_labeler.py`), the data is being logged, the benchmark to judge it exists. No result is recorded anywhere. |
| - | Any handling of the skirting | **Never attempted.** |
| - | Snapping the floor-wall seam to the photo's own line when the scan is made | **Never attempted.** It was written down as an open question on 2026-11-14 and left. |

The pattern in this table is the real finding. Every edge fix was a new rule over the same
evidence, each rule was tuned on 2-5 rooms, and each one traded one defect for another.

## 7. The root causes

Five limits explain almost everything above.

1. **Resolution of the evidence.** Labels: one cell per 7-10 px. Depth: one point per 4 px.
   SAM: 256 px logits. Nothing in the scan sees the photo at full resolution except GrabCut
   and the guided filter, and those see only colour.
2. **Tolerance of the depth.** A 3 % gate is 42 mm on the floor and 90 mm on a wall 3 m
   away. Skirtings, slab thicknesses, a cabinet's foot, a tile's lip are all smaller than
   that. Monocular depth cannot resolve the things that make an edge.
3. **A room model that is too poor.** Planes and objects. No skirting, no door or window
   opening as a thing, no "wall outside the room", no end of a worktop.
4. **One-sided safety.** "An unsure pixel is the object's" guarantees a bare rim. It was the
   right rule against tile on furniture and it is the direct cause of the halo.
5. **A label vocabulary that is not ours.** ADE20K was not labelled for tiling. A bare
   concrete slab is not a "counter" to it, a skirting is nothing, a pillar is a wall.

And one about how we work:

6. **We tune on a handful of rooms and cannot measure what the customer sees.** Until the
   benchmark of 2026-12-01 there were 10 rooms; the worktop thresholds were set on 2
   kitchens and the edge plans were judged on 5 rooms. The benchmark still has no number for
   the seam, the skirting strip or the rim.

## 8. Dead end or not, flaw by flaw

| Flaw | With the current approach | What has not been tried |
|---|---|---|
| Rim around objects (5.4) | **Dead end.** Measured floor of 1.5-2.5 px; three plans confirmed it. | A matting or boundary-refinement model at full resolution; SAM's own confidence at the outline; working on a larger photo. |
| Ragged floor edge (5.1) | **Near its ceiling.** More rules will trade defects. | The same as above, plus fine-tuning the label model so the edge starts closer. |
| Skirting gap and climbing floor (5.2, 5.3) | **Not started.** It is unsolved because it was never modelled, not because it is hard. | A product decision first. Then: detect the two lines (line detection is already in the app), or a third label class from fine-tuning, or a layout model that outputs the wall-floor line. |
| Seam a few px off | **Limit of plane fitting on monocular depth.** | Snapping the seam to the photo's line; a layout-estimation model; vanishing-point constraints (the app already estimates them and does not use them for the seam). |
| Countertop not found (5.5 #1) | **Dead end for rules.** Two rule sets failed on real kitchens. | Fine-tuning on our fixes. This is the single clearest case for it: 94 % of the error is the label. |
| Countertop size and end caps | **Dead end from one photo's depth.** | The customer's measurement (exists); a second photo; a learned prior on worktop height (they are nearly all 850-950 mm). |
| Unwanted walls (5.6) | **Not a vision problem.** | A product rule: which walls are offered by default, and one tap to drop one. |

Plainly: **the product is not at a dead end, the edge pipeline is.** The scan finds the
right surfaces most of the time. What it cannot do is finish them, and no amount of the work
we have been doing will change that.

## 9. Words to search with

These are the research names for our problems. **This list is from memory and was not
checked against the literature on 2026-12-02.** Treat the method names as leads to verify,
not as recommendations.

| Our flaw | The field's name for it | Leads |
|---|---|---|
| Ragged edges, rim around objects | segmentation boundary refinement; image matting; trimap-free matting; dichotomous image segmentation | CascadePSP, SegRefiner, PointRend, HQ-SAM, ViTMatte, Matting Anything, BiRefNet |
| Floor-wall line, skirting | single-image indoor room layout estimation; wall-floor boundary detection; Manhattan-world layout; wireframe parsing | LSUN room layout benchmark, RoomNet, learned line detectors (HAWP, DeepLSD) |
| Planes from one photo | piecewise planar reconstruction; plane instance segmentation | PlaneRCNN, PlaneRecTR |
| Depth that blurs creases and edges | monocular metric depth with sharp boundaries | Depth Pro, Depth Anything V2, Metric3D v2 |
| Labels that are not ours | open-vocabulary segmentation ("baseboard", "skirting board", "countertop slab"); domain fine-tuning of universal segmentation | Grounded-SAM, OpenSeeD, fine-tuning OneFormer or Mask2Former |
| Old pattern in the light | intrinsic image decomposition; material replacement; relighting | Marigold IID (in use), Intrinsic Image Diffusion, RGB-X |
| The whole product | virtual flooring; floor and wall material replacement in a single image; AR surface visualisation | search these phrases with "single image" |
| Objects in front of surfaces | amodal segmentation; occlusion boundary detection | - |

The question to put to any paper: **does it give an edge to within 1 px at the photo's full
resolution, and does it run in 6 GB next to three other models?** Most of our failures are
that question.

## 10. What would settle the open points

Nothing below has been done. Each is a measurement, not a fix.

1. Trace crops 2 and 3: for each room, which stage put the skirting where it ended up (the
   label, the seam, the gate or the straightener). Needs the two room ids.
2. Add a seam measure to the benchmark: the distance, in px, between the scan's floor-wall
   line and the true one, per wall.
3. Add a rim measure to the benchmark (the edge acceptance script already computes one on
   five rooms).
4. Fine-tune the label model on part of the corrected rooms and judge it on the rest. The
   36 rooms cannot be both the training set and the judge.
5. Count how many of the 36 rooms have a skirting, and what the label model calls it.
