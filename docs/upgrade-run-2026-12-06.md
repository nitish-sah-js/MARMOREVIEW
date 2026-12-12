# The upgrade run: record

The run of `docs/research-upgrade-plan.md`, approved by the owner on 2026-12-06 ("approved,
start with the plan"). This file is the run's memory: what started, what ended, what was
decided on the way. One line per event, newest last.

## Standing facts

- Tree: branch `tile-scan`, project HEAD `1714e5c`. **No commits** (the owner's standing
  rule; decision D5 is unanswered). The restore point is the shadow history:
  `./.superpowers/g log` (commit `d602e95`, the tree as the run found it).
- No switch is turned on by this run. No scan in `backend/storage/` is rewritten.
- Photos and crops stay on this machine. Crops live in `backend/storage/diag/` and are
  deleted after the gate they were made for.
- The GPU is shared: every job that loads a model holds `backend/storage/diag/gpu.lock`.

## Rulings (decisions made for the owner while the run went on)

1. **The "low wall" fix is replaced.** The first hour found no low wall in the owner's
   window photo: it is the bay's floor, which the label model partly called wall. A2's fix
   for that photo is therefore "give the floor back the wall-labelled pieces that lie on the
   floor's plane and that no wall owns", behind a new switch `MARBLE_FLOOR_RECLAIM`, off.
   `MARBLE_LOW_WALLS` is not built. Why: it is the same kind of repair A2 allows (a plain
   gap in our own steps, behind a switch, no object pixel touched), and it is the one that
   serves the owner's rule on the owner's photo. Cost if wrong: one unused switch.
2. **A new scan-time switch is added to the three reference harnesses' `SWITCHES` tuples**
   (`scripts/freeze_reference.py`, `tests/test_reference.py`,
   `tests/test_compose_reference.py`), which the plan's file list for A2 does not name. Why:
   without it a local setting could move a reference image. Cost if wrong: three one-word
   additions to revert.
3. **The census (A4) and the trace (A2) ran beside the first hour's write-up**, not after
   it. Both are read-only. Nothing was built before the first hour's result was written.

## Events

- 2026-12-06 05:55 UTC. Approved. Baseline: backend suite started.
- 06:00. First hour done: `docs/trace-dropped-walls-2026-12-06.md`, section 1. No low wall;
  page one's box updated.
- 06:01. Started: A2 trace of `c096dcf65c3143b2` and `2c9ebe195b504b40` (Opus, read-only);
  A4 census (Sonnet, read-only).
- 06:03. Started: A1 the benchmark (Opus), A3 the licence lock (Sonnet), A2's fix
  `MARBLE_FLOOR_RECLAIM` (Opus). All three write nothing under `backend/` until the
  baseline suite has finished.
- 06:06. A5 done by the main session: `docs/wall-rule-proposal-2026-12-06.md`. Pick: leave
  the walls as they are for now; one candidate rule catches 4 of 9 unwanted walls but
  rests on four examples and has no explanation.
- Noted: the owner's server (port 8000, started 10:14 local) holds 4.2 of the 6.1 GB GPU.
  It is left running. GPU jobs of this run are slower for it, and the per-step timing run
  of A1 is owed until the card is free.
- 06:07. Baseline: the whole backend suite, before any edit of this run: 641 passed, 8 skipped, 2 xfailed in 555.98s (0:09:15)
- 06:13. **A3 done** (Sonnet built, the main session read the diff and re-ran its tests:
  133 passed across `test_labels.py`, the doc tests, `test_names.py`, `test_layers.py`;
  the agent's own run of `freeze_reference.py --check`: the references match).
  `MARBLE_LABEL_FALLBACK=off`: SegFormer is never loaded, as the fallback or as the chosen
  model. Ten new tests, seen to fail first (11 failed before the change). The value is
  read at each model load and then kept for the life of the server, so it must be set
  before the server starts. Still owed for A3: the whole suite at the end of Part A.
- 06:16. **A4 done** (Sonnet looked at all 36 rooms; the main session checked two of its
  pictures against its rows and they agree): `docs/census-skirting-2026-12-06.md`. One sure
  skirting (`804ae57c18234dda`, the floor's own material, about 100 mm), one probable, 29
  none, 5 cannot tell. No skirting is labelled an object, so D10's collision does not occur
  in this set. Nine rooms show a bare strip or an overlap at a wall's foot; none of the nine
  has a skirting. Consequence: the floor-line stage (5.3) is not worth building on this
  evidence. The census pictures were deleted from `storage/diag/`.
- Not settled by A4: `docs/flaws.md` section 10 names two crops without room ids; the step
  that puts a skirting's edge where it is could not be traced from stored files.
- 06:27. **A2's trace done** (Opus, read-only; the main session read section 2 of
  `docs/trace-dropped-walls-2026-12-06.md`). Both rooms reproduce the benchmark to the
  pixel. The step is one nobody had named: the **merge** inside `layout._fit_walls` (two
  planes within 8 degrees and 150 mm are joined). `c096dcf65c3143b2`: a plain bug, the
  joined plane fits neither the wall nor the plaster box in front of it (it keeps 37 % of
  the wall's points). Proposed fix, one condition: where the joined plane keeps under 90 %
  of the larger part's points, keep the larger part's own plane. Wall IoU 0.594 to 0.731
  there, 0.460 to 0.500 in `4c366313fc844257`, no other room merges that way; reference
  images and both pinned tests pass with it patched in. `2c9ebe195b504b40`: three rules
  working as designed on a room they do not fit (a plaster column and a cistern box the
  truth counts as wall); no safe one-line fix, a 300 mm floor on the in-front rule's gap
  would keep the box with a thin margin (215 mm against 376 mm for the three right drops).

## Rulings, continued

4. **The merge fix is built behind a switch, off** (`MARBLE_WALL_MERGE_GUARD`), not turned
   on as a bug fix. Why: page one promises that nothing a customer sees changes when the
   building is done, and this fix changes the walls of newly scanned rooms. Cost if wrong:
   the owner turns one more switch on.
5. **Nothing is built for `2c9ebe195b504b40`.** The rules there work as designed and the
   one candidate number has a thin margin. It goes to the owner as a choice.

## Events, continued

- 06:50. **A2's fix for the owner's photo is built** (`MARBLE_FLOOR_RECLAIM`, off; Opus
  built it, the main session read the code and re-ran: switch off 226 passed and the
  references match; switch on 127 passed, the pinned tests among them). The rule: a
  wall-labelled piece becomes floor only when it lies on the floor's plane, is level by two
  tests, touches the floor, has 25 or more depth points, and no wall rises from it. Never an
  object pixel. 23 new tests.
  - The owner's room, the floor's far edge across the bay, distance from its own best line
    (max / rms, px): scan 18.9 / 8.1 off, 12.7 / 3.3 on; **drawn 18.7 / 6.5 off, 2.2 / 0.8
    on** over columns 829-1058.
  - The 36 benchmark rooms: one room changes, `0994311656544cae` (the same photo): floor
    IoU 0.9907 to 0.9855, because its truth was cut at the bay's mouth. No other room gives
    the rule a single pixel. Gate (no IoU down by more than 0.01): passes.
  - Owed: the whole suite; the same gate on A1's rebuilt benchmark; the pictures to the
    owner (they are on this machine: `storage/diag/floor-reclaim/`).
- 06:52. Started: the merge fix for `c096dcf65c3143b2` (`MARBLE_WALL_MERGE_GUARD`, off), by
  the agent that traced it.

## Rulings, continued

6. **The 3 px line for the owner's photo is read over columns 829-1058, not 822-1058.**
   Why: my first window took in seven columns of the bay's left pier, where the floor's
   edge turns a real corner; with the switch off those columns are the same. Over the full
   822-1058 the drawn edge is 11.8 px from one line, all of it that corner. Cost if wrong:
   the corner at the pier is rougher than it should be and nobody measured it.
7. **The benchmark's truth for `0994311656544cae` is left as it is.** The rule "loses"
   0.005 there only because the person cut the floor at the bay's mouth. Whether the bay
   is floor is the owner's open choice; the truth is not edited to make a gate look better.

## Events, continued (2)

- 07:05. **A1 done** (Opus built; the main session read the moved function and re-ran
  `test_benchmark.py`, `test_compose_reference.py`, `test_script_imports.py`, `test_names.py`,
  `test_layers.py` and the doc tests: 135 passed). `docs/benchmark-2026-12-06.md` is the
  baseline. IoU is identical to 2026-12-01 in every room (floor 0.9261, wall 0.8098,
  countertop 0.5912) and a second run matched to the last digit. The holdout is twelve
  rooms in `backend/scripts/benchmark_holdout.json`; the export and the fine-tune leave
  them out. The room view's outlines are one function, `drawing.drawn_outlines`, used by
  the compose and the benchmark. The agent's own full suite: 711 passed, 8 skipped,
  2 xfailed. Owed: per-step timing (the GPU was not free).
- A finding of A1's new measure: where the drawn floor meets a drawn wall, one pixel row is
  less than half tiled in 29 of 31 rooms (a hairline, median 0.70 of the seam against 0.04
  in the scan). Cause as read: floor and walls are straightened separately. Not fixed; it
  is 5.3a's and 5.3b's ground.
- 07:08. Started: the straight-edge probe (5.3b), read-only.

## Rulings, continued (2)

8. **The probe is built by Opus, not Sonnet as the plan's table says.** Why: its definitions
   (what counts as wobble, what is across an edge, which step caused it) decide whether a
   stage of three to four days is built, and A1 showed how subtle such definitions are.
   Cost if wrong: some extra model cost.

## Events, continued (3)

- 07:12. Started: A2's gate for `MARBLE_FLOOR_RECLAIM` on A1's rebuilt benchmark (all 36 rooms,
  switch on, against today's run with it off).
- 07:12. Started: the skirting stage's two parts that touch no shared file: its geometry
  module with tests (Opus: `pipeline/skirting.py`, `pipeline/room_edges.py`'s `on_plane`)
  and the room view's checkbox and link (Sonnet, `frontend/` only; it may not run a build,
  because the owner's running server serves `frontend/dist`).

## Rulings, continued (3)

9. **The skirting's module and its browser files start before the probe's verdict; its
   wiring into the compose does not.** Why: the plan builds the skirting whatever the probe
   says, lets the module and the browser files run side by side, and keeps it serial with
   the straight-edge stage only because both edit the compose. Cost if wrong: none to the
   order of the compose's edits; some rework if the straight-edge stage's design wants
   `on_plane` shaped differently.
10. **No frontend build during the run** (`npm run build` rewrites `frontend/dist`, which
   the owner's server on port 8000 serves at once). Type-check and vitest only. The build
   and the real-browser check run at the stage's gate, against a copy.

## Events, continued (4)

- 07:13. **The merge fix is built** (`MARBLE_WALL_MERGE_GUARD`, off; Opus built it, the main
  session read the branch in `_fit_walls`). The one-condition rule failed its own gate
  (`4c366313fc844257` floor 0.9924 to 0.9799: two slices of one bent wall), so it has a
  second condition: the smaller part must stand more than 3 bands clear of the larger
  part's plane. All 36 rooms off and on: 35 identical to the pixel, `c096dcf65c3143b2` wall
  0.594 to 0.731. Six new tests, three seen to fail first. The trace document carries the
  correction.
- Noted against it: the number 3 sits between a tuning room (5 bands) and a **held-back**
  room (1.2 bands). The holdout cannot judge this switch cleanly on that room.
- 07:13. Started: the whole backend suite after Part A's edits (without the two test files
  being written right now), then the scan tests with both new switches on, then the
  reference check.
- 07:14. **A2's gate for `MARBLE_FLOOR_RECLAIM` on the rebuilt benchmark: passes.** All 36
  rooms, switch on (`results/20261206-124302.json`) against off (`20261206-120856.json`).
  35 rooms: every number identical. One room moves, `0994311656544cae` (the owner's photo,
  a held-back room): floor IoU 0.9907 to 0.9855 (its truth stops at the bay's mouth), wall
  unchanged, the pale rim around objects down from 3 428 to 3 032 px per megapixel in the
  room view, the drawn floor's outline slightly nearer the truth's.
- **One number against it, looked at:** in that room the scan's own floor mask gains 180 to
  194 px that the label model had called object (the window), 4 px inside its outline at
  the median, 9 at most, in two pieces on the dark rubble strip at the frame's foot
  (rows 868-883). In the floor **as the room view draws it** the count is the same off and
  on (11 px). Read from the labels: those pixels leave "object" in both runs (off: wall, on:
  floor), so an existing later step redraws the window's outline there; with the bay now
  floor, what it gives up goes to the floor instead of to a wall nobody owns. [measured: the
  counts and labels; judgement: that the step is `refine_objects`.] So "the rule never
  touches an object pixel" is true of the rule and not of the whole scan with the rule on.
  It reaches the editor's starting outline, not the room view. Left as a known limit, to be
  said to the owner with the switch's numbers.
- 07:16. **The skirting's browser part is built** (Sonnet; the main session re-ran: 31 files,
  196 tests pass, 184 of them today's and unchanged; `npx tsc -b` clean; read the link and
  the request). The checkbox shows only after the server answers "on" or "off", so against
  today's server it never shows. No build was run. Owed: an Opus read of the diff with the
  stage's review, and the real browser at the gate.
- 07:26. **Part A's whole-suite check: 712 passed, 8 skipped, 2 xfailed** (baseline 641; no
  failure), run after the last Part A edit, without the two test files then being written
  (`test_skirting.py`, `test_edge_probe.py`). `freeze_reference.py --check`: the references
  match. The scan tests with **both** new switches on: 195 passed, 2 xfailed.
- **Part A stands as: A1 done (timing owed until the GPU is free), A2 done (trace; two fixes
  built, both off, both through their gate), A3 done, A4 done, A5 done.**
- Shadow snapshot `da92cf0` (Part A done; the project's own history is still at `1714e5c`).
  Page one of the plan carries Part A's result as a table.
- 07:37. The skirting module's agent and the probe's agent were stopped by the account's
  five-hour usage limit (it reset at 08:00 UTC). The run stood still for half an hour.
- 08:07. The owner said "continue". Both agents were resumed from their own transcripts;
  nothing on disk had moved in between.
- 08:12. **The skirting's geometry module is built** (Opus; the main session read the safety
  test and re-ran: `test_skirting.py` with the three reference harnesses and the name and
  layer tests, 133 passed, 8 skipped; `freeze_reference.py --check`: the references match).
  `pipeline/skirting.py` (`foot`, `band`, `under`), `pipeline/room_edges.py` (`on_plane`),
  28 tests, `Scene(skirting_mm=...)`. A wall's foot is closed along the wall's own uprights,
  only onto pixels whose depth says "this wall" and that nothing blocks. A stand-in without
  those checks put 5 574 pixels on a box; the module puts none. Not wired into the app: that
  waits for the probe's verdict.

## Rulings, continued (4)

11. **Test 7's "zero band pixels on the box" is read as "the skirting adds none".** Why: on
    a box the label model calls *wall*, today's scan already lays 554 px of the wall's own
    alpha on the box (up to 5.7 px in), and 30 px on a leg thinner than the depth grid. The
    skirting cannot know those are wrong; it adds no pixel there (tested), but a band drawn
    over them shows floor tile where wall tile shows today. Cost if wrong: on such a box a
    thin strip changes from the wall's tile to the floor's. It goes to the owner with the
    stage's gate.
12. **`on_plane` has one argument more than the plan's sketch** (`beside`: planes whose
    points may share a grid cell with the wall's, the floor and the neighbouring wall).
    Without it a foot stops one grid cell short of the floor line and the band's bottom
    edge is ragged.

## Events, continued (5)

- 08:20. **The straight-edge probe is done, and it says park** (Opus built and ran it on the 24
  tuning rooms; the main session read `docs/edge-probe-2026-12-06.md` and two overlays).
  Of the outline length that still wobbles more than 3 px in the room view, **11.1 %** lies
  where the stage's rules allow a repair (another found surface, or an opening); the plan's
  line is one third. 71 % lies beside things the scan holds to be objects, 17.5 % beside
  wall or floor labels no surface owns. Every way of counting points stays under a third
  (13.0 % at 1 px, 17.4 % per outline, 22.1 % with arcs); only counting whole stretches per
  outline crosses it, and that count charges straight seam beside a notch. Three rooms hold
  71 % of the repairable length; in one of them (`6d5a1b02722a48d3`) the "openings" are
  the gaps of a window grille. Without wall-against-wall seams, which the stage would leave
  to `corner_seams`, the share is 4.9 %. The straightener itself causes 1 % of the wobble.
  The owner's window room, scored apart: 82 px of wobble, all beside objects, none repairable.
- **Stage 5.3b is parked** by the plan's own kill rule. Nothing of it is built:
  `MARBLE_STRAIGHT_EDGES` does not exist. The probe (`scripts/edge_probe.py`, 14 tests) and
  its table stay. The overlays were deleted; the numbers are in
  `storage/diag/edge-probe/edge-probe.json`.
- 08:20. Started: the skirting's wiring into the compose (the same Opus agent, phase 2).
- Noted from the probe's agent: one of its commands tried, by mistake, to search
  `.env.local`. The permission check refused it and nothing was read. The rule held.

## Events, continued (6)

- 08:55. The skirting's wiring agent was interrupted once (not by the main session) and
  resumed from its transcript.
- 09:12. **The skirting's wiring is built** (Opus; `MARBLE_SKIRTING`, off). The main session
  read the compose's diff and `drawing.drawn_room`. Its own checks: 338 passed, the
  references match. The foot, band and floor closure run in `drawing.drawn_room`, which
  the compose and the benchmark both call; with the switch unset it runs today's code
  verbatim. Its tests caught two real bugs on the way (the floor closed sideways onto a
  box: 21 px; 2-3 px of old skirting left at a corner), both fixed with a test.
- 09:12. Started: the whole backend suite; an Opus read of the browser diff (Sonnet's work);
  the gate on six real rooms through the real HTTP API, on a private copy of the storage
  (`storage/diag/skirting-gate/`: two servers, port 8010 with the switch on, 8011 as
  today, a throwaway admin that exists in the copy only, an empty settings file);
  a fresh agent reading the crops with no account of what was built.
- First numbers from the gate (six rooms, floor dark, walls light blue): with the switch
  unset a request saying `skirting: false` changes 0 px; floor-only with the skirting off
  is today's image (0 px); wall-only with it on is today's image (0 px). Compose time,
  measured while the test suite was running: **on is 23 to 45 % slower than today** (the
  gate allows 20 %), off 5 to 20 %. To be measured again on an idle machine.
- Seen by the main session on two crops: with the skirting on, a thin light line runs
  along the band's bottom, between the dark band and the dark floor. Read as the wall
  tile's own light grout joint at the floor line showing through the band's soft bottom
  edge [judgement, to be confirmed by the fresh reader].
- 09:17. **The skirting fails its gate on real rooms (first attempt).** A fresh agent read the
  crops of six rooms with no account of the build, and the main session confirmed two of
  them by eye (the owner's own room among them). With the skirting on: the band runs 45 to
  65 px past corners and the two walls' bands step there (4 rooms); a 1-2 px light line
  lies between band and floor in every room, and 8 to 13 px of wall tile under the band in
  two; a band floats on a wall seen through a doorway and one crosses a door opening; the
  largest wall of one room has no band. With it off: a saw-tooth foot on one wall. And a
  compose with it on is 23 to 45 % slower (20 % allowed; measured under load). The ray-cast
  tests did not show any of this. Sent back to its builder as fix round 1 of at most 2
  (the plan's rule), each cause to get a failing test before its fix.
- 09:17. The Opus read of the browser diff: no bug; two places where a one-line regression
  would stay green (which kinds show the checkbox, tested only at component level; the
  reset to "on" after a new photo or Start over). Sent to the Sonnet agent as tests to add.
- 09:19. The whole backend suite with the skirting wired in, as first built: **783 passed, 8
  skipped, 2 xfailed**, no failure; `freeze_reference.py --check`: the references match.
  With the switch unset nothing a customer sees has moved. This says nothing about the
  gate, which the real rooms failed; the suite runs again after the fix round.
- 09:21. The browser part's four test gaps are closed (Sonnet; re-run by the main session:
  200 frontend tests pass, type-check clean). No source file changed: all four new tests
  passed on the code as built, and three were shown to fail when the code was broken on
  purpose. Left as is: the reset in `startOver` is redundant (a new room can only come
  through `onPhoto`, which resets too).
- 10:43. **Skirting, fix round 1 done** (Opus; the main session looked at the owner's room's
  new crop: the overshoot past the corner, the dashed line under the band and the
  saw-tooth foot are gone, and the band meets at the corner). Causes found and each fixed
  with a test that failed first: bands were drawn after every wall, so one ran on under the
  next wall's corner strip; wall and band ended on one soft edge, which let the wall's tile
  through; a far wall's frame missed the photo's seam by 61 to 98 mm (such a wall is now
  drawn as today); a band stood where no wall rises above it (the French door). Walls with
  no band turned out to be clad box faces, which the plan leaves without one.
- Still open after round 1: a notch in the band beside low objects (a regression of the
  door fix: 2a43, 1f75); a sliver of band on a wall seen edge-on, lit differently (804a);
  time, on against today: +22, +32, +18, +25, +24, +13 % (20 % allowed), in-process best of 3.
- 10:43. Started: fix round 2, the last the plan allows.
- 10:53. The browser gate is prepared while fix round 2 runs: a temporary dev-server config
  (`frontend/vite.gate.config.mts`, port 5183, proxying to the gate's backend; nothing is
  built into `frontend/dist`; deleted when the gate ends) and a headless-Edge script
  (`storage/diag/skirting-gate/browser.cjs`). A dry run against the FIRST build, to check
  the script only: an old link opens with the skirting on and sends `true`; unticking sends
  `false` and writes `&skirting=off`; a reload keeps it off and its first compose sends
  `false`; ticking again sends `true` and the link is the old one again. This is not the
  gate: it runs again on the final code, and a fresh agent reads the screenshots.
- 11:35. **Skirting, fix round 2 done** (the last the plan allows). The notch in 2a43 was not an
  object: a narrow return wall with a misfitted plane had its corner seam drawn 40 px into the
  back wall; a band now stays where the depth says its own wall is. No rule was found that
  separates the edge-on sliver (804a) from a legitimately short wall: left. Time: one mask
  pass for the floor, a prefilter in the foot's walk, no render for an empty band.
- 11:35. The six rooms again on the final code, through the real HTTP API on a quiet machine
  (`storage/diag/skirting-gate/final/`). Switch unset and `skirting: false` sent: 0 px on six
  rooms. Floor-only with it off: 0 px. Wall-only with it on: 0 px. **Compose time, on against
  today: +31, +20, +23, +13, +20, +23 %** (off: +4 to +9 %). The gate allows 20 %: **missed
  on three rooms** (the builder's in-process best-of-5 said +22, +23, +23, +10, +17, +19).
  What is left is 0.08 to 0.11 s per band inside `render.py`'s full-image passes, which the
  stage may not change, and 0.14 to 0.19 s in `drawn_room`.
- 11:35. **The browser gate on the final code** (headless Edge, the real app through the dev
  server, room eb42): an old link opens with the skirting on and sends `true`; untick sends
  `false`, the answer is "off", the address gains `&skirting=off`; reload keeps it off and the
  first compose sends `false`; tick sends `true` and the address is the old one. The only
  page error is the missing favicon (404 today too). Screenshots in `browser/`, being read by
  a fresh agent. Seen by the main session: in the Adjust panel the checkbox and the word
  "Skirting" sit at opposite ends of the row.
- Seen by the main session on `final/8e02...-on.png`: the band stands on the back-right
  walls only; the whole left half of the room (walls the customer clad as a box, which the
  plan leaves without a band) has the wall tile down to the floor. Half a room with a
  skirting reads as a fault.
- 11:35. Started: the whole backend suite on the final code; the benchmark with
  `MARBLE_SKIRTING=on` under the GPU lock; a fresh agent on the final crops and screenshots.
- 11:37. Fixed by the main session, one line of `frontend/src/styles.css`: the Skirting
  checkbox was stretched by the global `input { width: 100% }`, so the box and its word sat
  at opposite ends of the row. Seen in the browser screenshot before and after
  (`browser/panel-crop.png`); the browser gate re-run gives the same answers; 200 frontend
  tests pass, type-check clean. jsdom has no layout, so no unit test can hold this.

## The skirting's gate: the verdict (11:39 UTC)

**Stage 5.3a is parked as built: `MARBLE_SKIRTING` exists, is off, and stays off.** Two fix
rounds were used (the plan allows two); the gate is missed on three of its six lines.

| Gate line (plan 5.3a) | Result |
|---|---|
| Reference images with the switch off | **Met.** Identical; and on six real rooms the picture is today's to the pixel, also when the request says `skirting: false`. |
| Object eroded, not up in any room | **Missed, one room.** Benchmark with the switch on (`20261206-170821.json` against `20261206-120856.json`): 35 rooms unchanged, room 4c366313fc844257 from 873.6 to 881.8 px per megapixel (more tile on an object). Median unchanged (70.0). |
| Gap and climb: median down, no room worse | **Half.** Gap: median 0.699 to 0.101 px, 28 rooms better, none worse. Climb: median 0.129 to **0.272** px, 12 rooms worse, 1 better. The foot is closed onto the planes' line, which trades the gap for a smaller climb; the two together fall from 0.83 to 0.37 px. |
| Compose at most 20 % slower | **Missed.** +31, +20, +23, +13, +20, +23 % on six rooms through the real HTTP API on a quiet machine. |
| Crops read by someone who did not build it | **Half.** A fresh agent on the final build: no room worse than today; **3 of 6 better, 3 the same**. No band on furniture, none on a wall the floor does not reach, corners joined and at one height, no stray line. But in three rooms the band stands on part of the room only (8e02: a third of the wall foot; 1f75: the largest wall bare; 6995: the back wall only), which reads as half-done. Off: the wall's tile reaches the floor in all six. |
| The real app in a browser | **Met.** Old link opens with the skirting on; untick, reload and tick behave as specified (see above); a fresh agent read the four screenshots: the picture follows the checkbox in all four, nothing broken. |

Not measured: the benchmark scores the skirting "on" only; "off" (switch on, checkbox
unticked) was not scored on the 36 rooms, only seen on the six.

Why the band is partial, in the rooms where it is: (1) a wall the customer clad as a box
gets no band by the plan's own test 9, and in three of the six rooms such a box is a large
part of the room; (2) a wall whose frame misses its floor seam in the photo by more than
50 mm (seen through a doorway) is drawn as today; (3) a narrow return wall with too few
seam columns gets none.

- **Ruling 13:** the stage is parked after round 2 although no room looks worse, because
  the gate's numbers are the gate: one room gained tile on an object, the climb rose, and
  the time limit is missed. Nothing is loosened to pass it. Cost if wrong: the owner's
  rule (a skirting by default) waits for a decision that could have been taken today.
- **Ruling 14:** the benchmark's "off" mode was not scored (the script scores "on" only),
  and nothing was built to score it once the "on" run had settled the verdict. Cost if
  wrong: an "off" regression on a room outside the six goes unseen until the stage is
  reopened.
- **Ruling 15:** the Skirting checkbox's layout was fixed by the main session in
  `styles.css` (one line) instead of going back to its builder. Cost if wrong: none seen;
  checked in the browser screenshot.

What reopening it would take (not started): bands for clad boxes (the plan's test 9
forbids them today: the owner's call); the band's render cropped to its own box instead of
whole-image passes in `render.py` (the stage was not allowed to touch it); the one room
with more tile on an object traced to its pixels.

## End of the run (11:48 UTC)

- The whole backend suite on the final code, started after the last backend edit: **793
  passed, 8 skipped, 2 xfailed**, no failure (641 before the run); `freeze_reference.py
  --check`: the references match. Frontend: 200 tests pass, type-check clean (196 before
  the skirting's extra tests; no build was made, `frontend/dist` is as the owner's server
  found it).
- Cleaned up: the two gate servers and the dev server stopped; `frontend/vite.gate.config.mts`
  deleted; the private storage copy and every room picture of the skirting's gate deleted.
  Kept in `backend/storage/diag/skirting-gate/`: `gate.py`, `browser.cjs`, and `numbers/`
  (the gate's JSON rows of each round, the browser's answers, one crop of the Adjust panel
  with no room in it).
- Still on disk from Part A, with room pictures in them: `storage/diag/floor-reclaim/`
  (the owner's window room before and after) and `storage/diag/a2-trace/`. Kept so the
  owner can be shown them on his word; to be deleted after.
- Owed: A1's per-step timing of an upload. It needs the GPU alone, and the owner's own
  server held 4.2 of 6.1 GB through the whole run.
- The project's git is untouched: branch `tile-scan`, HEAD `1714e5c`, nothing committed,
  nothing pushed. The owner's server on port 8000 ran throughout and was never restarted, so
  it still runs the code from before the run; every switch built today is off.

## After the run: the owner's go-ahead (12:07 UTC)

The owner read the final report and said to go on with what is best for the project. Read
as his word for the recommendations just put to him, and for nothing beyond them:

- **Frontend built** (`npm run build`; 200 tests pass). `frontend/dist` now holds the
  Skirting checkbox's code; it shows nothing while the server's switch is off.
- **Committed** on `tile-scan` as `0767684`: the run's 47 files. Not pushed. The owner's
  own untracked files (`fall_image/`, `researchh/`, `docs/flaws.md`,
  `docs/benchmark-2026-12-01.md`) are left out.
- **A1's owed timing taken** with the GPU alone (the local server stopped for it): median
  seconds per room, depth 2.11, label 0.21, planes 0.34, objects 5.00, alphas 0.54, quads
  0.61, shading 1.60, drawn 0.57 (`20261206-173621.json`).
- **The local server restarted** on port 8000 in its own minimized window, started with
  `MARBLE_FLOOR_RECLAIM=on` and `MARBLE_WALL_MERGE_GUARD=on` in its environment. It answers
  and serves the new build. The two switches act when a room is scanned: rooms already
  scanned keep their scan (no rescan was run). Not verified from inside the running
  process; and they hold for this process only: to keep them, the two lines go into the
  settings file, which this run never reads or edits.
- **Ruling 16:** the switches were turned on in the server's environment, not by changing
  their default in `config.py`. Why: a changed default would reach the tests and could move
  a reference image, and the deploy's own settings should say what is on. Cost if wrong:
  the next server start without the two variables runs with them off again.
- Left as they were: `MARBLE_SKIRTING` (parked), `MARBLE_LABEL_FALLBACK` (a deploy sets
  it), the rescan of existing rooms, the room pictures under `storage/diag/`, any push.
