# Acceptance: a wall is one wall, and no gap between two tiles (2026-12-21)

It started from one room (`e5abc3dc42534e80`, 1200 x 900; the benchmark's `804ae57c` is the same
photo). The seller hovered "Wall 1" and saw it in two places: the left wall, and 18,731 px of the
corridor seen through the back wall's doorway, a room away. The outline around it was ragged, and
thin lines of the old plaster showed between tiles that should meet. The owner's words: every wall
whole, "not even the slightest portion" apart, and clean straight shapes that meet "without leaving
any gap between them", so that it never happens again.

## The result

| switch | what it does | the gate | default now |
|---|---|---|---|
| `MARBLE_WALL_PIECES` | of a wall's pieces the largest is the wall; a speck, and a piece the floor's or another wall's tile cuts off from it, are taken out. In the scan and again when the room is drawn | passed | **on** |
| `MARBLE_CLEAN_SEAMS` | when the room is drawn: the hairline that straightening opens between two tiles is closed, and a corner's seam reaches across the corner only | passed | **on** |

And one change with no switch: the tint and the name under the mouse are read from the room **as it
is drawn** (`GET /api/rooms/{id}/surface-map`), no longer from the scan's raw masks. The ragged white
line in the owner's screenshot was that tint, drawn around masks the tile itself was not drawn with.

| the room this started from, fresh scan | stored scan (what the seller saw) | today |
|---|---|---|
| "Wall 1" | 45,402 px + **18,731 px in the next wall's doorway** + specks | one piece, 45,265 px |
| "Wall 2" | 390,083 px + a 441 px wedge | one piece, 389,775 px |
| wall pieces apart, as drawn | 7 (18,716 px) | **0** |
| the corner of walls 1 and 2 | a hairline of plaster 150 rows tall; a tab of Wall 1's tile 8 x 40 px under its own lintel | closed; gone |
| the corridor through the doorway | Wall 1's tile, in Wall 1's grid | the photo (reason `beyond`) |

## Why it happened

- **Scattered walls.** A plane is infinite and a wall is not. `layout`'s `assign` gives a
  wall-labelled pixel to the plane its point is nearest, so anything wall-coloured on a wall's plane
  was that wall, however far from it.
- **Hairlines.** `straighten_alpha` redraws each surface's outline on its own, a pixel or two inside
  the line it finds. Where two surfaces met in the scan, both stepped back: bare pixels between them,
  or two soft edges side by side (0.5 and 0.75 on the room's corner: half the plaster showing through
  one column, a quarter through the next).
- **The tab.** `level.corner_seams` moves a corner's seam onto the line where the two planes meet,
  for pixels within reach of both walls. The reach was a disk: a wall with a doorway at the corner
  reached round its own lintel and took 40 px of its neighbour's jamb.
- **The ragged outline.** The hover tint came from the scan's stored masks; the tile is drawn with
  straightened outlines.

## The rule for a wall's pieces

A wall's pieces are the connected parts of its alpha (at least 0.5). The largest is the wall. Of the
others, on the 24 tuning rooms before the rule (34 of 72 walls came in more than one piece):

| piece | what the rule does | pieces | pixels | a person had tiled |
|---|---|---|---|---|
| a **speck** (under 0.1 % of the photo) | taken | 97 | 6,402 | 43 % |
| **cut off**: every way to the wall crosses the floor's or another wall's tile | taken | 9 | 189,896 | 5 % |
| joined to the wall through anything else (a pillar, a shelf, a worktop, bare wall) | **stays** | 23 | 552,959 | 53 % |

Rulings, with what each costs:

- **A wall a pillar or a shelf cuts in two stays one wall, in two visible parts.** The owner asked
  for no parts at all. Taking every piece but the largest would lose about 290,000 px of wall a
  person tiled on these rooms (53 % of 552,959). The wall goes on behind the pillar on one plane with
  one grid: it is one wall, seen twice.
- **The ceiling, a worktop and a clad box cut nothing off.** They stand before a wall or above it;
  the wall goes on behind. The first version counted every other plane: in a kitchen (`cf4c7cb8`) a
  loft's slab, "ceiling" to the scan, cut off 51,454 px of wall a person had tiled (`wall missed`
  +21.2 points). Only the floor and the other walls, the room's shell, cut.
- **Specks go though 43 % of them are real wall**: 2,800 px over 24 rooms. The owner's "not even the
  slightest portion" decides it.
- **Cut-off pieces are 95 % wrong, 5 % real wall**: 9,520 px lost on three tuning rooms (`3bbb728c`
  4,093 px behind a doorway-wide strip of the next wall, `f5b8f0d1` 3,159, `2a43d565` 2,349).
- **No depth is used.** An earlier version asked the depth whether a piece lay behind another wall's
  plane; the picture-only rule did as well and has no threshold to tune.
- **Twice.** The scan's pass left 17 slivers (1,528 px) on 10 tuning rooms, made later by
  straightening and the corner seams. The drawing's pass (`drawing._walls_whole`) takes those; it
  judges every surface of the room as laid, so a wall's outline does not change with what else is
  laid. A wall a person made is drawn as they made it.

## The gate

Per room, against run A (both switches off), as in `docs/acceptance-bare-walls.md`: no room worse on
`wall extra` or `tile on object`; `wall missed` and `wall bare` reported; the edge measures not
worse on more rooms than better. The 12 holdout rooms were run once, at the end.

| measure | tuning (24 rooms) A -> B | better / worse | holdout (12 rooms) A -> B | better / worse |
|---|---|---|---|---|
| wall pieces apart, as drawn | 106 (197,797 px, 18 rooms) -> **0** | 8 / 0 | 33 (45,384 px, 8 rooms) -> **0** | 4 / 0 |
| wall extra (median) | 2.6 % -> 1.8 % | 4 / 0 | 0.7 % -> 0.7 % | 2 / 0 |
| tile on object (all rooms) | 17.72 % -> 14.62 % | 6 / 0 | 11.69 % -> 11.21 % | 3 / 0 |
| wall IoU | 0.827 -> 0.839 | | 0.870 -> 0.870 | |
| wall missed (median) | 2.9 % -> 3.5 % | 0 / 1 | 1.0 % -> 1.4 % | 0 / 2 |
| wall left bare (median) | 5.1 % -> 6.0 % | 0 / 5 | 3.7 % -> 3.7 % | 0 / 3 |
| drawn seam gap, all edges | 57.0 % -> **4.0 %** | 19 / 0 | 68.0 % -> **1.8 %** | 10 / 0 |
| drawn seam gap, edges a person drew | 49.0 % -> 15.2 % | 10 / 0 | 60.3 % -> 16.7 % | 5 / 0 |
| drawn wall outline within 2 px, all | 0.520 -> 0.558 | 17 / 4 | 0.562 -> 0.621 | 12 / 0 |
| drawn wall outline within 2 px, a person's | 0.235 -> 0.227 | 5 / 6 | 0.097 -> 0.191 | 6 / 1 |
| drawn floor outline within 2 px, all | 0.696 -> 0.809 | 9 / 0 | 0.752 -> 0.787 | 6 / 0 |
| drawn rim / halo | | 8 / 8, 8 / 6 | | 8 / 1, 7 / 0 |
| tile on an object's inside, drawn | | 2 / 2 | | 1 / 1 |

Runs: tuning A `20261221-102106.json` (made before the seam changes existed, so both off), B
`20261221-111928.json`; holdout A `20261221-112046.json` (both switches `off`), B
`20261221-112159.json`. Floor and countertop numbers did not move.

Both switches pass: no room is worse on wrong tile, on either split. What it costs:

- **Wall missed is worse on three rooms**: tuning `3bbb728c` +4.5 points, holdout `a9cb3d49` +2.1 and
  `c322d270` +1.3. Each is real wall behind another wall's tile, taken as cut off. On the same rooms
  wrong tile fell (`a9cb3d49`: tile on object -3.7 points, 16,614 px apart -> 0).
- **Wall left bare is up on eight rooms** (median +0.9 points on tuning): what was taken is bare now.
  It was mostly wrong tile before (`f0560208`: wall extra -17.7 points, tile on object -49.4,
  107,059 px apart -> 0; its bare share rose 21.9 points).
- **Closing a crack tiles a few object pixels the scan had tiled and straightening had dropped**: 1 to
  8 px in five tuning rooms. The floor climbs the wall by 0.01 to 0.2 px more at the seam.
- **A person's wall outline within 2 px is 5 better / 6 worse on tuning** (17 / 4 over all edges
  there; 6 / 1 and 12 / 0 on the holdout): mixed, small, left.

## What is left

- **Door reveals stay bare.** The wall's thickness seen inside a doorway is off the wall's plane and
  was never tiled: a strip about 5 px wide beside the floor (870 px on the room this started from).
- **A notch at a skirting the label model calls an object** (about 10 x 30 px on that room). The scan
  errs towards objects; a socket is on a wall's plane too, so it is not taken back.
- **The wall under a worktop** is joined to its wall through the cabinets and is not judged.
- **Real wall behind a doorway-wide strip of another wall's tile** is lost (the three rooms above).
- **The skirting's outlines** (`MARBLE_SKIRTING`, off by default) run neither drawing step: they
  close the walls' feet themselves. With both on, a wall whose foot the depth leaves in dashes loses
  them as specks and is no longer seen to miss its floor line (`test_skirting.py` pins that case
  with the wall-pieces switch off).
- **Stored rooms keep their old scan** until scanned again: `scripts/rescan_rooms.py` (a dry run on
  2026-12-21: 38 rooms to version 5, 2 left alone as fixed by hand or split). The drawing steps need
  no rescan: they act on every room as soon as the server runs this code.

## How it cannot come back unseen

- `pieces.scattered` is in the benchmark per room (`wall_pieces`), in the table and as `wall apart`
  in `--compare`: a change that scatters a wall again shows as rooms worse.
- `tests/test_pieces.py` (33 tests): the doorway piece, a pillar, the ceiling, a worktop, a clad box,
  a speck, the order of the walls, the scan's switch and its failure, the room drawn whole, the crack
  between two walls (bare and soft), the floor under a closed crack, both switches off.
- `tests/test_level.py`: a wall with a doorway at the corner takes nothing beside it.
- The room view's reference images (`tests/reference_compose/*.png`) were frozen again for the closed
  seams. The old images had the fault in them: a dashed line of the photo between the wall's tile
  and the floor's. Changed by more than 24 of 255: 282 to 670 px an image, along the seams (the
  largest spot 126 px, where a split wall's joint meets the floor); the rest is a shift of 1 or 2
  over a surface whose outline moved its light. The render path's own references
  (`tests/reference/`) did not move.
