# The rim around objects: what the numbers say

Date: 2026-11-29 · the acceptance of the object-edge-halo plan. The scan leaves a rim of
old surface around objects: pixels that are neither tiled nor object. `scripts/edge_acceptance.py`
scans real rooms again in memory (nothing is written under `storage/`) and, per refined object,
reports what the refinement did (the trace of `objects.refine_objects`) and what is left untiled
beside it. `untiled_weight` is the sum of 1 - (the alphas of every surface but the ceiling) over the
pixels within 4 px outside the object's final pixels that are labelled floor, wall or countertop;
`halo` is `blocked_px + untiled_weight`. Both come from the scan's result, so they do not depend on
how the cut is made. The pictures (`<room>-<index>.png`, green = the label model's outline before the
scan's own relabelling, red = the final one) are the human check.

Reproduce with:

```bash
cd backend
.venv/Scripts/python scripts/edge_acceptance.py --rooms d26d3ac523a645e6 5b7e4710efc6424c 6f51c4ccafe0482c f5b8f0d19a02474e 385d5ceff95e4dfa --out storage/diag/edges-before --json storage/diag/edges-before.json
.venv/Scripts/python scripts/benchmark.py --run
```

## Before

Taken before any change to the cut (the trace only). The benchmark's report is
`backend/storage/benchmark/results/20261129-231603.json` (10 rooms: floor iou 0.945, wall iou 0.753,
countertop iou 0.962, tile on object 15.22 % of the non-surface pixels). The acceptance run's own
files are `backend/storage/diag/edges-before.json` and `edges-before.txt`.

Totals per room (every refined object of the room; `released_px` is 0 until the cut learns to release):

| Room | objects | label_px | cut_px | dropped_px | blocked_px | untiled_weight | halo |
|---|---|---|---|---|---|---|---|
| d26d3ac523a645e6 | 6 | 163415 | 4714 | 2812 | 1902 | 6265.4 | 8167.4 |
| 5b7e4710efc6424c | 4 | 73067 | 2425 | 561 | 1864 | 4296.9 | 6160.9 |
| 6f51c4ccafe0482c | 4 | 221886 | 6709 | 1488 | 5221 | 4017.1 | 9238.1 |
| f5b8f0d19a02474e | 6 | 222429 | 1105 | 601 | 504 | 5061.3 | 5565.3 |
| 385d5ceff95e4dfa | 2 | 17937 | 0 | 0 | 0 | 1725.4 | 1725.4 |

The shower of `d26d3ac523a645e6` (object 2, the region whose box covers x 89-350, y 74-244):

| label_px | proposed_px | cut_px | dropped_px | released_px | blocked_px | added_px | untiled_weight | halo |
|---|---|---|---|---|---|---|---|---|
| 4726 | 3878 | 1098 | 485 | 0 | 613 | 250 | 932.7 | 1545.7 |

The earlier hand trace, which rebuilt its labels from `classes.png`, gave about 540 blocked and 800
untiled for the shower; this run uses the label model's own output and measures 613 and 933.

## A release rule that was tried and parked

A third proof was tried for taking a label's halo off an object. A blocked pixel was released when
the proposed outline behind it lies on the photo's own step and the pixel looks like the surface
just outside the label. Two variants followed: "round 2" adds that the pixel does not look like the
object the proposal keeps; "R3" also requires the pixel to lie between the label's outline and the
proposal, and compares its own colour instead of a 3 x 3 mean. On room d26d3ac523a645e6:

The shower (roi 89, 74, 350, 244; cut 1098, added 250 in every run):

| run | dropped | released | blocked | untiled weight | halo |
|---|---|---|---|---|---|
| baseline | 485 | 0 | 613 | 932.7 | 1545.7 |
| round 2 rule | 588 | 103 | 510 | 958.5 | 1468.5 |
| R3 | 603 | 118 | 495 | 996.4 | 1491.4 |

The room (all six refined objects):

| run | dropped | released | blocked | untiled weight | halo |
|---|---|---|---|---|---|
| baseline | 2812 | 0 | 1902 | 6265.4 | 8167.4 |
| round 2 rule | 3730 | 918 | 984 | 6459.4 | 7443.4 |
| R3 | 3513 | 701 | 1201 | 6487.6 | 7688.6 |

Every variant broke the camouflaged-leg safety test
(`test_floor_textured_leg_with_exact_labels_is_kept`: 155 / 138 px of the leg's body lost with the
first form, 30 / 24 with round 2, 22 / 21 with R3, against a bound of 10). On the real fixture it
released only 17-19 % of the blocked pixels, and the halo fell by 5 % at best. The rule is parked;
`test_a_mirror_like_fixture_loses_its_label_halo` pins the gap as an expected failure.

## Dropping the safety ring where the photo shows a step: measured, not landed

The rule: next to a stretch of an object's outline that `edges.supported_outline` marks, the cut is
the photo-guided value of the first ring capped at one half, and nothing beyond it. Measured with
that rule in the working tree (shadow branch `task5-ring-wip`, commit f5f6b78), not committed to the
main line.

| | untiled weight before | with the rule | halo before | with the rule |
|---|---|---|---|---|
| The shower (`d26d3ac523a645e6` #2) | 932.7 | 660.6 (-29 %) | 1545.7 | 1273.6 |
| `d26d3ac523a645e6` | 6265.4 | 4572.7 | 8167.4 | 6474.7 |
| `5b7e4710efc6424c` | 4296.9 | 3384.4 | 6160.9 | 5248.4 |
| `6f51c4ccafe0482c` | 4017.1 | 2240.3 | 9238.1 | 7461.3 |
| `f5b8f0d19a02474e` | 5061.3 | 3245.3 | 5565.3 | 3749.3 |
| `385d5ceff95e4dfa` | 1725.4 | 1392.1 | 1725.4 | 1392.1 |
| All five rooms | 21366.1 | 14834.8 (-31 %) | 30857.1 | 24325.8 (-21 %) |

On the tests' plain object the untiled weight in the 2 px ring falls from 657.7 to 194.8 (-70 %).

It is not landed because it breaks all eight runs of the three camouflage tests. The object
refinement takes a camouflaged object's outer pixel off on colour alone (the free ring of
`FREE_REMOVE_PX`); the safety ring exists to cover exactly that pixel again. With the ring gone the
pixel gets 50 % tile, on the real object. The measure cannot tell: the true edge is one pixel outside
the refined outline and still within its reach, so 60-89 % of those outlines read as supported, and
the photo-guided value on the lost pixels goes down to 0.28.

So the free ring (`objects.py`) and the safety ring (`coverage.py`) are one mechanism in two halves.
Within the rule "no tile on a pixel of a camouflaged object", with the photo's colour and a depth
grid of 4 px as the only evidence, a rim of about 1.5-2.5 px is the floor. Getting under it needs
one of: that rule relaxed (the owner's decision), a photo worked on at a higher resolution, or
another kind of evidence (SAM's own confidence at the outline, a matting model).

## The rim re-toned in the room view

Date: 2026-11-30 · the acceptance of the doubt-band re-tone plan (`pipeline/band.py`, the last step of
`main.compose`, switch `MARBLE_BAND`). Where the section above is about the scan's own rim, this is
about what the customer sees: the pixels the scan left between the tile and an object keep the old
photo's colour, and a dark tile makes them a pale halo. `band.retone` lays them on the tile's tone.

    cd backend
    .venv/Scripts/python scripts/band_acceptance.py --marble c6c89cd0c462445f --floor-marble 621402b56c564df5 \
        --rooms d26d3ac523a645e6 5b7e4710efc6424c 6f51c4ccafe0482c f5b8f0d19a02474e 385d5ceff95e4dfa \
        --out storage/diag/band

It composes every room through `main.compose` itself (the stored scan, shading and geometry; no model),
twice, `MARBLE_BAND=off` and on, with one layer for all the walls and one for the floor, and deletes the
two renders it makes (`storage/renders` held 515 files before the run and 515 after it and after the
whole suite). Products: wall `c6c89cd0c462445f` "wall1" (a near white tile, mean 236 / 235 / 235 BGR) and
floor `621402b56c564df5` "white floor" (mean 215 / 230 / 242). The rooms' own walls are 60-134 and their
floors 36-82, so the tile is far lighter than what it replaces: the old rim is dark against it, the case
the pass is for. No dark wall product was run (`4f671c3c2229421d` "wall2", mean 66, is the tone of
`6f51c4ccafe0482c`'s own walls and would show little).

**Old surface left in the ring** = the mean over the ring (`band.doubt_band`) of
clip(|image - new| / max(|old - new|, 8), 0, 1) with `old` and `new` the local means of the photo and of
the band-on render over the surely tiled pixels (the pass's short reach, the wide one where little
tile is near). The ring is rebuilt by the script from the stored surface alphas, so it differs from the
pass's own where `compose` moved an outline (the straightener, `level.join_walls`, `level.corner_seams`).
1 is the old photo, 0 is the tile.

| Room | Ring (px) | Old surface left, off | on |
|---|---|---|---|
| `d26d3ac523a645e6` | 10692 | 0.561 | 0.305 |
| `5b7e4710efc6424c` | 2411 | 0.608 | 0.191 |
| `6f51c4ccafe0482c` | 2370 | 0.588 | 0.130 |
| `f5b8f0d19a02474e` | 7758 | 0.643 | 0.201 |
| `385d5ceff95e4dfa` | 1188 | 0.794 | 0.297 |

The plan's pass line was "above 0.5 off, under 0.1 on". Off is above 0.5 in every room. **On is under
0.1 in none**: 0.13 at best (`6f51c4ccafe0482c`), 0.31 at worst. Not tuned: nothing was changed to get
there. Three reasons are plausible and not verified: the pass keeps each pixel's own detail
(`(photo - old) * gain`) by design, and the number counts that detail as old surface; where the old
tone is already close to the tile's the denominator is the 8-level floor, so JPEG noise alone scores
0.1-0.2; and the ring measured is rebuilt from the stored alphas, not the one `compose` used after it
moved the outlines. The number guards regressions; the crops are the acceptance.

### What the crops show

Every `<room>-<n>-off.png` was opened beside its `-on.png` (4x, the pieces of the ring, biggest first).

**`d26d3ac523a645e6`** (8 crops). *Rim gone:* the shower arm the owner complained about (crop 3) lost
its brown halo at the flange and along the arm, and the wall plate and arm now sit on the white wall;
the mixer plate (5), the spout (6) and the pail's tap on the counter (4) likewise. The soap box (7) is
unchanged (its ring is a few pixels). *Defects:* (1) on the bucket and the pail (crop 1) the object's own
outer pixels take the white tile's tone: a pale green or white fringe along the buckets' rims and left
edges, a bright line on a coloured object; the same pale-blue fringe along the right side of the niche
(2) and the pail (4), and along the spout's underside (6) and the plate's flange (5). (2) in crop 1
(upper right) and crop 4 a patch of the old brown board beside the pail stays, with a stair-stepped
edge; in crop 2 three small beige blocks on the niche's left edge stay. (3) the wooden peg (8) gets a
whitish edge and looks thinner, the design's "plate looks thinner" cost.

**`5b7e4710efc6424c`** (5 crops). *Rim gone:* the dark line around the squat pan (1) and around the
pipe (2) is gone and the white floor reaches the object. *Defects:* the pan's edges (1) get a bright,
ragged fringe with white specks over the pan's right edge, and the pipe (2) loses 3-5 px of its dark
side to white, which makes its outline ragged and the pipe thinner. Where the dark mat meets the white
wall and floor (3, 4, 5) the pass leaves a small white, pixelated notch or spike in the mat's edge, a
few px across at 4x: a patch of tile tone on an object.

**`6f51c4ccafe0482c`** (5 crops). *Rim gone:* the old rim around the window opening (1) and the grey post (2).
*Defects:* the dark seam line between two walls (3, 4, 5) is broken into a faint dotted line instead of
a continuous dark one: it is a real corner shadow line, so a person may read it as a seam that went
missing; the window opening (1) gets a bright white line along its top, bottom and left edges where the old photo had a thin
dark line, and its right edge keeps a dark stepped block; the grey post (2) gets a ragged, speckled
light halo (the old rim is gone but the object's outline is now noisy).

**`f5b8f0d19a02474e`** (8 crops). *Rim gone:* the pale cream rim around the stool / pot (3) and the
dark post (4), the pale strip at the window frame's right edge (2) and along the wall bolt (6). *Defects:*
the concrete block (1, 5, 8): with the band off its edges are clean and straight; with it on they are a
ragged mix of white and dark smears along the right side, the top and the bottom-left diagonal, with a
speckled bluish fringe where the old floor met the dark block;
the pot (3) gets a hairy dark fringe at its foot and a white one at its top; the window frame's top
(7) gets a serrated white strip lying on the frame's inner edge, tile tone on an object: the clearest
defect of this room. The window frame (2) loses its rim at the right but gets a white notch at its
bottom right corner.

**`385d5ceff95e4dfa`** (3 crops). *Rim gone:* the shower pipe (3) is clean, the bolt on its elbow
is faded but the old halo is gone. *Defects:* along the diagonal edge of the dark wall (1) the pass
draws a stair-stepped serration of white and grey blocks about 2-4 px wide (the blocks of the scan's
depth grid), the most visible defect of the five rooms; a white blob at the foot of the corner (1) and at
the end of the skirting line (2). No grout joint broke in any room: the lines that run behind thin objects
(the shower arm, the pipe) are interrupted for the band's width only, as the design says.

### Against the design's costs

Confirmed: the object's outer 3 px take the tile's tone (the white fringes on coloured and dark objects
in every room); the tile under the band is a smooth stand-in (no joint continues through the band; on
a plain white tile it is hardly seen); a patch of old surface deeper than 3 px stays (the board beside
the pail in `d26d3ac523a645e6`, the beige blocks on its niche). Not in the design: the white fringe is
the *tile's* tone, not an edge that fades to the object's own, so a dark or coloured object against a
white tile gets a bright line; and where the scan's own outline is a staircase (the depth grid) the pass
makes the staircase visible (`385d5ceff95e4dfa`). `INSIDE_PX` (3.0) is the number to look at first, on
these pictures: lower keeps object edges and leaves more of the rim; the owner decides. A dark tile
against light walls was not run.

### Why it is off by default

The band lands off (`MARBLE_BAND=on` turns it on). On real rooms it removes the old-surface rim around
fixtures, but it adds edge defects in every room (the notes above: tile-tone fringes on the buckets in
`d26d3ac523a645e6`, white notches in the mat's edge in `5b7e4710efc6424c`, a bright white line along the
window where the photo had a thin dark one in `6f51c4ccafe0482c`), worst in two:

- `385d5ceff95e4dfa`, crop 1 (`385d5ceff95e4dfa-1-on.png`): a clean, straight wall edge becomes serrated.
- `f5b8f0d19a02474e` (crops 1, 5 and 8): the concrete block. With the band off its edges are clean and
  straight; with it on they are ragged and white.

The cause: where the scan had already ended the tile on a clean line (a seam, the depth gate, the
straightener), the band paints up to the label map's outline, and the label map is off by several pixels
and ragged. So a clean edge is replaced by the label map's rough one.

The plan's bound (old surface left under 0.1 with the band on) was met in no room (table above: 0.13 at
best).

Tried after the run, none of them landed:

- re-toning only the pixels that look like the old surface;
- leaving out the stretches the straightener moved (the serration goes, the rim on the shower arm comes back);
- only around objects that differ from the old surface (`385d5ceff95e4dfa` clean, `f5b8f0d19a02474e` not);
- only around thin fixtures (no edge damaged, but with a white tile a fixture gets a ragged tile-coloured
  outline in place of the rim).

What limits the edge is the outline itself; the next step is a sharper outline at the object's boundary,
not another way of hiding it.
