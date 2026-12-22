# Acceptance: no wall left bare (2026-12-21)

Plan: `docs/superpowers/plans/2026-12-20-no-wall-left-bare.md`. It started from one bare room
(`f60834ae8c494696`, 1600 x 1200): the right-hand wall was tiled over 71 % of its strip and a pillar
between two windows was left as the photo. Two switches were built and a measure of what the scan
leaves bare. This page is the gate that decided which of them is on.

## The result

| switch | what it does | the gate | default now |
|---|---|---|---|
| `MARBLE_WALL_LEFTOVERS` | the scan clads a pillar or box the label model called wall (a front and a side, one group, like a person's box) and records why every other bare piece stayed bare | passed | **on** |
| `MARBLE_WALL_MIN_BAND` | a wall plane's band is never under 40 mm (the wall the camera stands beside lost its own points) | **failed** | off |

So on the room this started from the pillar is now tiled, and the right wall is not fully fixed:

| `f60834ae8c494696`, fresh scan | pillar rectangle tiled | right strip tiled (wall-labelled, x >= 1400) | bare wall | tile on OBJECT pixels |
|---|---|---|---|---|
| stored scan (what the seller saw) | 10.5 % | 71.0 % | 12.2 % | 0 |
| both switches off | 10.2 % | 82.5 % | 8.9 % | 0 |
| `WALL_LEFTOVERS` on (**today's default**) | **93.3 %** | 82.5 % | 4.5 % | 0 |
| both on | 93.3 % | 96.0 % | 0.8 % | 0 |

The pillar is `box-1`: "Box 1 front" 16,043 px and "Box 1 side" 11,490 px. The plan expected the
right strip at 95 % or more; that needs the switch that failed, so it is **not met** (82.5 %). The
stored scan's 71 % became 82.5 % through the wall switches already on in this machine's settings.

## The gate's rule

From the plan, per room, against run A (both switches off), on the 24 tuning rooms:

1. `wall extra`, `tile on object`: no room worse.
2. `wall missed`, `wall bare`: no room worse, at least one better.
3. `drawn wall outline 2px`, `drawn seam gap`: not worse on more rooms than better.
4. Timing: at most 0.5 s a room over A.

A room worse on row 1 fails the switch unless the truth is what is wrong. A switch that fails stays
off. The 12 holdout rooms are run once, for what passed.

## The runs

`scripts/benchmark.py --run --split tuning --timing`, results in `backend/storage/benchmark/results/`.
The settings file on this machine already turns on `BENT_WALL_MERGE`, `FLOOR_RECLAIM`, `SEAM_ENDS`,
`WALL_MERGE_GUARD` and `WALL_TOPS`; they were the same in every run.

| run | switches | file | wall iou | wall missed | wall extra | tile on object | wall bare (median) |
|---|---|---|---|---|---|---|---|
| A | both off | `20261221-002756.json` | 0.822 | 6.71 % | 6.21 % | 17.07 % | 5.5 % |
| B1 | `MIN_BAND` | `20261221-003249.json` | 0.825 | 6.09 % | 6.41 % | 17.71 % | 5.1 % |
| B2 | `LEFTOVERS` | `20261221-003602.json` | 0.823 | 6.54 % | 6.21 % | 17.08 % | 5.3 % |
| B12 | both | `20261221-003907.json` | 0.827 | 5.91 % | 6.41 % | 17.72 % | 5.1 % |

Rooms better / worse than A (`--compare`, of 24; the tolerances are the compare's own):

| measure | B1 `MIN_BAND` | B2 `LEFTOVERS` | B12 both |
|---|---|---|---|
| tile on object | 0 / **6** | 0 / 0 | 0 / **6** |
| wall extra | 0 / **5** | 0 / 0 | 0 / **5** |
| wall missed | 4 / 0 | 1 / 0 | 4 / 0 |
| wall bare | 6 / 0 | 1 / 0 | 6 / 0 |
| drawn wall outline 2px, all edges | 3 / 6 | 1 / 0 | 4 / 6 |
| drawn wall outline 2px, drawn edges | 4 / 3 | 1 / 0 | 5 / 3 |
| drawn seam gap, all edges | 6 / 2 | 0 / 1 | 6 / 2 |
| drawn seam gap, drawn edges | 4 / 2 | 1 / 0 | 4 / 2 |

Why the scan left wall bare, over the 24 rooms in run A: `low` 31 pieces, `beyond` 16, `no_floor` 9,
`not_a_box` 4, `not_flat` 1, and 1 it would clad (`untiled` with the switch off, `clad` with it on).

Timing, median seconds a room (planes + alphas + quads, where both switches work): A 1.96 (the first
run, with the models' warm-up), B1 1.64, B2 1.50, B12 1.49. Neither switch costs time that shows.
**The GPU was shared**: a dev server somebody else started held 2.1 GB of it during every run, so the
absolute seconds are not a clean timing; the runs are comparable with each other.

## `MARBLE_WALL_LEFTOVERS`: passed

One tuning room changes, `8e02c7983aaf4e60` (the benchmark's own copy of the room this started from):
its pillar becomes `box-1` (27,930 px). Wall iou 0.878 -> 0.918, wall missed 12.0 % -> 7.8 %, bare
wall 9.9 % -> 5.6 %, drawn wall outline 2 px (drawn edges) 0.143 -> 0.269. No other room moves on
any measure.

Two things on that room that the rule lets through and a reader should know:

- `tile on object` 0.19 % -> 0.33 % and `wall extra` 0.08 % -> 0.14 % (about 1,100 px, the box's own
  rim): inside the compare's tolerance of 0.2 points, so "not worse" by the rule, and not zero.
- `drawn seam gap, all edges` 0.605 -> 0.789, worse (the same seam is narrower, 2.6 -> 1.8 px, and
  over the edges a person drew it is better, 0.449 -> 0.257). The room view pulls a box's edge and the
  wall's each a little inside the photo's line; a person's box has the same faint line. Row 3 taken
  as one (outline and gap together) is 3 better, 1 worse.

Holdout, once: `20261221-004643.json` (off) and `20261221-004826.json` (on) are identical on every
measure (wall iou 0.866, missed 4.76 %, extra 4.07 %, tile on object 11.09 %, bare median 5.5 %; no
piece clad, reasons `low` 16, `beyond` 5, `not_flat` 3, `not_a_box` 1). Nothing worse, so it stays
on. **Nothing better either**: over the 36 benchmark rooms the switch acts on one, the room it was
built on. That it helps other rooms is not shown here.

## `MARBLE_WALL_MIN_BAND`: failed, stays off

It does what it was built for: `wall missed` better on 4 rooms, `wall bare` on 6, and the right
strip of the first room 82.5 % -> 96.0 %. It fails row 1: `tile on object` worse on 6 rooms, `wall
extra` on 5. New tile against the truth, per room (`storage/diag/bare-walls/band-<room>.jpg`: green =
new tile the truth calls wall, red = new tile on what the truth calls no surface):

| room | new tile the truth calls wall | new tile on no surface | what the red is |
|---|---|---|---|
| `f056020880dc4d41` | 22 px | **16,652 px** | a stone door jamb beside the bathroom's left wall (9,805 px), and the outer plaster wall at the photo's lower corners |
| `2a43d565eed24d4b` | 25,774 | 3,078 | |
| `f5b8f0d19a02474e` | 2,086 | 3,203 | |
| `663dc7be411d4a69` | 1,051 | 2,539 | a thin rim round a window opening |
| `5b7e4710efc6424c` | 4,289 | 1,684 | |
| `2c9ebe195b504b40` | 14,739 | 1,385 | |
| `8e02c7983aaf4e60` (not worse) | 37,967 | 406 | |

In `f056` the person who corrected the room left the jamb untiled and the truth is right, so the
exception in the rule does not apply. Two ways out were tried, read-only, and neither works:

- **A lower floor** (15 / 20 / 25 / 30 / 40 mm): the first room's right strip reaches 93.1 / 94.9 /
  95.7 / 95.9 / 96.0 %, and `f056` already takes 4,443 px of jamb at 15 mm (5,515 at 20). There is no
  value that fixes one and spares the other.
- **One side of the plane only**: the first room's gain is in front of its wall's plane (median
  11 mm), `8e02`'s behind it (17 mm), and `f056`'s jamb within 6 mm either side. The sign does not
  tell them apart.

The jamb is in the wall's plane, labelled WALL by the label model, and millimetres from it: depth
alone cannot say it is not the wall. What would is something that knows the material or the frame
(a door-frame class, or an edge in the photo along the jamb), which is new work, not a threshold.

`MARBLE_WALL_MIN_BAND=on` in `.env.local` turns it on for this machine, knowing the trade: the wall
beside the camera is tiled to its end, and a door frame in line with such a wall can be tiled too.

## In the browser

Headless Edge against a server of its own (port 8010, its own schema in the database and its own
storage folder, both removed afterwards), a throwaway seller with two wall tiles, the first room's
photo uploaded through the first screen. Pictures in `backend/storage/diag/bare-walls/` (`-photo` is
the room alone, with the before / after divider at the far left):

1. `1-all-walls.png`: the wall chips read *All walls, Wall 1, Wall 2, Wall 3, Box 1*; one tile on
   *All walls* covers the three walls and the pillar's two faces.
2. `2-box-retiled.png`: *Box 1* selected, another tile picked: the pillar alone changes.
3. `3-box-removed.png`: *Edit*, the cross beside *Box 1*, confirmed ("Remove Box 1? You can draw it
   again with \"Add a missing wall\"."): the answer is 200, the chips are back to three walls, the
   pillar is the photo again.

The server's own line for that upload: `6 surfaces: floor, wall-1 ... wall-5, bare wall 4.4 % (clad 1,
low 2)`. In the pictures the right wall is tiled to the photo's edge except a strip at its top and a
patch at its foot (the 17.5 % the failed switch would have closed).

## What else was checked

- The whole backend suite on the new defaults: 1,059 passed, 8 skipped, 2 xfailed, **1 failed**:
  `tests/test_project_doc.py::test_the_folder_map_names_every_module_and_folder`
  (`backend/app/api/phone_upload.py` is not in `docs/PROJECT.md`). It failed before this work and
  neither file is part of it; left as it is.
- `scripts/freeze_reference.py --check`: the references match. `tests/test_compose_reference.py`
  passes. No reference image was frozen again: no test scene has a piece the switch clads.
- `SCAN_VERSION` is 4. `scripts/rescan_rooms.py` (dry run): **23 rooms** would be scanned again, 2
  left alone (one drawn by hand, one split). Nothing was rescanned: `--run` is the owner's call.

## Known, left

- A free-standing pillar more than 1 m from every found wall stays bare (`not_a_box`). On
  `0d8b39af90f8484e` a real column stands 1.11 m before its wall and is not clad. The 1 m is what
  keeps a far wall seen over a half-wall from becoming an 8 m deep "box".
- At most three boxes a room (`too_many` beyond).
- A piece under 1 m tall (`low`: 31 of the 62 bare pieces on the tuning rooms) is left bare on
  purpose: a skirting, a shelf's edge, a low cupboard front the label model calls wall.
- The faint line beside a box's edge in the room view (above); a person's box has it too.
- Rooms scanned before version 4 keep their scan until they are rescanned.

## To run it again

```
cd backend
.venv/Scripts/python scripts/benchmark.py --run --split tuning --timing            # with a switch set in the shell
.venv/Scripts/python scripts/benchmark.py --compare storage/benchmark/results/A.json storage/benchmark/results/B.json
.venv/Scripts/python scripts/bare_walls.py --fresh f60834ae8c494696 --out storage/diag/bare-walls/f608.png
.venv/Scripts/python scripts/bare_walls.py                                          # the census of every stored scan
```
