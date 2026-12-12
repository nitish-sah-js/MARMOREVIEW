# The straight-edge probe: where the wobbly edges are, and what causes them

Date: 2026-12-06 · Plan stage 5.3b (`docs/research-upgrade-plan.md`) · **read-only, nothing
built.** Script: `backend/scripts/edge_probe.py`; every number is in
`backend/storage/diag/edge-probe/edge-probe.json`, with two overlay images per room beside it.

Marks: **[measured]** a number from today's app, scanned in memory on the 24 rooms of the
benchmark's tuning half. **[read]** read from the code. **[judgement]** my reasoning.

## In one screen

The question: where the tile's edge still wobbles in the room view, how much of that could
stage 5.3b straighten? The stage may only straighten an edge where another surface the scan
found, or an opening, is on the other side.

**About one wobbly pixel in nine is of that kind. The plan's line is one in three.** [measured]
The other eight lie beside things the scan holds to be objects (seven in ten), or beside a
stretch of wall or floor that no surface owns (two in ten).

Wobbling edge length on the 24 tuning rooms, at more than 3 px off a straight line. Each
line on screen is counted once. Rows: what is on the other side. Columns: the step that put
the wobble there. Px, with the share of all wobbling length in brackets. [measured]

| Across the edge | Label model | Relabel + object refine | Planes' ownership | Cut around objects | Depth gate | Straightener | Seams / laid over | **Total** |
|---|---|---|---|---|---|---|---|---|
| **Found surface** (repairable) | 10 | 0 | 80 (3 %) | 0 | 50 (2 %) | 14 | 89 (3 %) | **242 (7.8 %)** |
| **Opening** (repairable) | 0 | 0 | 0 | 0 | 81 (3 %) | 1 | 21 (1 %) | **103 (3.3 %)** |
| Object | 388 (12 %) | 454 (15 %) | 72 (2 %) | 1032 (33 %) | 261 (8 %) | 1 | 10 | **2218 (71.4 %)** |
| Unowned wall / floor label | 170 (5 %) | 1 | 139 (4 %) | 55 (2 %) | 174 (6 %) | 3 | 0 | **542 (17.5 %)** |
| No depth there | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| A thing (no object label) | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **Total** | 568 (18 %) | 455 (15 %) | 290 (9 %) | 1087 (35 %) | 566 (18 %) | 19 (1 %) | 120 (4 %) | **3105** |

Plainly [judgement]: the straightener does its job. Only 1 % of what still wobbles is its
doing. The wobble left is mostly the tile's edge going round furniture, pipes, door frames
and pillars, where the scan cut the object out. Stage 5.3b's rules do not let it touch that,
on purpose: straightening there would mean tile on furniture, or a strip of old floor.

## The kill rule's number

| Count | Wobbling px | Repairable px | **Share** |
|---|---|---|---|
| **3 px, each line once (the table above)** | 3105 | 345 | **11.1 %** |
| 3 px, each surface's outline on its own | 3343 | 583 | 17.4 % |
| 1 px, each line once | 7004 | 912 | 13.0 % |
| 1 px, each outline on its own | 7721 | 1629 | 21.1 % |
| 3 px, the arcs (see definitions) counted too | 14297 | 3155 | 22.1 % |

[measured] Every point-level count is under one third.

**What it rests on.** [measured]

- 23 of the 24 rooms have some wobble. 14 of them have some repairable wobble.
- Three rooms hold 71 % of the repairable length at 3 px: `2a43d565` 98 px, `6d5a1b02` 84 px,
  `cb4f763a` 62 px. Leave any one out and the share is 8.3 to 10.1 %. The median room's share
  is 5 %.
- The total is small. 3105 px of wobble against 121,378 px of measured outline is 2.6 %.

**A second cut that matters.** [read] The plan leaves the seam between two walls to
`level.corner_seams`, so stage 5.3b would not redraw it (plan, "Left alone"). Of the 242
repairable px, 194 are wall against wall. [measured] Without them the share is **4.9 %** at
3 px, and 6.6 % at 1 px with each outline on its own.

**A count that does cross the line, and why I do not lead with it.** If a whole stretch counts
as wobbling whenever any part of it strays 3 px, the share is 33.1 % with each line once, and
48.7 % with each outline on its own. Without wall against wall it is 12.8 % and 17.7 %.
[measured] I do not trust this count. [judgement] On the overlays it charges a long straight
floor-to-wall seam to "found surface" because a pipe's notch sits in the same stretch, so it
counts straight length as wobbly. It is given here so the reader can see how much the
definition moves the answer.

## Per room

3 px, each line once. "WW" is the part of the repairable length that is wall against wall.
The gate strip is in px, on the samples where the other side is a found surface. Hairline
is the seam px that show a 1 px line of photo between two laid surfaces. Kinds: F floor,
W wall, C countertop. [measured]

| Room | Kinds | Tol px | Outline measured | Wobble | Repairable | WW | Object | Unowned | 1 px wobble | 1 px repairable | Gate strip median / p95 | Seam px with a strip | Hairline / seam px |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 163caff2 | CFW | 6.5 | 2602 | 115 | 0 | 0 | 112 | 3 | 194 | 0 | 0 / 0 | 0 % | 120 / 561 |
| 1f75b09f | FW | 12.0 | 7899 | 290 | 14 | 2 | 160 | 116 | 560 | 218 | 0 / 17 | 27 % | 1290 / 5766 |
| 2a43d565 | FW | 10.8 | 6176 | 118 | 98 | 70 | 0 | 20 | 295 | 225 | 0 / 16 | 24 % | 840 / 4670 |
| 2c9ebe19 | FW | 10.8 | 4236 | 64 | 0 | 0 | 47 | 16 | 194 | 0 | 0 / 23 | 11 % | 113 / 2938 |
| 385d5cef | FW | 7.2 | 4538 | 146 | 10 | 10 | 72 | 63 | 208 | 38 | 0 / 16 | 40 % | 460 / 2834 |
| 3bbb728c | FW | 9.7 | 2487 | 8 | 2 | 0 | 5 | 1 | 178 | 34 | 0 / 1 | 6 % | 52 / 1923 |
| 56111b68 | CFW | 8.1 | 4846 | 132 | 0 | 0 | 132 | 0 | 293 | 0 | 0 / 0 | 0 % | 34 / 693 |
| 5b7e4710 | FW | 10.8 | 4583 | 131 | 0 | 0 | 111 | 20 | 250 | 0 | 0 / 0 | 0 % | 82 / 2222 |
| 663dc7be | FW | 6.5 | 2038 | 6 | 4 | 0 | 2 | 0 | 33 | 12 | 0 / 3 | 23 % | 214 / 1511 |
| 69952160 | FW | 9.6 | 8445 | 28 | 6 | 1 | 22 | 1 | 157 | 8 | 0 / 22 | 46 % | 1961 / 7286 |
| 6d5a1b02 | W | 8.1 | 3956 | 524 | 84 | 2 | 371 | 69 | 898 | 126 | 0 / 0 | 1 % | 187 / 955 |
| 6f51c4cc | FW | 10.8 | 9607 | 516 | 26 | 22 | 400 | 89 | 966 | 55 | 2 / 8 | 60 % | 592 / 5728 |
| 804ae57c | FW | 10.8 | 5709 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 19 | 15 % | 581 / 4618 |
| 8e02c798 | FW | 14.4 | 6612 | 105 | 13 | 0 | 35 | 57 | 164 | 38 | 0 / 0 | 2 % | 297 / 4592 |
| b733b664 | FW | 10.8 | 5693 | 159 | 0 | 0 | 159 | 0 | 272 | 0 | 0 / 19 | 47 % | 71 / 3956 |
| bd16aaee | CFW | 8.1 | 3750 | 68 | 0 | 0 | 68 | 0 | 338 | 2 | 0 / 0 | 0 % | 142 / 833 |
| c096dcf6 | FW | 9.6 | 1550 | 81 | 0 | 0 | 38 | 43 | 141 | 0 | 0 / 0 | 0 % | 20 / 1337 |
| c9b81750 | CW | 10.8 | 4756 | 90 | 8 | 8 | 82 | 0 | 304 | 14 | 0 / 4 | 7 % | 80 / 681 |
| cb4f763a | FW | 18.4 | 4335 | 126 | 62 | 62 | 64 | 0 | 264 | 123 | 0 / 4 | 8 % | 125 / 2568 |
| cf4c7cb8 | W | 6.1 | 3329 | 23 | 0 | 0 | 21 | 2 | 75 | 0 | 0 / 0 | 0 % | 66 / 1318 |
| e5ea311a | FW | 14.4 | 4896 | 112 | 0 | 0 | 112 | 0 | 203 | 0 | 0 / 23 | 29 % | 341 / 3847 |
| f0560208 | FW | 8.1 | 7306 | 38 | 12 | 12 | 27 | 0 | 110 | 12 | 0 / 18 | 24 % | 786 / 5665 |
| f330cfc1 | CFW | 11.4 | 4152 | 87 | 0 | 0 | 69 | 18 | 407 | 0 | 0 / 0 | 0 % | 19 / 522 |
| f5b8f0d1 | FW | 10.8 | 7877 | 139 | 6 | 6 | 109 | 24 | 500 | 6 | 0 / 5 | 44 % | 33 / 5197 |

The 1 px columns count each outline once too. No room failed to scan. [measured]

## The owner's window room (`0994311656544cae`, holdout, scored apart)

It was not used to set any number in this probe. [measured]

- 82 px wobble at 3 px, all of it beside objects: 34 px from the label model's outline,
  48 px from the cut around objects. Nothing is repairable.
- The overlay puts it at the foot of the pillar on the left and at the far corner. The low
  wall under the window is an object to the scan, and the floor's edge along it does not
  wobble by more than 3 px. This probe does not measure whether that edge is in the right
  place.
- All 424 px of wall-against-wall seam, 1358 of 1393 px of floor-against-wall seam and 1088 of
  1095 px of ceiling-against-wall seam lie within 1 px of the line where the scan's planes
  meet. The gate strip is 0 px (median and p95).
- 340 of the 2912 seam px show a hairline.

This is what the plan foresaw. [judgement] The window room's problem is that the scan did
not find the low wall (A2), not a wobble that 5.3b could straighten.

## Measurement 4: the strip the depth gate removes along a seam

Where the other side is a found surface, I walked out from the drawn edge and counted pixels
that some surface had before the depth gate and none has after it. [measured]

- The median is 0 px in 23 of the 24 rooms (2 px in `6f51c4cc`).
- The 95th percentile runs from 0 to 23 px. 10 rooms have 8 px or more: 1f75b09f,
  2a43d565, 2c9ebe19, 385d5cef, 69952160, 6f51c4cc, 804ae57c, b733b664, e5ea311a and
  f0560208.
- Over all rooms, 26 % of the seam samples (18,964 of 72,221) have a strip of at least 1 px.

So [judgement] a test for "the other plane is across" must look past a strip of up to about
25 px on a quarter of the seam length, as the plan said (26 px on one room). On the other
three quarters there is no strip.

## Measurement 5: does the scan's seam sit where the planes meet?

For every seam sample I measured the distance from the scan's seam to two lines. One is the
line where the two surfaces' own scan planes meet. The other is the line where the upright
refits meet (`level.wall_planes`, the floor refitted as `geometry_cache.room_down` does). A
sample counts as "where the planes meet" when the scan's seam is within the reach (3 × tol)
of the scan planes' line. Past that, one surface only hides the other, or the two planes are
nearly parallel and their line is far away. Pooled over the rooms. [measured]

| Seam | Seam px (with a line) | Scan drew it within 1 px of the planes' line | Where the planes meet | Scan seam → upright line, median / p90 | Room view's edge → scan line / upright line, median | A person's edge → scan line / upright line, median | Person's edge nearer to |
|---|---|---|---|---|---|---|---|
| Floor–wall (18 rooms) | 22,260 | 19,605 (88 %) | 20,659 | 1.3 / 18.8 px | 0.32 / 1.43 px | 5.8 / 19.5 px | **scan 1711**, upright 548, tie 247 |
| Wall–wall (23 rooms) | 40,246 | 18,825 (47 %) | 26,772 (67 %) | 4.2 / 22.2 px | 2.7 / 0.96 px | 7.2 / 6.1 px | scan 1138, **upright 1512**, tie 386 |
| Ceiling–wall (14 rooms) | 8,802 | 7,310 (83 %) | 7,576 | no upright ceiling | 0.31 px / – | 1.7 px / – | – |
| Countertop–wall (4 rooms) | 376 | 41 (11 %) | 376 | no upright worktop | 1.55 px / – | 1.9 px / – | – |

What this says. [judgement on measured numbers]

- **The floor against a wall is already drawn on the planes' line.** Where the two meet, 95 %
  of it is within 1 px of the scan planes' line. Where a person drew that edge, it is nearer
  the scan's line than the upright refit's three times in four. Moving it onto the upright
  line would make it worse.
- **Wall against wall is split.** The room view draws it on the upright line (median 0.96 px),
  because `level.corner_seams` does. [read] The person's edge sides with the upright line
  slightly more often, 1512 to 1138. A third of wall-against-wall seam length is not a corner
  at all: one wall is in front of the other.
- The person's edge lies 2 to 7 px off both lines (median). Part of that is how coarsely the
  truth was drawn. The probe cannot separate the two.

## The hairline

72,221 px of seam lie between two laid surfaces. 8,506 px of them (12 %) show a hairline: a
pixel of photo with less than half tile, between the two edges, within 3 px. It is not counted
as wobble: a straight seam with a hairline reads straight. Two rooms carry 38 % of it:
`69952160` (1961 px) and `1f75b09f` (1290 px). [measured]

## Definitions and thresholds

[read] from the script, with the reason for each.

- **Rooms.** The 24 rooms of `--split tuning` (`scripts/benchmark_holdout.json`), each scanned
  in memory exactly as `scripts/benchmark.py --run` scans it. Nothing on disk was changed.
  `MARBLE_FLOOR_RECLAIM` and `MARBLE_WALL_MERGE_GUARD` were unset: the script exits if either
  is set.
- **The outline.** What the room view shows: the floor, every plain wall and every
  countertop's top, as `benchmark.drawn_alphas` draws them, each with every surface laid after
  it taken off. So a wall's underlap under its neighbour is not counted. Left out: the photo's
  border (56,290 px), a worktop's front edge and faces (5,157 px), a worktop's holes such as
  its sink (1,289 px), and clad objects.
- **Stretches.** Douglas-Peucker pieces at 3 × the straightener's tolerance (the plan's
  `SEAM_REACH`), merged while they stay that close to one line, and at least the
  straightener's minimum run long. The tolerance is max(4 px, 1.2 % of the short side), from
  6.1 to 18.4 px here.
  - A stretch that bends one way past the straightener's own arc test is an **arc**: 40,426 px.
    The main table leaves arcs out, because a curved edge stays curved (plan rule 3). The
    "arcs counted too" row puts them back.
  - Shorter pieces (10,645 px) are not judged.
  - 121,378 px were measured.
- **Wobble.** Along each stretch, one sample per px, trimmed by one tolerance at each end
  (the corner's reach). Each sample is the sub-pixel point where the alpha crosses 0.5,
  measured against the stretch's best straight line (a Huber fit at 1 px).
  - The Huber line reads an even wobble a few % high: a 2.0 / 4.0 / 8.0 px sine reads within
    max(0.6, 10 %) in the tests.
  - **A sample within 1 px of the line where its plane meets the surface across it does not
    wobble.** That line is straight, and a floor's edge that runs along two walls is two
    straight seams, not one wobbly edge.
- **Thresholds.** 3 px is the primary: about where a wobble shows at a glance, and the
  plan's position gate. 1 px is the plan's straightness measure. Neither was tuned on these
  rooms.
- **Point-level vs stretch-level.** The main count takes only the samples that are off the
  line. The stretch count takes every sample of a stretch that strays anywhere. That
  overcounts straight length beside a notch (see the kill rule).
- **Each line once.** Where two measured outlines share a seam, each side counts half. On
  screen it is one line.
- **What is across.** Walk outward from the edge: past this surface's own pixels, then past
  the gate strip. Within 2 px after that:
  - another found surface (scan alpha ≥ 0.5; the ceiling counts) gives **found surface**;
  - an object, or the scan's OBJECT label with its margin (`drawing.not_this_surface`; for a
    floor or a wall also COUNTERTOP), gives **object**.

  If neither is found, the first pixel past the strip decides:
  - **opening**: its depth point is more than 9 % of the plane's distance behind this
    surface's plane (the gate's own "clearly behind"), and it is no object;
  - **unowned**: a wall, floor or ceiling label that no surface owns;
  - **no depth**: there is no depth point there;
  - **a thing**: none of these.
- **The step.** The same crossing is found on the outline after every step:
  1. the label model's own codes;
  2. the scan's final labels (relabelling and object refinement);
  3. each plane's pixels with no cut and no gate;
  4. with the cut around objects;
  5. the gated alpha;
  6. straightened;
  7. the seams: for walls `corner_seams` and `join_walls`, and for every surface the ones
     laid over it.

  Each is measured from its own best line. The sample's wobble goes to the step that pushed
  it furthest the way it ends up.
- **Repairable.** Found surface or opening, as the brief and the plan's rule 2 say. The plan
  also leaves wall against wall to `corner_seams`, which is why the share is given without it.

## What was not checked

- **Two definition changes came after the first run, and they moved the answer.** Both were
  made because the overlays disagreed with the numbers:
  - In `1f75b09f` a straight floor seam running along two walls read as 28 px of wobble.
  - In `163caff2` a wall's hidden underlap under its neighbour was measured as its edge.

  The fixes are the on-the-seam's-line rule and measuring what the room view shows. With
  both fixes the share went from 29.1 % to 11.1 % (3 px, each line once). I did not run them
  one at a time, so I cannot say which one moved it how far. They were set on tuning rooms
  and tested on synthetic masks. The window room played no part.
- I compared overlays with the numbers on four rooms (`1f75b09f`, `2a43d565`, `163caff2`, the
  window room), not on all 24. The step overlays (`<room>-steps.png`) I did not read one by
  one. The step column is a measurement against each stage's own best line, and nobody has
  checked it by eye.
- "Found surface" only says that a surface's pixels lie within 2 px past the strip. It does
  not say the two planes meet there. A third of the wall-against-wall seam does not lie where
  its planes meet, so a stage would need its own test for that (measurement 5).
- The arcs (a third of the outline) are out of the main table. Whether some are wobble that
  happens to bend one way, I did not check.
- The person's edges come from the truth masks, only where `person_drawn` says a person drew.
  That is 2,506 floor-against-wall samples and 3,036 wall-against-wall samples. How finely
  the truth was drawn limits the "nearer" comparison.
- Countertops: 4 rooms, with the front edge left out. This says nothing about the slab's edge.
- 24 rooms. The repairable length rests mostly on three of them.
- Upper bound, if A2 finds the walls behind the "unowned" length [judgement]: that 17.5 % would
  become found surface. The share would be at most 28.6 %, still under one third, and less
  if part of it is wall against wall.

## Files

- `backend/scripts/edge_probe.py` (new): the probe.
- `backend/tests/test_edge_probe.py` (new): 14 tests, synthetic masks and one ray-cast `Scene`,
  no model.
- `backend/storage/diag/edge-probe/` and `backend/storage/diag/edge-probe-window/`: the JSON,
  and `<room>-across.png` / `<room>-steps.png` per room.
- One line each in `README.md` and `CLAUDE.md`.
