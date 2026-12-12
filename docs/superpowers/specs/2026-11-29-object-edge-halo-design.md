# The halo around objects: findings and design

Date: 2026-11-29. Source: the customer's render of room `d26d3ac523a645e6` (a shower arm on a
wall retiled in black granite, a beige rim of the old wall all round it), the red-team pass on
"matting the fringe is the real fix", and four read-only traces of that room and of the tests'
own scenes.

## What is wrong

Around an object the old surface shows through as a rim 2-3 px wide. Against a tile of another
colour that reads as a dirty halo. On the shower (a pipe about 11 px thick in a 960 x 1280 photo)
the untiled cut is about 17 px thick.

## What was measured

All on the shower, in the crop 320 x 200 at (60, 60) of room `d26d3ac523a645e6`.

| What | Number |
|---|---|
| The label model's own blob (`classes.png`, class 145) | 4,668 px |
| OBJECT in the saved scan (`labels.png`) | 4,471 px |
| Untiled around it (wall alphas below 0.5) | 5,284 px |
| What SAM 2 + the GrabCut snap proposed as the object | 3,906 px |
| Pixels the proposal wanted off the label | 1,033 px |
| ... taken off (free 1.5 px ring 418, depth-proven 51, edge steps +47) | 489 px |
| ... **blocked by the removal gate** (up to 7 px deep) | **544 px** |
| Label pixels whose four depth points are on a plane | 400 of 4,668 |
| Ring 1 around the saved OBJECT | 754 px, 92 of them "clearly surface" |
| **Untiled weight outside the saved OBJECT, within 4 px** | **815 px-equivalents** (ring 1: 708) |

The rim is therefore two things: about 40 % is a tighter outline the scan already had and refused
(544 px), about 60 % is the safety ring drawn on purpose around every outline (815 px-equivalents).

The trace rebuilt the labels before refinement from `classes.png`; run through the SAM path it
agrees with the saved scan on 99.6 % of the crop, so the server used that path.

### Why the gate refused

`objects.refine_objects` takes a labelled pixel off an object only within `FREE_REMOVE_PX` (1.5)
of the label's outline, or deeper where the depth points prove surface, or one grid stride on from
there if no kept object pixel nearby looks like it (`_edge_steps`, `EDGE_CONTRAST` 15). A pipe 11 px
wide on a 4 px depth grid has almost no point of its own, and chrome reflects the wall, so a wall
pixel always "looks like" some object pixel nearby. Both proofs fail.

Reproduced on the tests' own scene (`Scene(obj=BOX)` / `LEG`), the object painted mirror-like
(every third column shows the surface behind it, the rest 60 levels darker), the label 3 px fat,
the refiner handing back the true outline:

| Scene | Halo | Left after today's refinement | Same with a plain object |
|---|---|---|---|
| Box | 2,250 px | 830 px (37 %) | 0 |
| Leg, 11 px wide | 952 px | 405 px (43 %) | 0 |
| Leg, label 6 px fat | 1,960 px | 1,960 px (100 %) | 1,960 px (100 %) |

The last row is a second cause: a thin object under a fat label has an IoU with its true outline
below `MIN_IOU` (0.5), so the true outline is rejected whole and the label is kept and grown.

### What tells a halo from an object that looks like the surface

"Step contrast" of an outline: the Lab distance between the mean colour inside it and outside it,
within 4 px, the outline's own pixel ring left out on both sides (so a thin line - a grout joint, a
moulding - is not a step).

| Outline | Median | At least 15 |
|---|---|---|
| Shower, proposed outline where it left the label | 23.2 | 80 % |
| Other objects of the same room, same | 38.8-67.1 | 90-100 % |
| Plain box, coarse labels, GrabCut's proposal where it moved | 76.3 | 100 % |
| Camouflaged box (the floor's texture), a model mask 4 px short | 0.8 | 3 % |
| Camouflaged box, GrabCut's proposal where it moved | 4.2-4.4 | 10-18 % |
| Camouflaged leg, GrabCut's proposal where it moved | 29.7-32.9 | 82-86 % |

The camouflaged leg shows that step contrast alone is not enough: most of that leg stands before
the wall, where the floor's texture is a real step. What it lacks is the second sign of a halo: the
pixels to be taken off look like the surface just outside the label. Of the shower's 544 blocked
pixels, 494 lie behind an outline stretch the photo supports; 320 of those are within 16 Lab of
the surface outside the label, 445 within 24. (Those two counts were taken with a contrast that
includes the outline's own pixels; expect the same order with step contrast, not the same numbers.)

## Objective

Tile runs up to the photo's real edge of an object wherever the photo shows that edge clearly, and
nowhere else does anything change. Measured on real rooms, not on one crop.

Acceptance, on room `d26d3ac523a645e6`'s shower and across the benchmark rooms:

- blocked pixels and untiled weight around the shower each fall to half the baseline or less;
- no object pixel of the saved scan gets tile (alpha on OBJECT stays 0);
- `scripts/benchmark.py --compare` shows no room and no kind worse than before;
- the camouflage tests (`test_floor_textured_*`, `test_leg_narrower_*`) pass unchanged.

## Design

One shared measure, three rules that use it or stand beside it.

1. **The measure** (`pipeline/edges.py`): `step_contrast` and `supported_outline` - the outline
   pixels that lie on a photo step, by majority along the outline.
2. **Release by the photo's edge** (`objects.refine_objects`): a pixel the refiner wants off and
   the gate blocks is released when the proposed outline behind it is supported *and* the pixel
   looks like the surface just outside the label. Never on a part narrower than the depth grid.
3. **A thin object's outline is not rejected for being thin** (`objects._agrees`): a proposal that
   lies inside the label and keeps a fair share of it agrees with the label, whatever the IoU.
4. **A trusted outline has no safety ring** (`coverage.refined_object_alpha`): next to a supported
   stretch of the outline the cut is the photo-guided coverage of the first ring, capped at one
   half, and nothing beyond it. Elsewhere the ring stays. Hand-made surfaces are cut by the same
   function (`coverage.object_cut`), not by the plain margin.

`MARBLE_EDGE_TRUST=off` turns rules 2 and 4 off (today's behaviour), read per call.

## Not in this work

- **Fringe decontamination** (the old wall's colour inside the one mixed pixel on the outline).
  With a correct coverage the error left is `c(1-c)(F-W)`, a quarter of the contrast at most, in
  one pixel. It needs the render path and new reference images. Decide after measuring this work.
- **A larger working copy of the photo.** The upload is 960 x 1280; twice that halves every edge
  error, but it touches the browser's shrink, four models' share of a 6 GB card and every cache. Its
  own plan.
- **A countertop face's cut** (`countertop.py`): it keeps the plain margin.
- **Scanning the stored rooms again.** `rescan_rooms.py --run` rewrites the customer-facing scans;
  it is run on the owner's word, not as a step here.

## Risks

- The constants (15 Lab, 4 px, 60 % majority, 20 Lab surface-like, one-half ring) come from one real
  fixture and four synthetic scenes. The real-room acceptance is where they are judged; if it fails
  the work stops and reports, it does not tune until the number passes.
- A piece of furniture the colour of the floor with a true step parallel to its edge within the
  band (a plinth set back, in another shade) can lose that strip. The depth veto does not reach
  below one grid stride; the camouflage tests bound it, they do not exclude it.
- Chrome still reflects the old wall. A clean edge does not change the reflection.
