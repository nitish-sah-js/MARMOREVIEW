# The real-room benchmark, 36 rooms, 2026-12-06: the edges

The same 36 rooms as `docs/benchmark-2026-12-01.md`, the same IoU, and new measures of the
edges: how close each outline is, how the floor meets the wall, and what is left around
objects. Every edge measure is given twice: on the scan's alphas (`scan`) and on the
alphas the room view draws (`drawn`: `services/drawing.py`'s `drawn_outlines`, the
function `api/compose.py` draws with). And every edge measure is given over all the
truth's edges and over the edges a person drew.

- Runs: `cd backend && .venv/Scripts/python scripts/benchmark.py --run`, twice
  (`backend/storage/benchmark/results/20261206-120856.json` and `20261206-121304.json`),
  and `--run --split holdout` (`20261206-121358.json`).
- Code: `main` at `1714e5c` plus the uncommitted work of 2026-12-06 (this benchmark's and
  the other changes in the tree at the time). Default switches, the default label model.
- 36 of 36 rooms scored, none failed, the drawn variant failed on none. 128 s for the run
  with another process holding most of the GPU.
- **Timing, taken later the same day with the GPU alone** (the local server stopped; `--run
  --timing`, 36 rooms, `storage/benchmark/results/20261206-173621.json`). Median seconds per
  room: depth 2.11, label 0.21, planes 0.34, **objects 5.00**, alphas 0.54, quads 0.61,
  shading 1.60, drawn 0.57: about 11 s for an upload's steps, nearly half of it the
  redrawing of object outlines (`objects.refine_objects`).

## The IoU is today's again

| Kind | 2026-12-01 mean | 2026-12-06 mean | Difference | Largest per-room difference |
|---|---|---|---|---|
| Floor (34 rooms) | 0.9261 | 0.9261 | 0.0000 | 0.0000 |
| Wall (36 rooms) | 0.8098 | 0.8098 | 0.0000 | 0.0000 |
| Countertop (12 rooms) | 0.5912 | 0.5912 | 0.0000 | 0.0000 |

The outline F (3 px), the missed and extra shares and the tile on objects (15.17 %) are
the same to the last digit as well.

**Noise.** The two full runs agree on every number of every room (the largest difference
of any measure in any room is 0). The scan in memory is deterministic on this machine, so
a room that moves under `--compare` moved because of the change. `--compare` still only
counts a room as better or worse past a small step (outline 0.005, seam median 0.25 px,
gap 0.005, climb 0.1 px, halo / rim 20 px per megapixel, object eroded 5 px per
megapixel), so a change of rounding size is not called a move.

## What the new numbers mean

**The truth along most edges is the old scan's own outline.** A truth mask is the frozen
scan after a person fixed it. Where the person did not touch an edge, the truth's edge is
where the scan drew it then. So "all edges" mostly measures how close today's scan stays
to the old one, and a better outline (a straighter one, for example) can score *lower*
there. The numbers that judge an outline are the ones over **the edges a person drew**.

**Outline within 1, 2 and 3 px** (per kind, higher is better). Of the predicted edge and
the truth's edge, how much lies within 1, 2 or 3 px of the other (an F score: both
directions count). 1.0 is the same outline; 0.5 is half of it off by more than that.

**Edges a person drew.** A truth edge pixel is "drawn by a person" when it lies within
1 px of what a fix changed: the pixels an add or exact loop put in (`added.png`), those
a cut took out (`cut.png`), and what a snapped redraw changed (`start.png` against the
saved mask), from `storage/training/<room>/fixes/*`, only the fixes made before the room
was frozen (`app/benchmark.py`'s `person_drawn`). The F on those edges is counted only
when a kind has at least 100 such pixels, else the room says "too few to judge" and is
left out of that median. Checked by eye on three rooms (overlays of the truth's edge,
red, and its person-drawn part, green): `2c9ebe195b504b40` (the pillar's foot, a plate
and the tap a person cut out of the wall), `0994311656544cae` (the floor's edge a person
cut along the bay window), `f330cfc156424fdd` (the cabinets and the window cut out of
the wall, the worktop's line along the wall; the ceiling line the person did not touch
is red).

**Seam** (floor and wall in the truth that touch; per room). `median` and `p90`: how far,
in px, the predicted floor/wall boundary is from the truth's at each seam pixel (lower
is better). `gap`: the share of seam pixels with a pixel within 2 px that the truth tiles
and the prediction leaves bare (less than half tiled, all surfaces' alphas added up): a
line of photo between floor and wall. `gap width`: the bare weight of the truth's
surfaces within 20 px of the seam, per seam pixel, so a hairline (below 1 px) and a strip
(its width in px) can be told apart. `climb`: px per seam pixel of the floor's tile on
what the truth calls wall, within 20 px of the seam (the floor running up the wall).
Lower is better for all four.

**Halo** (per megapixel, lower is better). How much of the old surface is left untiled
around objects: the ring within 4 px outside the *label model's* objects, plus the
object pixels within 4 px of their outline that the truth tiles. It is anchored on the
label model's outline, so a scan cannot lower it by growing its objects.

**Rim** (per megapixel). The same ring measured outside the scan's *final* objects: the
number `scripts/edge_acceptance.py` reports (one function now). It falls when objects
grow, so it is only read next to the halo.

**Object eroded** (per megapixel, lower is better). Pixels of the label model's objects,
1 px in from their outline, that got tile: the counterweight to the halo (tile laid over
furniture).

## What the baseline says

On all edges the drawn outlines score below the scan's (wall 2 px: 0.529 against 0.580;
floor 0.716 against 0.788; countertop 0.515 against 0.670). That is mostly the truth
being the old outline (above). On the edges a person drew the two are close for walls
(0.149 drawn, 0.153 scan) and floors (0.113, 0.136), and the drawn worktop is well below
(0.073 against 0.214): `render_worktop` draws the slab from the seam geometry, not along
the outline a person drew.

The outlines a person drew are far from the scan's (F at 2 px around 0.15). That is the
room left for a better outline, and the number to watch.

**The drawn floor/wall seam has a hairline.** On 29 of the 31 rooms with a seam the drawn
gap is above the scan's (median 0.70 against 0.04), while its width stays near 1 px
(median 2.30 px against 0.99 px; the 2c9e and 5b7e rooms have real strips of 5-10 px in
both). The floor and the walls are straightened apart (`straighten_alpha` per surface;
the corner seams are only between walls), so where both soft edges meet, a pixel row is
less than half tiled. Checked on `e5ea311a75084480` with both surfaces filled in one
colour: the scan's seam shows a faint line, the drawn one a slightly darker, dotted line,
one pixel wide. It is real in what the room view draws, small, and now measured.

Summaries are medians over the rooms; `--compare` counts the rooms that moved. There is
no single total.

## The holdout

`backend/scripts/benchmark_holdout.json`, chosen once (seed 20261206). The rule, as
written into the file: 12 of the 36 rooms. The four edge rooms of
`docs/acceptance-edges.md` that are in the benchmark (`5b7e4710efc6424c`,
`6f51c4ccafe0482c`, `f5b8f0d19a02474e`, `385d5ceff95e4dfa`; `d26d3ac523a645e6`, the
fifth, is not a benchmark room) are never in it. No list of "kitchens whose worktop is
missed" was written down anywhere, so they are chosen by a stated rule: countertop IoU
below 0.6 in `results/20261201-014848.json` (`4568ccfb02604095`, `6d5a1b02722a48d3`,
`9565c07ed0344017`, `cf4c7cb817204e06`, `bd16aaee314e4bd7`). The 32 other rooms are put
in three groups (missed kitchens, other kitchens, the rest), each gives its share of the
12, and each group is shuffled with the seed.

The holdout: `0994311656544cae`, `0d8b39af90f8484e`, `4568ccfb02604095`,
`4c366313fc844257`, `8797535e24054450`, `8bbf519163ee4ac2`, `9565c07ed0344017`,
`9b3457a8b17647c2`, `a9cb3d49dae74ef5`, `c322d270f3eb4353`, `cc7e75a1dbb94a37`,
`e8d311aa183c4e83` (2 of 5 missed kitchens, 3 of 7 other kitchens, 7 of 20 other
rooms). `--split holdout` runs these 12, `--split tuning` the other 24;
`export_training.py --exclude-rooms scripts/benchmark_holdout.json` leaves their fixes
out of a dataset, and `finetune_labeler.py` refuses to train on them.

## The numbers

### Per room: the outline within 2 px

`scan` / `drawn`: on the scan's alphas / on the alphas the room view draws. `person`: only the edges a person drew (their count in px; under 100: too few to judge).

| Room | Split | Floor IoU | Wall IoU | Countertop IoU | Floor scan | Floor drawn | Floor person, drawn (px) | Wall scan | Wall drawn | Wall person, drawn (px) | Countertop scan | Countertop drawn | Countertop person, drawn (px) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0994311656544cae | holdout | 0.991 | 0.969 | - | 0.696 | 0.514 | 0.294 (387) | 0.866 | 0.825 | 0.797 (254) | - | - | - |
| 0d8b39af90f8484e | holdout | 0.992 | 0.994 | 0.814 | 0.940 | 0.919 | too few (0) | 0.951 | 0.803 | too few (0) | 0.353 | 0.318 | 0.342 (356) |
| 163caff2d2674585 | tuning | 0.991 | 0.998 | 0.941 | 0.997 | 0.959 | too few (0) | 0.997 | 0.899 | too few (0) | 0.818 | 0.835 | 0.401 (557) |
| 1f75b09fd06d417b | tuning | 0.996 | 0.754 | - | 0.904 | 0.842 | too few (0) | 0.527 | 0.536 | 0.393 (3754) | - | - | - |
| 2a43d565eed24d4b | tuning | 0.988 | 0.859 | - | 0.777 | 0.651 | too few (0) | 0.366 | 0.315 | 0.179 (3260) | - | - | - |
| 2c9ebe195b504b40 | tuning | 0.959 | 0.729 | - | 0.745 | 0.720 | 0.002 (522) | 0.570 | 0.523 | 0.048 (1247) | - | - | - |
| 385d5ceff95e4dfa | tuning, edge | 0.945 | 0.844 | - | 0.316 | 0.305 | 0.154 (788) | 0.472 | 0.438 | 0.168 (928) | - | - | - |
| 3bbb728c15404b01 | tuning | 0.999 | 0.395 | - | 0.981 | 0.934 | too few (0) | 0.655 | 0.663 | too few (0) | - | - | - |
| 4568ccfb02604095 | holdout | 0.999 | 0.746 | 0.000 | 0.999 | 0.989 | too few (0) | 0.594 | 0.537 | 0.071 (584) | 0.000 | 0.000 | 0.000 (576) |
| 4c366313fc844257 | holdout | 0.992 | 0.460 | 0.980 | 0.933 | 0.745 | too few (0) | 0.324 | 0.293 | 0.252 (890) | 0.893 | 0.854 | 0.129 (173) |
| 56111b68156741bd | tuning | 0.976 | 0.964 | 0.912 | 0.694 | 0.673 | 0.579 (815) | 0.735 | 0.642 | 0.290 (1723) | 0.688 | 0.480 | 0.017 (876) |
| 5b7e4710efc6424c | tuning, edge | 0.782 | 0.550 | - | 0.315 | 0.256 | 0.073 (2514) | 0.384 | 0.422 | 0.260 (3273) | - | - | - |
| 663dc7be411d4a69 | tuning | 0.991 | 0.953 | - | 0.785 | 0.741 | too few (41) | 0.652 | 0.623 | 0.229 (775) | - | - | - |
| 69952160793f44f5 | tuning | 0.842 | 0.866 | - | 0.216 | 0.219 | 0.076 (884) | 0.510 | 0.412 | 0.130 (2260) | - | - | - |
| 6d5a1b02722a48d3 | tuning | - | 0.589 | 0.000 | - | - | - | 0.188 | 0.181 | 0.063 (3021) | 0.000 | 0.000 | 0.000 (1515) |
| 6f51c4ccafe0482c | tuning, edge | 0.987 | 0.789 | - | 0.889 | 0.868 | 0.080 (137) | 0.387 | 0.341 | 0.075 (1729) | - | - | - |
| 804ae57c18234dda | tuning | 0.984 | 0.942 | - | 0.791 | 0.862 | 0.542 (451) | 0.626 | 0.569 | 0.078 (1155) | - | - | - |
| 8797535e24054450 | holdout | 1.000 | 0.994 | - | 1.000 | 1.000 | too few (0) | 0.865 | 0.694 | 0.022 (595) | - | - | - |
| 8bbf519163ee4ac2 | holdout | 0.991 | 0.748 | - | 0.765 | 0.712 | too few (0) | 0.481 | 0.482 | 0.043 (2197) | - | - | - |
| 8e02c7983aaf4e60 | tuning | 0.994 | 0.861 | - | 0.802 | 0.665 | too few (0) | 0.715 | 0.625 | 0.099 (1337) | - | - | - |
| 9565c07ed0344017 | holdout | 0.998 | 0.965 | 0.000 | 0.990 | 0.942 | too few (0) | 0.576 | 0.469 | 0.327 (2117) | 0.000 | 0.000 | 0.000 (1047) |
| 9b3457a8b17647c2 | holdout | 0.967 | 0.915 | - | 0.503 | 0.358 | 0.044 (1073) | 0.528 | 0.499 | 0.247 (4349) | - | - | - |
| a9cb3d49dae74ef5 | holdout | 0.968 | 0.893 | - | 0.343 | 0.318 | 0.233 (886) | 0.277 | 0.256 | 0.205 (3462) | - | - | - |
| b733b664cac845ef | tuning | 0.994 | 0.641 | - | 0.932 | 0.919 | too few (0) | 0.585 | 0.547 | 0.445 (820) | - | - | - |
| bd16aaee314e4bd7 | tuning | 0.964 | 0.999 | 0.508 | 0.456 | 0.608 | 0.541 (1059) | 0.988 | 0.917 | too few (0) | 0.651 | 0.550 | 0.419 (795) |
| c096dcf65c3143b2 | tuning | 0.922 | 0.594 | - | 0.631 | 0.713 | 0.028 (539) | 0.462 | 0.436 | 0.084 (3031) | - | - | - |
| c322d270f3eb4353 | holdout | 0.999 | 0.995 | - | 1.000 | 0.720 | too few (0) | 0.844 | 0.648 | 0.072 (858) | - | - | - |
| c9b817503ede4996 | tuning | 0.000 | 0.787 | 0.988 | 0.000 | 0.000 | 0.000 (1395) | 0.460 | 0.487 | 0.319 (3328) | 0.948 | 0.832 | too few (0) |
| cb4f763af1a34692 | tuning | 0.998 | 0.858 | - | 0.968 | 0.770 | too few (0) | 0.817 | 0.812 | 0.450 (980) | - | - | - |
| cc7e75a1dbb94a37 | holdout | 0.553 | 0.776 | 0.991 | 0.347 | 0.371 | 0.145 (1273) | 0.678 | 0.544 | 0.000 (1262) | 0.997 | 0.860 | too few (0) |
| cf4c7cb817204e06 | tuning | - | 0.823 | 0.000 | - | - | - | 0.656 | 0.621 | 0.024 (970) | 0.000 | 0.000 | 0.000 (890) |
| e5ea311a75084480 | tuning | 0.997 | 0.725 | - | 0.890 | 0.847 | too few (0) | 0.442 | 0.444 | 0.022 (1850) | - | - | - |
| e8d311aa183c4e83 | holdout | 0.827 | 0.884 | - | 0.522 | 0.518 | 0.080 (938) | 0.831 | 0.736 | too few (0) | - | - | - |
| f056020880dc4d41 | tuning | 0.998 | 0.691 | - | 1.000 | 0.678 | too few (0) | 0.752 | 0.511 | too few (0) | - | - | - |
| f330cfc156424fdd | tuning | 0.916 | 0.937 | 0.962 | 0.322 | 0.278 | 0.278 (2325) | 0.509 | 0.502 | 0.317 (3236) | 0.860 | 0.761 | 0.906 (1357) |
| f5b8f0d19a02474e | tuning, edge | 0.991 | 0.666 | - | 0.837 | 0.821 | too few (0) | 0.321 | 0.353 | 0.109 (3468) | - | - | - |

### Per room: the seam and the objects (drawn; the scan's in brackets)

| Room | Seam px | Seam median px | Gap | Gap width px | Climb px | Person-drawn seam px | Halo /MP | Rim /MP | Object eroded /MP |
|---|---|---|---|---|---|---|---|---|---|
| 0994311656544cae | 1005 | 0.0 (0.0) | 0.98 (0.05) | 2.30 (1.08) | 0.06 (0.01) | 118 | 3428 (3811) | 4540 (4936) | 2 (0) |
| 0d8b39af90f8484e | 77 | 0.0 (0.0) | 1.00 (0.00) | 1.37 (0.29) | 0.00 (0.00) | 0 | 16027 (15502) | 19688 (20168) | 18865 (18814) |
| 163caff2d2674585 | 75 | 0.0 (0.0) | 0.55 (0.04) | 1.79 (0.70) | 0.00 (0.00) | 0 | 6902 (6303) | 9007 (9642) | 0 (5) |
| 1f75b09fd06d417b | 1516 | 0.0 (0.0) | 0.30 (0.07) | 3.90 (3.03) | 0.30 (0.47) | 377 | 9074 (9791) | 6366 (6961) | 319 (163) |
| 2a43d565eed24d4b | 836 | 1.0 (1.0) | 0.95 (0.02) | 2.31 (1.49) | 0.39 (0.94) | 293 | 4842 (4838) | 4179 (4055) | 2 (2) |
| 2c9ebe195b504b40 | 1510 | 1.0 (1.0) | 0.78 (0.30) | 9.60 (9.28) | 0.37 (0.49) | 834 | 3976 (3874) | 6776 (6430) | 15 (12) |
| 385d5ceff95e4dfa | 978 | 0.0 (0.0) | 0.95 (0.14) | 3.70 (2.94) | 0.04 (0.05) | 621 | 3706 (3721) | 4464 (4407) | 0 (0) |
| 3bbb728c15404b01 | 339 | 0.0 (0.0) | 0.35 (0.01) | 0.91 (0.39) | 0.06 (0.06) | 0 | 10338 (10341) | 9991 (9963) | 28 (32) |
| 4568ccfb02604095 | 272 | 0.0 (0.0) | 0.99 (0.00) | 0.61 (0.02) | 0.00 (0.01) | 0 | 19804 (20508) | 11473 (11020) | 1132 (48) |
| 4c366313fc844257 | 150 | 0.0 (0.0) | 0.00 (0.00) | 0.09 (0.27) | 0.07 (0.05) | 0 | 14975 (14288) | 11093 (10692) | 874 (647) |
| 56111b68156741bd | 100 | 0.0 (0.0) | 0.94 (0.00) | 1.57 (0.99) | 0.16 (0.19) | 19 | 18481 (16213) | 15474 (15848) | 63022 (63039) |
| 5b7e4710efc6424c | 1599 | 4.1 (5.0) | 0.40 (0.16) | 5.75 (5.37) | 2.29 (1.95) | 1555 | 3736 (3682) | 5920 (5586) | 0 (0) |
| 663dc7be411d4a69 | 1023 | 0.0 (0.0) | 0.54 (0.08) | 0.95 (0.34) | 0.02 (0.02) | 63 | 5123 (5094) | 5635 (5712) | 0 (0) |
| 69952160793f44f5 | 888 | 5.4 (4.1) | 0.81 (0.62) | 14.07 (13.18) | 0.00 (0.01) | 623 | 3298 (3238) | 4908 (4695) | 0 (0) |
| 6d5a1b02722a48d3 | - | - | - | - | - | - | 34039 (33296) | 27048 (25704) | 146 (535) |
| 6f51c4ccafe0482c | 981 | 1.0 (1.0) | 0.54 (0.11) | 5.50 (4.05) | 0.87 (0.98) | 339 | 11237 (8220) | 7544 (4679) | 0 (30) |
| 804ae57c18234dda | 1151 | 0.0 (0.0) | 0.60 (0.04) | 1.28 (0.64) | 0.22 (0.28) | 206 | 6977 (6905) | 5533 (5600) | 0 (0) |
| 8797535e24054450 | 1915 | 0.0 (0.0) | 0.30 (0.00) | 0.36 (0.00) | 0.00 (0.00) | 0 | 2063 (2058) | 809 (625) | 0 (0) |
| 8bbf519163ee4ac2 | 1385 | 1.4 (1.0) | 0.72 (0.03) | 1.64 (1.07) | 0.26 (0.21) | 118 | 3070 (3109) | 2879 (2804) | 25 (15) |
| 8e02c7983aaf4e60 | 1961 | 0.0 (0.0) | 0.60 (0.07) | 2.69 (2.32) | 0.30 (0.32) | 303 | 5210 (4257) | 4573 (3685) | 69 (187) |
| 9565c07ed0344017 | 231 | 0.0 (0.0) | 0.97 (0.01) | 0.71 (0.11) | 0.00 (0.02) | 1 | 19028 (16998) | 11148 (9089) | 651 (932) |
| 9b3457a8b17647c2 | 1154 | 2.8 (2.0) | 0.52 (0.20) | 5.47 (4.57) | 1.06 (1.76) | 1014 | 6139 (5361) | 7045 (6374) | 1162 (462) |
| a9cb3d49dae74ef5 | 1045 | 3.0 (2.0) | 0.49 (0.17) | 4.60 (2.93) | 0.13 (0.13) | 935 | 4170 (3952) | 4012 (3733) | 9 (19) |
| b733b664cac845ef | 1077 | 0.0 (0.0) | 0.91 (0.00) | 1.21 (0.67) | 0.16 (0.17) | 53 | 15751 (15697) | 7478 (6846) | 96 (106) |
| bd16aaee314e4bd7 | - | - | - | - | - | - | 19301 (17846) | 17451 (15316) | 16775 (19669) |
| c096dcf65c3143b2 | 1207 | 1.0 (1.4) | 0.57 (0.55) | 16.82 (16.50) | 0.16 (0.37) | 845 | 1680 (1684) | 11743 (11322) | 0 (0) |
| c322d270f3eb4353 | 676 | 1.0 (0.0) | 0.69 (0.00) | 3.97 (0.38) | 0.78 (0.62) | 95 | 8280 (6884) | 4709 (3432) | 71 (325) |
| c9b817503ede4996 | - | - | - | - | - | - | 12632 (12205) | 11952 (11249) | 2083 (2534) |
| cb4f763af1a34692 | 791 | 0.0 (0.0) | 0.87 (0.02) | 1.49 (0.20) | 0.09 (0.00) | 7 | 5908 (5400) | 3128 (2537) | 115 (150) |
| cc7e75a1dbb94a37 | 416 | 80.0 (79.8) | 1.00 (1.00) | 44.14 (44.14) | 0.00 (0.00) | 416 | 35090 (33977) | 17610 (17365) | 1295 (1147) |
| cf4c7cb817204e06 | - | - | - | - | - | - | 22160 (21339) | 18452 (17001) | 277 (397) |
| e5ea311a75084480 | 1505 | 0.0 (0.0) | 1.00 (0.01) | 1.02 (0.47) | 0.00 (0.00) | 15 | 1857 (1781) | 1521 (1357) | 186 (298) |
| e8d311aa183c4e83 | 1460 | 0.0 (0.0) | 0.89 (0.06) | 2.36 (0.43) | 0.00 (0.00) | 759 | 2328 (2293) | 1584 (1524) | 27 (27) |
| f056020880dc4d41 | 713 | 1.0 (0.0) | 0.67 (0.00) | 1.12 (0.04) | 2.82 (0.02) | 0 | 5672 (5108) | 5637 (4637) | 71 (217) |
| f330cfc156424fdd | - | - | - | - | - | - | 15383 (14275) | 9644 (9339) | 44709 (45049) |
| f5b8f0d19a02474e | 1046 | 1.0 (0.0) | 0.70 (0.31) | 7.38 (6.98) | 0.38 (0.47) | 575 | 13571 (13209) | 6778 (4863) | 18 (38) |

### Medians per split (2 px; "person": the edges a person drew)

**all 36**: floor IoU median 0.991 (34 rooms); wall IoU median 0.851 (36 rooms); countertop IoU median 0.863 (12 rooms)
- scan: floor 2 px 0.788 / person 0.136 (16 judged); wall 2 px 0.580 / person 0.153 (30 judged); countertop 2 px 0.670 / person 0.214 (10 judged); seam 0.0 px, gap 0.04, width 0.99 px, climb 0.06 px (31 rooms); halo 6593, rim 6043, object eroded 77 /MP
- drawn: floor 2 px 0.716 / person 0.113 (16 judged); wall 2 px 0.529 / person 0.149 (30 judged); countertop 2 px 0.515 / person 0.073 (10 judged); seam 0.0 px, gap 0.70, width 2.30 px, climb 0.13 px (31 rooms); halo 6940, rim 6777, object eroded 70 /MP

**holdout (12)**: floor IoU median 0.991 (12 rooms); wall IoU median 0.904 (12 rooms); countertop IoU median 0.814 (5 rooms)
- scan: floor 2 px 0.849 / person 0.138 (5 judged); wall 2 px 0.636 / person 0.137 (10 judged); countertop 2 px 0.353 / person 0.076 (4 judged); seam 0.0 px, gap 0.02, width 0.40 px, climb 0.01 px (12 rooms); halo 6122, rim 5655, object eroded 186 /MP
- drawn: floor 2 px 0.716 / person 0.145 (5 judged); wall 2 px 0.540 / person 0.139 (10 judged); countertop 2 px 0.318 / person 0.064 (4 judged); seam 0.0 px, gap 0.80, width 1.97 px, climb 0.03 px (12 rooms); halo 7210, rim 5877, object eroded 361 /MP

**tuning (24)**: floor IoU median 0.987 (22 rooms); wall IoU median 0.806 (24 rooms); countertop IoU median 0.912 (7 rooms)
- scan: floor 2 px 0.788 / person 0.133 (11 judged); wall 2 px 0.549 / person 0.153 (20 judged); countertop 2 px 0.688 / person 0.366 (6 judged); seam 0.0 px, gap 0.07, width 1.49 px, climb 0.19 px (19 rooms); halo 6604, rim 6071, object eroded 72 /MP
- drawn: floor 2 px 0.717 / person 0.080 (11 judged); wall 2 px 0.517 / person 0.149 (20 judged); countertop 2 px 0.550 / person 0.209 (6 judged); seam 0.0 px, gap 0.67, width 2.31 px, climb 0.16 px (19 rooms); halo 6940, rim 6777, object eroded 48 /MP

**edge rooms (4)**: floor IoU median 0.966 (4 rooms); wall IoU median 0.727 (4 rooms)
- scan: floor 2 px 0.577 / person 0.133 (3 judged); wall 2 px 0.386 / person 0.144 (4 judged); seam 0.5 px, gap 0.15, width 4.71 px, climb 0.72 px (4 rooms); halo 5970, rim 4771, object eroded 15 /MP
- drawn: floor 2 px 0.563 / person 0.080 (3 judged); wall 2 px 0.387 / person 0.138 (4 judged); seam 1.0 px, gap 0.62, width 5.63 px, climb 0.62 px (4 rooms); halo 7486, rim 6349, object eroded 0 /MP

