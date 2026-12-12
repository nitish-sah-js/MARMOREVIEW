# Trace: the owner's window room, and the walls our own steps drop

Date: 2026-12-06 · Part A2 of `docs/research-upgrade-plan.md` · read-only: nothing in the
app, the scans or the rooms was changed to make this.

Marks as in the plan: **[measured]** a number from a run on this machine today,
**[read]** read in the code or a stored file, **[judgement]** my reasoning.

## 1. The owner's window room (the first hour)

**The room.** `eb42e3d4445f4607`, uploaded 2026-12-06 10:18. The same photo was uploaded on
2026-12-01 as `0994311656544cae`, which is in the benchmark with every surface fixed by
hand. The photo is 1200 x 1600 px: a bare concrete room with a floor-to-ceiling window set
in a bay about 0.8 m deep. [read: `storage/rooms/`, byte-identical files]

**The finding that changes the plan's reading. There is no low wall under that window.**
[measured] The glazing goes down to the floor. What lies between the tile's wavy edge and
the window is the **floor of the bay**, bright from the daylight. In a small render it reads
as a pale sill, which is how I misread the owner's picture, and the plan's "low wall under
the window" came from that misreading. The owner's "both" answered a question with a wrong
premise.

The seven facts:

| # | Fact | Result |
|---|---|---|
| 1 | How far the floor's edge wobbles across the bay | 19.0 px at most from its own best straight line, 8.9 px rms, over 236 columns. Today's tolerance on this photo is 14.4 px, so the straightener leaves it. [measured] |
| 2 | What the label model called the bay's floor | Floor 56 %, **wall 26 %**, window 14 %, "step, stair" 4 %. The scan made of it: floor 60 % (it already gives the "step" patch back to the floor), wall 26 %, object 14 %. [measured: `training/<room>/auto/classes.png`, `labels.png`] |
| 3 | Where the depth puts it | **On the room's floor.** The bay floor's own plane is 0.7 degrees from the floor's; 94 % of its wall-labelled points lie within 45 mm of the floor's plane. The window rises straight from it: no upright surface in between. [measured: `storage/geometry/<room>.npz`] |
| 4 | Which step made the wobble | The label model's own outline. It split the bright bay floor into patches of floor, wall and window. No step dropped a wall, because there is none. The wall-labelled patches belong to no wall (they are not on a wall's plane) and are not given to the floor either, so they stay bare: that is the wavy edge. [measured] |
| 5 | Made or fixed by hand | The floor of `eb42e3d4445f4607` was fixed by hand on 2026-12-06 10:28 with one straight cut from (681, 856) to (1144, 973), snap off. That line is the **mouth of the bay**: it takes the whole bay floor out of the tiled area, 18 to 52 px in front of the automatic edge. A rescan never touches this room again. [read: `training/<room>/fixes/.../edits.json`] |
| 6 | The strip the depth check removes along the floor's edges | Small: 3 444 px in the whole photo, 1.9 px wide at the median, 5.7 px at the 95th percentile. The depth check is not the cause here. [measured] |
| 7 | The scan's seam against the upright planes' line | Not applicable at the bay: no two found surfaces meet there. For the side walls it is measured by the straight-edge probe (5.3b). |

**Which row of page one this is.** The third, and more than that: the wall is not in the
labels or the depth because it is not in the room. `MARBLE_LOW_WALLS` as the plan describes
it has nothing to find in this photo.

**What would repair this photo.** [measured, a read-only simulation] The scan already gives
floor-like *object* specks on the floor's plane back to the floor
(`layout.absorb_floor_specks`). It has no such rule for pixels the label model called
*wall*. Giving the floor every wall-labelled piece that no wall owns, that lies on the
floor's plane (45 mm) and that touches the floor:

| | Today | With those pieces given back |
|---|---|---|
| Wobble of the floor's far edge across the bay, max / rms | 19.0 / 8.9 px | 13.8 / 4.1 px |
| Bare floor between the tile and the window frame's foot, median / max | 17.8 / 38.1 px | 9.5 / 19.5 px |

13.8 px is inside today's tolerance (14.4 px), so the straightener the app already has would
then draw that edge as one line along the window's foot. No object pixel is touched: the
pieces are wall-labelled, and the window keeps its own outline and margin. In the whole
photo the rule moves four pieces, 3 574 px, all at the floor's edge (three in the bay, one
at the foot of the wall right of it).

This is a simulation on the stored label map, not a build. The fix, its tests and its gate
are A2's next step, behind a switch that is off.

**The decision this leaves with the owner.** The app can tile the bay's floor up to the
window (what a tiler would lay, and what the simulation shows), or stop at the bay's mouth
as the owner's hand cut did. No automatic rule can know the second: the bay's floor is
floor. The fix above does the first. Stopping at the mouth stays a hand cut, which already
works.

## 2. The two rooms of F9

**How it was traced.** Both rooms were scanned again in memory from their frozen photo and
depth points, with the label model and SAM as an upload runs them, step by step in the order of
`pipeline/scan.py: scan_room` (lines 311-330). After every step I counted the pixels that the
person's truth calls wall *and* the label model called wall, and that the walls still hold.
Then each suspect step was switched off alone, and the whole scan run again. Nothing was
written outside `backend/storage/diag/a2-trace/`. [measured]

**The reproduction holds.** Today's scan gives exactly the benchmark's numbers: wall IoU 0.594
and 40.5 % missed for `c096dcf65c3143b2`, 0.729 and 27.0 % for `2c9ebe195b504b40`, and the same
missed pixels to the pixel (256 869 and 191 792). Together the two rooms hold 39 % of all the
missed wall pixels the benchmark charges to the steps after the label model (1 148 408 in 36
rooms). [measured]

**The cause is not the suspect the plan named first.** In both rooms most of the wall is lost
when the wall planes are fitted, and the step inside that fit is the **merge** in
`layout._fit_walls` (`pipeline/layout.py` 409-423): two planes found separately are joined
when they are within 8 degrees and closer than max(150 mm, 4 % of the distance)
(`MERGE_DEG, MERGE_MM, MERGE_FRAC`, line 45; `_same_plane`, 390-392). In both rooms the plane
it joined to the wall was a real surface: a plaster box or column standing 107-119 mm in
front of the wall. `MAX_WALLS` cut nothing in either room, the label model missed 0.2 % of
the true wall, `refine_objects` took under 0.1 %. [measured]

### 2a. `c096dcf65c3143b2`: a plain bug, then two rules as designed

**The room.** A small bathroom under construction, bare plaster, 800 x 1067 px. On the right
wall stand a cistern box and a ledge over a boxed-in pipe, both about 120 mm in front of the
wall. The truth has 8 walls, all fixed by hand, the box's faces among them. The label model
called 99.8 % of the true wall "wall". [read: `meta.json`; measured]

| Step | Wall pixels still held | Taken by this step |
|---|---|---|
| The label model's output | 634 480 | |
| `fit_room_planes`: the wall planes and their pixels | 412 904 | **221 576** |
| `absorb_floor_specks` | 412 904 | 0 |
| `drop_furniture_walls` | 367 899 | **45 005**, all by the low-piece rule |
| `refine_objects` | 367 568 | 331 |
| `surface_alphas` (object cut, depth check, seams) | 377 611 | gives back 10 043 |
| `_surfaces` (quads) | 377 611 | 0 |

[measured: `a2-trace/trace.json`; every pixel counted has a depth point]

**The step that lost the wall.** The wall-plane search found three planes: the right wall
(1 194 mm from the camera, 26 155 points), the left wall, and the box with the ledge (1 074 mm,
11 151 points). The merge joined the right wall and the box: 3.5 degrees apart, 119 mm apart,
under the 150 mm limit. The plane it fitted to both is **neither**. It lies between them, at
1 147 mm, leans 3.8 degrees off upright, and holds 37 % of the wall's points and 28 % of the
box's. So the upper part of the right wall is kept, the lower part of it and the box fall
outside the leaning plane's band, and the strips of the leaning plane that do touch the floor
are below 900 mm, so `drop_furniture_walls` then takes them as "low pieces" (the 45 005).
[measured: `a2-trace/premerge.json`, `cf2.json`; read: `layout.py` 409-423, 1556-1576]

The 221 576 pixels split three ways: 176 171 on the right wall and the box (the merge), 41 437
on the left wall seen edge-on along the photo's left border (its plane has 3 002 points; a
wall needs 3 590, 5 % of all wall points: `MIN_WALL_FRACTION`, line 42), and 4 000 in small
strips. [measured: `a2-trace/analyze.json`]

| The scan with | Wall IoU | Missed | Missed, label right |
|---|---|---|---|
| nothing changed (today) | 0.594 | 40.5 % | 256 869 px |
| `MAX_WALLS` 20 | 0.594 | 40.5 % | 256 869 px |
| no `refine_objects` | 0.595 | 40.4 % | 256 600 px |
| no depth check | 0.653 | 34.2 % | 216 782 px |
| no `drop_furniture_walls` | 0.665 | 32.7 % | 207 350 px |
| **the merge fixed** (below) | **0.731** | **26.5 %** | 168 052 px |
| the merge refused, and no in-front rule | 0.893 | 9.0 % | 56 855 px |

[measured: `a2-trace/cf2.json`, `gate2.json`; pictures `c096dcf65c3143b2-steps.png` and
`c096dcf65c3143b2-v-*.png`]

Once the leaning plane is gone, the low-piece rule takes nothing more (with the merge refused:
0.730 with the rule and without it): its 45 005 pixels were a side effect of the leaning plane. What is still missing then is the box
and the ledge (now cut by the in-front rule, which works as designed, see 2b) and the edge-on
left wall (the 5 % minimum, working as designed on a wall seen almost end-on). [measured]

**Which row: a plain bug.** A merge exists to join one wall the search split in two. Here
it replaced a wall's own plane with a plane that explains 37 % of that wall's points.

**The smallest scene.** `Scene(yaw_deg=30, wall_z=1500.0, side_wall_x=-1500.0,
obj=(-300.0, 600.0, 1380.0, 1500.0, 400.0))`: a box 900 mm wide, 1 000 mm high, 120 mm deep,
against a back wall 1.5 m away. Relabel its OBJECT pixels as WALL (what the label model does
with a plaster box), `geometry(noise=0.004)`, `layout.fit_room_planes(labels, geo)`. The
test: the wall plane holding most of the back wall's pixels (`s.part == Scene.PARTS[0]`) is
within 1 degree and 15 mm of the true wall, and holds at least 98 % of those pixels.
Today it fails: the merge happens at 119.8 mm, the plane is at 1 458 mm and 5.2 degrees off,
and it holds 74.7 % of the wall. With the fix: 1 500 mm, 0.0 degrees, 99.7 %. The same box
with the wall at 5 m does not merge at all (120 mm is inside the search's band there), which
is why no test has seen this; at 2 m it merges too. [measured: `a2-trace/test_a2_box_merge.py`,
`synth.py`]

**The smallest fix.** In the merge, after `_refine` fits the joined plane: if that plane keeps
under 90 % of the larger part's own points, keep the larger part's own plane instead (the
joined points still count for the order by size). One condition. It moves scans, so like
any scan change it waits for your word.

- Over the 36 benchmark rooms the wall search merges 8 times. In 6 the joined plane keeps
  99.3 % or more of the larger part, so they take the same branch as today. It changes
  `c096dcf65c3143b2` (0.594 to 0.731) and `4c366313fc844257` (0.460 to 0.500, wall where the
  truth has none down from 131 602 to 105 516 px). `2c9ebe195b504b40` is unchanged to the
  pixel. No other room merges, so no other room can move. [measured: `census.json`,
  `gate2.json`; that the 34 other rooms keep their numbers is read from the code path, not
  from a full benchmark run]
- With the fix patched in by a test plugin (nothing in the repository changed), the pinned
  tests pass: `test_cabinet_labelled_wall_is_not_a_wall` and
  `test_wall_below_the_counter_height_is_not_tiled`, with all of `test_layout.py`,
  `test_scan.py`, `test_reference.py` (the reference images), `test_faces.py`,
  `test_level.py` (107 passed, 8 skipped), and
  `test_compose_reference.py`, `test_countertop_bugs.py`, `test_room_scale.py` (41 passed).
  [measured: `a2-trace/fix_plugin.py`]

**As built, later the same day (`MARBLE_WALL_MERGE_GUARD`, off).** The one condition above
was not enough. On all 36 rooms it lowered the floor of `4c366313fc844257` from 0.9924 to
0.9799: there the merge joins two slices of one wall that the depth map bent, and the larger
slice's own plane took a 731 px strip at the wall's foot. The guard therefore has a second
condition: the smaller part must stand clear of the larger part's plane (its nearest 5 % of
points more than 3 bands off: `MERGE_STEP_BANDS`). The box of `c096dcf65c3143b2` is 5 bands
off, the slice of `4c366313fc844257` 1.2. With both conditions, all 36 rooms scanned off and
on: 35 identical to the pixel, `c096dcf65c3143b2` wall 0.594 to 0.731, floor unchanged. So
the line above about `4c366313fc844257` improving no longer holds: that room is left as it
is. [measured: `a2-trace/bench36.json`]

One caution: `4c366313fc844257` is one of the twelve held-back rooms, and the number 3 was
set between it and `c096dcf65c3143b2`. For this switch that room is no longer an untouched
judge. [judgement]

### 2b. `2c9ebe195b504b40`: three rules working as designed on a room they do not fit

**The room.** A narrow bathroom under construction, 900 x 1200 px, a window at the end. On
the right wall: a column of plaster from the floor to the ceiling, 107-127 mm in front of the
wall, and a cistern box in front of it, about 190-215 mm in front of the wall. The truth has 5
walls fixed by hand and counts the column and the box as wall. The label model called 99.8 %
of the true wall "wall". [read; measured]

| Step | Wall pixels still held | Taken by this step |
|---|---|---|
| The label model's output | 712 377 | |
| `fit_room_planes` | 564 126 | **148 251** |
| `absorb_floor_specks` | 564 126 | 0 |
| `drop_furniture_walls` | 520 949 | **43 177**: 43 040 the box's plane dropped whole, 137 a low piece |
| `refine_objects` | 520 664 | 285 |
| `surface_alphas` | 520 585 | 79 (6 807 taken, 6 728 given back) |
| `_surfaces` | 520 585 | 0 |

[measured: `a2-trace/trace.json`]

**The steps that lost the wall, in order.**

1. *The merge* (`layout.py` 409-423) takes the column: 129 640 px. The search found it
   (1 010 mm, 11 301 points), parallel to the right wall (1 117 mm) within 0.8 degrees and
   107 mm in front of it, so it was joined to the wall. The joined plane is the wall's own
   (it keeps 99.3 % of the wall's points and none of the column's), so this is the merge
   doing what it was written to do, on a column it cannot tell from a split wall.
2. *The in-front rule* of `drop_furniture_walls` (`layout.py` 1534-1541) takes the box:
   43 040 px. Its plane stands in front of the right wall (the wall's points 215 mm behind
   it), and the wall rises more than 300 mm higher (median heights 1 214 and 717 mm), which
   is exactly the "cabinet labelled wall" the rule removes. The truth calls 98.9 % of it wall.
3. *`MAX_WALLS` = 4* (line 40) is waiting behind both: with the column and the box each a
   plane, the room has five walls, and the fifth is cut. [measured: `cf2.json`]

The rest: 13 011 px on the left wall at the photo's edge lie 14-15 mm off that wall's plane;
the wall is 357 mm from the camera, so the band (3 % of the distance) is 10.7 mm. That is
depth noise on a very near wall, not a rule. [measured: `analyze.json`; judgement on the cause]

| The scan with | Wall IoU | Missed | Missed, label right |
|---|---|---|---|
| nothing changed (today) | 0.729 | 27.0 % | 191 792 px |
| `MAX_WALLS` 20 | 0.729 | 27.0 % | 191 792 px |
| no `refine_objects` | 0.728 | 27.0 % | 191 463 px |
| the c096 fix | 0.729 | 27.0 % | 191 792 px |
| no in-front rule | 0.780 | 21.8 % | 154 890 px |
| no depth check | 0.793 | 19.9 % | 141 507 px |
| the merge refused | 0.883 | 11.4 % | 80 761 px |
| the merge refused, `MAX_WALLS` 6, no in-front rule | 0.937 | 5.8 % | 41 136 px |

[measured: `cf2.json`, `gate.json`, `gate2.json`; pictures `2c9ebe195b504b40-*.png`]

"No depth check" gains by laying the right wall's tile over the column's side and the near
left wall's patches: the first is the wrong plane's grid on a face, so the check is right
there. [measured: `2c9ebe195b504b40-cf-no_depth_gate.png`; judgement]

**Which row: rules working as designed on a room they do not fit.** The label model named the
column and the box as wall; the depth has them as their own planes. Our rules removed them.

**What would separate this room from the rooms the rules were written for.**

- *The in-front rule.* Over the 36 rooms it drops 4 planes today. The 3 it drops rightly
  (the truth calls at most 11.5 % of them wall) stand 376, 848 and 3 376 mm in front of the
  wall behind them; the wrong one, this box, 215 mm. A floor of 300 mm on that distance
  (dropped only if the wall behind lies at least 300 mm behind it) keeps this box, drops the
  other three, and the pinned tests pass with it (the test's cabinet stands 1 370 mm in front
  of its wall [read: `tests/test_layout.py` 321]): `test_layout.py`, `test_reference.py`, `test_scan.py` 74 passed, 8 skipped,
  and the four `drop_furniture_walls` tests with both patches together. A boxed-in cistern
  or pipe is 100-250 mm deep; a kitchen cabinet 300-600 mm. The margin on this benchmark is
  thin: 215 against 376. [measured: `drops.json`, `front_plugin.py`; judgement on the depths]
- *The merge.* No simple number separates the column. In 7 of the 8 merges over the 36
  rooms the smaller part lies off the joined plane (at most 4 % of its points on it): the
  merge nearly always throws away a parallel surface 50-132 mm from a wall, not half of a
  split wall. Keeping those surfaces apart helps this room (0.729 to 0.883) and hurts
  others: `8797535e24054450` 0.994 to 0.963, `4568ccfb02604095` 0.746 to 0.666. [measured:
  `census.json`, `gate.json`] What could separate them [judgement, not measured]: a real
  step shows a jump in depth along the border it shares with the wall, and is one solid
  piece in the photo; a slice of a bent depth map does neither. `faces._is_step` already
  makes that test for a clad object's faces.
- *`MAX_WALLS`.* Four walls is too few for a bathroom with a column and a box; raising it
  only matters once the two rules above keep them.

### 2c. What this means for A2

- The merge bug (2a) is the plain bug the plan asked for. Its fix is small and moves two
  benchmark rooms, both up. It does not give back the box in `c096dcf65c3143b2`: that box
  then meets the in-front rule, as in 2b.
- `layout.drop_furniture_walls`' low-piece rule, the plan's first suspect, removed nothing
  that was not already the merge's damage. The pinned test that guards it is not touched by
  anything here.
- The box and the column are F9's real content in both rooms: the customer wants them tiled,
  the label model said wall, the depth has them, and two rules (the merge and the in-front
  rule) remove them. The app already has a way to tile them by hand ("This is a box or
  pillar: tile every side"). Keeping them automatically needs the 300 mm floor (thin
  margin) and a step test for the merge; both change which walls appear, so they belong
  behind a switch like `MARBLE_LOW_WALLS` and the benchmark gate, on your word.
- Not verified: a full 36-room benchmark with either change (the census and the code path
  say only the rooms listed can move); the room types outside this benchmark.

Files (all under `backend/storage/diag/a2-trace/`, nothing else written): `trace.py` and
`trace.json` (the steps), `premerge.py`/`premerge.json` (the merges), `analyze.py`/
`analyze.json` (the lost pieces' planes), `cf2.py` with `cf2.json`, `gate.json`, `gate2.json`,
`census.json` (the variants and the merges in all 36 rooms), `drops.py`/`drops.json` (the
in-front rule's drops), `synth.py` and `test_a2_box_merge.py` (the smallest scene),
`fix_plugin.py` and `front_plugin.py` (the two changes, patched in for the tests only),
`*-labels.npz` (the label model's output for the 36 rooms), `*-masks.npz`, the logs and the
pictures (`*-steps.png`: green tiled, red lost at the plane fit, magenta lost in
`drop_furniture_walls`; `*-v-*.png` and `*-cf-*.png`: green tiled, red missed, blue extra).
