# The research papers against Marble Visualizer, and the upgrade plan

Date: 2026-12-06 · Status: **approved by the owner on 2026-12-06 ("approved, start with the
plan"). The run is under way; its record is `docs/upgrade-run-2026-12-06.md`.** The first
hour is done and changed one thing: the window photo has no low wall (see the box on page
one and `docs/trace-dropped-walls-2026-12-06.md`).
Version 2: rewritten after a red-team review by three independent reviewers (section 14).
Version 3: the owner's skirting rule added the same day (stage 5.3a, decision D3).
Version 4: the owner's straight-edge rule and the missed low wall added the same day (stage
5.3b, A2 widened, decisions D1, D2, D7 to D10), after a second discussion, a research round
and a second red team (section 14). That red team broke the first design of stage 5.3b and
found a safety hole in 5.3a; a third pass broke 5.3b's redesign. Stage 5.3b now starts with
a measurement on real rooms and is built only if that says a safe repair exists.

This file does four jobs: it says what the project is today, it compares every paper in
`researchh/` with it, it picks the approach, and it is the brief an implementation run would
follow. **Page one (section 0) is all you need to decide. The rest is reference.**

Every statement carries a mark, the way `docs/flaws.md` does:

- **[read]** read in this repository's code or docs on 2026-12-06 (the file is named).
- **[measured]** a number from a run written down in `docs/`.
- **[source]** read in a primary source on the web on 2026-12-05/06 (section 16 has the links).
  The pages were read through a tool that summarises, so every licence verdict here is a
  reading to be checked in the original, never a clearance.
- **[review]** a reviewer's reading of the code or data that I did not re-check line by line.
- **[judgement]** my own reasoning. Not measured, not in a paper.

## 0. Page one

**The answer in one sentence.** The best upgrade for this project is no new model: it is
running the SAM 2.1 you already have on zoomed-in crops and taking the floor line from the
photo, judged on a benchmark that is first repaired so it can tell better from worse; and
almost none of that should be built before your first sellers have seen the product.

**What a seller will see after this plan.** [measured] [judgement]

| If you approve | A seller in a demo sees |
|---|---|
| Part A (section 5.1) | Almost nothing different. Possibly walls that today go missing in two kinds of room, if the cause turns out to be a plain bug. |
| Part B, outlines (5.2) | A thinner pale rim around taps, legs and fixtures, and cleaner floor edges at openings. A 2 px gain, at the cost of a slower upload. Odds of passing its gate: under even. |
| Part B, floor line (5.3) | No bare strip and no floor tile climbing the wall where a skirting is. Only worth building if the census shows skirtings are common in your rooms. **The census of 2026-12-06 found one sure skirting and one probable in 36 rooms (`docs/census-skirting-2026-12-06.md`): on that evidence, not worth building.** |
| Straight edges (5.3b) | First a half-day measurement of where the wobble comes from, with nothing built. If it says a safe repair exists: where a floor, a wall or a worktop's back ends against another surface the app found, one straight line and sharp corners, also where the photo shows no line. Beside furniture, and beside anything the app takes for furniture, the edge stays as today: making it straight there would mean tile on the furniture or a bare strip. A worktop's front and the hole around a sink stay as they are. **Measured on 2026-12-06 and parked: 11 % of the wobble that is left lies where a safe repair exists, against the one third the plan asks for; seven tenths of it is the tile's edge going round things (`docs/edge-probe-2026-12-06.md`). Nothing of this stage is built.** |
| The low wall (inside A2) | A wall the app drops today, such as the low wall under a window, is found, tiled with the other walls and given its skirting. Only if the trace shows our own code dropped it, only in rooms scanned afterwards, never in a room somebody fixed by hand. |
| The skirting (5.3a) | A skirting cut from the floor's tile along the foot of the walls, and a *Skirting* switch in the room view that anybody with the room open can flip: off, the wall's tile runs down to the floor. In the room view only, not in the editor's preview. The stage a seller notices first, once its switch is on. **Result, 2026-12-06: built behind `MARBLE_SKIRTING` and parked, off. On six real rooms it never looks worse than today and looks better in three, but it misses its gate: up to 31 % slower (20 % allowed), more tile on an object in one benchmark room, and in three rooms the band stands on part of the room only.** |
| Part B, countertops (5.4) | Nothing yet. Two trials that will most likely end in "need more kitchens". |

The defects a seller notices first are different ones: a wall tiled that the customer does not
want (53 % of the wall's wrong pixels), a wall our own steps drop (31 %), and a worktop not
found in 4 of 12 kitchens. No paper fixes the first two. They are ours to fix and they are
cheap to look at, so they go first.

**Nothing a customer sees changes when the building is done.** Every new behaviour is built
switched off. After each stage you get its numbers and its before-and-after pictures. On
your yes, its default in the code becomes on, as one small change of its own. After that,
`MARBLE_STRAIGHT_EDGES=off` or `MARBLE_SKIRTING=off` in the server's settings and a restart
takes it away again, and no data is touched either way. Once the skirting is on, links
customers saved earlier open with the skirting too.

**What you will see on your own window photo.** [judgement] Not known yet, and I will not
promise it. My reading of your picture: the floor's edge is wavy there because the app
takes the low wall under the window for furniture, and it keeps tile away from furniture.
No safe straightening can fix that. What fixes it is the app finding that wall; then the
floor ends on the corner of two flat surfaces, and that line is straight already today.
Whether it can find the wall depends on seven facts about that room, which are the first
hour of work (section 5.1, A2). The three ways it can go:

| The first hour finds | Your window photo then shows |
|---|---|
| The label model called the low wall a wall and one of our own steps dropped it | With A2's fix, in a newly uploaded copy of the photo: the low wall tiled like the side walls, with its skirting, and the floor's far edge one straight line as in your own edit. |
| The label model itself called it a thing (a radiator, a cabinet) | No change at that edge from this plan. I come back to you with the picture and decision D10. |
| The wall is not in the labels or the depth at all | No change. "Add a missing wall" in the editor stays the way, as you did it. |

Either way the room you already fixed by hand stays as it is.

**Result of the first hour (2026-12-06).** [measured] It is the third row, and my reading
above was wrong. There is no low wall under that window: the glass goes down to the floor,
and the pale strip is the floor of the window bay. The depth puts it on the room's floor
(0.7 degrees apart). The edge is wavy because the label model called a quarter of that
bright floor "wall", and nothing gives such pieces back to the floor. A simulation of
giving them back brings the edge from 19 px of wobble to 14 px, inside what today's
straightener already draws as one line, along the window's foot. That fix replaces the "low
wall" one in A2, behind its own switch (`MARBLE_FLOOR_RECLAIM`), off. It tiles the bay's
floor up to the window. Your hand cut stopped at the bay's mouth instead; if that is what
you want, it stays a hand cut. The full table is in `docs/trace-dropped-walls-2026-12-06.md`.

**Result of Part A (2026-12-06).** [measured] Built and checked; nothing is switched on.
The whole backend suite passes after the last edit (712 passed; 641 before the run), the
reference images match, and the record is `docs/upgrade-run-2026-12-06.md`.

| Part | What came out |
|---|---|
| A1, the benchmark | Repaired: it scores the outlines the room view draws, knows which edges a person drew, and holds twelve rooms back. Scores identical to 2026-12-01 in every room. Baseline: `docs/benchmark-2026-12-06.md`. Per-step timing, GPU alone: about 11 s per upload (median), 5.0 s of it the object outlines. It found a one-pixel hairline of photo where the drawn floor meets a drawn wall, in 29 of 31 rooms. |
| A2, the dropped walls | The cause is a step nobody had named: two flat surfaces within 150 mm are joined as one wall. In one room that is a plain bug; its fix is built behind `MARBLE_WALL_MERGE_GUARD`, off: wall score 0.594 to 0.731 there, the other 35 rooms identical. In the second room three rules work as designed on a column and a cistern box; nothing is built, it is your choice. |
| A2, your window photo | `MARBLE_FLOOR_RECLAIM`, off. With it on, the floor's far edge across the bay is 2.2 px from one straight line in the room view, against 18.7 px today. 35 of 36 benchmark rooms identical; your photo's earlier upload scores 0.005 lower because its truth stops at the bay's mouth. Known limit: the scan's own mask gains about 190 px on the rubble strip at the window frame's foot; the room view's does not. |
| A3, the licence lock | `MARBLE_LABEL_FALLBACK=off`: the non-commercial label model is never loaded. Set it before the server starts. |
| A4, the census | One sure skirting and one probable in 36 rooms. The floor-line stage (5.3) is not worth building on this evidence. |
| A5, unwanted walls | No rule the app can compute separates the nine unwanted walls from the 85 kept ones. My pick: leave it, and make "tap a wall to leave it out" obvious when sellers ask. `docs/wall-rule-proposal-2026-12-06.md`. |

**What one yes to this plan starts (the order is your decision of 2026-12-06): Part A, then
the two stages a seller sees.** Five to eight working days of machine and agent time if no
gate fails (an estimate; section 12), no GPU work while you demo, and a few minutes of
yours to read each result.

1. A benchmark that can judge fine edges, with rooms held back that nothing is tuned on.
2. First of all, the hour on your window room. Then a trace of the rooms where our own
   code drops a wall the label model found.
3. A lock so a commercial deploy can never fall back to the non-commercial label model.
4. A count of skirtings in the 36 rooms, which decides whether the floor-line stage is built.
5. A short proposal, with numbers, for which walls are offered by default. Nothing built.
6. The straight-edge probe (5.3b): half a day, read-only. The stage itself only if the
   probe says a safe repair exists, behind a switch that stays off until you have seen its
   pictures.
7. The skirting and its switch (5.3a), the same way.

**The rest of Part B waits** (outlines 5.2, the floor line 5.3, countertops 5.4) until at
least five sellers have seen the product, and is re-read against what they complain about.
That wait is my proposal, not something you have answered. Each of those stages needs its
own yes.

**My advice, against my own plan.** Deploy first. This run is about a week, your goal is
fourteen days away, and none of it gets a seller in front of the product.

**For demos this week, from the numbers we have.** [measured] Floors work: 29 of 34 are at
0.90 IoU or better. Show floors and walls in finished rooms. Avoid kitchens with a bare
concrete or stone worktop (the four misses are all of that kind). In a room photographed
through a doorway, remove the extra wall with the cross beside its chip before showing it.

**Before the first paying seller: four licence questions.** None is settled by this document.

| Model | The question |
|---|---|
| OneFormer (labels every upload) | Code and model card say MIT. The ADE20K site says its data is for non-commercial research; a dataset card says BSD-3. Whether that reaches the weights needs a person who can answer for it. |
| SegFormer-B5 | Non-commercial, and picked **automatically** when the chosen label model fails to load. Part A adds the lock. |
| Mask2Former (opt-in) | Its model zoo says CC BY-NC 4.0. The README says "not checked further". Part A corrects the line. |
| Marigold (lighting) | CreativeML Open RAIL++-M: commercial use under its use restrictions, which must be passed on. Read the model card before the deploy. |

**The calendar.** [judgement]

| When | What |
|---|---|
| Now | The public deploy and the first sellers. Not part of this plan, and the plan must not slow it. Before a paying seller uses a deploy, A3's lock has to be in the deployed code with `MARBLE_LABEL_FALLBACK=off` set. Until then the non-commercial fallback is still reachable, and merging A3 into what you deploy needs your word. |
| Any day you are not demoing from this laptop | Part A. It needs the GPU for a few minutes at a time (one benchmark run is 78 s). |
| Right after Part A | The straight-edge probe, the stage if it says build (5.3b), then the skirting (5.3a). They need the GPU for their benchmark runs and for the check in a real browser. Each is shown to you before its switch is turned on. |
| After five sellers have seen it | Read their complaints against section 2, then decide on the rest of Part B stage by stage. |

**If you say nothing:** nothing is built and nothing changes.

**Your decisions** are in section 13. Settled by you on 2026-12-06: the order (D1), agents
may open room photos on this machine (D2), the skirting rule (D3), and straight edges even
where the photo shows no line (D8). Still open: your yes to this plan, tracing true edges
(D4), commits on a side branch (D5), money for the countertop (D6), the calls I made for
you in D7 and D9, and D10, which waits for the first hour's picture.

## 1. The project today

**What it is.** A seller keeps a catalogue of stone and tile. A customer uploads one photo of
a room and sees a tile laid on its floor, walls and countertops, in perspective and at real
size. Wrong surfaces are fixed by hand in the editor. Sellers have accounts and private
catalogues; an admin sees all of them. [read: `docs/PROJECT.md`]

**How it is built.** [read: `docs/PROJECT.md`, `CLAUDE.md`]

| Part | What | Where |
|---|---|---|
| Backend | FastAPI and SQLModel on SQLite, Python 3.12 | `backend/app/` |
| Frontend | React 18 and TypeScript, built by Vite | `frontend/src/` |
| Layers | endpoints, then room services, then the vision and the render. Each uses only the ones below it, and `tests/test_layers.py` holds that | `backend/app/api/`, `backend/app/services/`, `backend/app/pipeline/` |
| Hardware | one NVIDIA RTX 4050 laptop GPU, 6 GB, shared by four models | read with `nvidia-smi` |
| Deploy | none yet: the app runs on this laptop | `docs/PROJECT.md` |

This plan touches only the vision pipeline. Accounts, tenancy, the catalogue and the editor's
interface are outside it and are described in `CLAUDE.md`.

**What runs on an upload** (`services/scanning.py`, `pipeline/scan.py`). [read: `docs/flaws.md` section 2]

| # | Step | Model or method | Works at | File |
|---|---|---|---|---|
| 1 | A 3D point per pixel, and the focal length | MoGe-2 ViT-L | one point every 4 px on a 1600 px photo | `pipeline/depth.py` |
| 2 | What each pixel is | OneFormer Swin-L (ADE20K, 150 classes folded to 6 codes) | 160 cells on the short side: 7 to 10 px per cell | `pipeline/labels.py` |
| 3 | The room's planes | RANSAC and least squares on the points | 1.5 % inlier band | `pipeline/layout.py` |
| 4 | Object outlines | SAM 2.1 small, then GrabCut | 256 x 256 logits for the **whole photo** | `pipeline/objects.py`, `pipeline/segment.py` |
| 5 | One alpha per surface | first plane the ray hits, object cut, depth gate | 3 % depth tolerance | `pipeline/coverage.py` |
| 6 | A quad and a grid origin per surface | homography from the plane | exact | `pipeline/scan.py`, `pipeline/geometry.py` |
| 7 | The room's light | Marigold IID Lighting v1.1 | about 768 px | `pipeline/intrinsic.py` |

When the room is drawn (`api/compose.py`) the walls are put in one frame (`pipeline/level.py`),
long near-straight edges are redrawn straight (`pipeline/straighten.py`), and the tile is
sampled through the homography and lit (`pipeline/render.py`). An upload takes about
3.5 to 7 s on this laptop today (`README.md`: 1.8-5.0 s measured 2026-10-28, plus 1.5-2 s for
Marigold), against the README's own target of under 10 s.

**Four facts about the code that decide this plan.** All read on 2026-12-06.

1. `SamSegmenter` calls `set_image` once per room on the whole photo, and every method returns
   a thresholded mask. The logits are dropped at `pipeline/segment.py` lines 95, 125 and 156.
   The installed `sam2` predictor accepts `mask_input` and `return_logits`; neither is used.
   SAM always resizes its input to 1024 x 1024 and answers at 256 x 256, so a 256 px crop
   gets about one answer per pixel. [review]
2. Where no wall plane was fitted, the floor's edge is the label map's own boundary, upsampled
   from 640 px (`pipeline/coverage.py`). No full-size evidence touches it.
3. The floor-wall seam is never computed as a line. It falls out of which plane a ray hits
   first, and at compose time the walls are fitted again from the points
   (`pipeline/level.py: wall_planes`, `services/geometry_cache.py`). A seam corrected only in
   the scan would not reach the tile grid's datum.
4. What the customer sees is the scan **after** the compose has straightened it
   (`api/compose.py` lines 94 and 156), and the straightener sets a snapped edge 1 px inside
   the surface. The benchmark scores the scan before that step. [review]

**Licences of what runs today.** [read: `README.md` lines 418-430] [source]

| Model | Licence as the README records it | What this session adds |
|---|---|---|
| OneFormer Swin-L | MIT (code and model card) | The ADE20K terms question on page one. |
| SAM 2.1 small | Apache-2.0 | The same reading for code and checkpoints. |
| MoGe-2 | MIT | The same for code; the model card is tagged MIT. Its training datasets are not named. |
| Marigold IID Lighting v1.1 | CreativeML Open RAIL++-M | The same. |
| SegFormer-B5 (fallback) | NVIDIA, non-commercial | Unchanged, and automatic. |
| Mask2Former (opt-in) | "other; not checked further" | The model zoo says CC BY-NC 4.0. |

## 2. What is wrong today

The numbers are from the 36-room benchmark of 2026-12-01. [measured: `docs/benchmark-2026-12-01.md`, `docs/flaws.md`]

| Kind | Rooms | IoU median | Outline within 3 px | What the customer sees |
|---|---|---|---|---|
| Floor | 34 | 0.991 | 76 % | found well, edged badly: staircase edges, holes at windows |
| Wall | 36 | 0.851 | 63 % | 16 of 36 rooms under 0.80 IoU |
| Countertop | 12 | 0.863 | 55 % | 7 work, 4 are not found at all, 1 half found |

| # | Flaw | Root cause | State before this plan | Seen in a demo |
|---|---|---|---|---|
| F8 | Walls the customer does not want | not a vision problem | a product rule is missing | **at once** |
| F9 | Walls the label model named and our own steps dropped (31 % of the wall's wrong pixels) | a later step removes a right answer | not diagnosed | **at once** |
| F6 | Countertop not found in 4 of 12 kitchens | 94 % of the error is the label model's | two rule sets failed | **at once**, in such kitchens |
| F2 | A bare strip between floor and wall | the room model has no skirting: two planes, one line | never attempted | on a close look |
| F3 | The floor tile climbs the foot of the wall | the same cause as F2 | never attempted | on a close look |
| F1 | Ragged floor edge where no wall plane meets it | the label map's 7-10 px cells, a depth gate on a 4 px grid | near its ceiling with rules | on a close look |
| F5 | A 1.5-2.5 px rim around objects | SAM at 256 logits for the whole photo, a colour-only snap, a one-sided safety ring | three plans ended at "the limit is the outline" | with a dark tile |
| F4 | The seam is a few px off | a 1 % plane error moves the seam 5 px | never snapped at scan time | rarely |
| F7 | Countertop size and end caps | depth is worst on a surface seen edge-on | the customer's measurement corrects size | sometimes |
| F10 | An edge against the room that wobbles (the owner's photo of 2026-12-06: the floor's far edge under a window) | no stage knows a surface is a straight-sided shape; the straightener redraws only stretches already within about 1.2 % of the photo's short side of a line | one rule in `straighten.py`, with its limits | **at once**, in a room with an opening or a low wall |

F10 and F9 meet in the owner's photo. The low wall under the window is not tiled while both
side walls are, so the scan has no wall there. One suspect: `layout.drop_furniture_walls`
turns a wall's pieces that lie below the lowest countertop (900 mm where the room has none)
into objects, all but the wall's largest piece. [read: `pipeline/layout.py` 1505-1576] The
red team named four more suspects (5.1, A2), and thinks this one the weaker: a low wall the
full width of the room is usually its plane's largest piece. Nothing about that room is
traced yet. [judgement]

Every edge fix so far was a new rule over the same three kinds of evidence, tuned on two to
five rooms, and each traded one defect for another. Two of them matter for this plan, because
Part B's first stage walks the same ground. [measured: `docs/flaws.md` section 6]

| Date | Tried | Result |
|---|---|---|
| 2026-11-29 | Releasing an object's label halo where the photo shows a colour step (three variants) | Every variant cut into a table leg the colour of the floor: 22-155 px lost against a bound of 10. |
| 2026-11-29 | Dropping the 1 px safety ring where the photo backs the outline | Rim down 31 % on five rooms, and it broke all eight camouflage runs: 50 % tile on a real object's pixel. |

## 3. The papers against the project

### 3.1 The table

"Mask in" asks the question that matters most for F1 and F5: can the model refine a mask **we
give it**? "Ship" is my reading of the licence and the stated training data, from summarised
pages: a "no" or "doubtful" is a reason to check the original, and a "yes" is not clearance.

| # | Paper | What it really does | Mask in | Ship | Fits 6 GB | Verdict for this project |
|---|---|---|---|---|---|---|
| 1 | BiRefNet | segments the salient foreground of whatever image it gets | **no** (the author lists it as a to-do) | **no**: trained on DIS5K (non-commercial); the author says no permission was obtained | yes (3.5 GB at 1024, author's figure) | **Ruled out for the shipped path.** Cannot refine a floor mask at all. |
| 2 | HQ-SAM / HQ-SAM 2 | an extra output token in SAM's decoder | prompts, like SAM | doubtful: trained on DIS and DUTS among others | HQ-SAM 2 exists **only for SAM 2.1 large** (899 MB) | **Not a drop-in.** Still 256 x 256 logits, so it does not remove our bottleneck. |
| 3 | Depth Pro | sharp metric depth and focal length | n/a | **no**: the weights are research-only | marginal | **Ruled out.** Could only be an offline yardstick. |
| 4 | SAM 3 | finds every instance of a text phrase | text, boxes | unclear: the licence has no commercial clause either way; download is gated | no figure from Meta; a third party recommends 16 GB | **Not on the laptop.** Only as an offline labeller on rented hardware, after the licence is read. |
| 5 | PlaneRecTR | plane instances from one view | n/a | **doubtful**: weights trained on ScanNet, whose terms are non-commercial | old stack (Python 3.7, Detectron2, a compiled CUDA op) | **Ruled out.** |
| 6 | Layout Anything | room layout as five planar surfaces | n/a | n/a | n/a | **Ruled out: no code, no weights.** The idea (the wall-floor line as an output) is right. |
| 7 | RGB-X | decompose and re-render materials | n/a | **no**: Adobe Research Licence, non-commercial | no (12 GB recommended) | **Ruled out.** |
| 8 | Matting Anything | an alpha matte from a SAM mask | prompts | weights licence not stated | old stack, compiled GroundingDINO, no commits since 2023 | **Ruled out.** |
| 9 | SAMRefiner | mines prompts from a coarse mask and asks SAM again; no training | **yes** | MIT code, no weights of its own | its code targets SAM v1 ViT-H (2.5 GB), not SAM 2 | **The method is the one to use.** Its recipe is rebuilt on the SAM 2.1 small we already run. |
| 10 | Marigold 2025 | the lighting model we already use, 1-4 steps | n/a | yes, under RAIL | already in | **Nothing for edges.** Whether fewer steps would win back upload time here is not measured. |
| – | SAM2Refiner | fine-grained SAM 2 masks | – | – | – | **No code found.** |
| – | DeepLSD | learned line segments | n/a | MIT, code and weights | small | **Not now.** A compiled dependency, tested on Linux only, and the app already has a line detector. |
| – | Depth Anything 3 | depth and camera from any views | n/a | only `DA3METRIC-LARGE` is Apache-2.0; it needs a focal length from elsewhere | not stated | **Not now.** It gives depth, not a seam. |
| – | Zhi et al. 2022 | floor replacement in panoramas of empty rooms | – | – | – | Reading only: panoramas of empty rooms, a different input from ours. |
| – | SegRefiner | diffusion mask refiner | yes | trained partly on DIS5K | compiled stack, no inference docs | **Ruled out.** |
| – | BiRefNet-V2 | the successor of #1 | no | no general-use weights yet; trained on non-commercial sets | 3.2 GB | **Ruled out for now.** |

Two models the research file wrote off have exactly our contract. **CascadePSP** takes an
image and a coarse mask and returns a fine mask; its weights carry no licence statement and
it is unmaintained. **ViTMatte** takes a trimap, which we can cut from our own mask; its
weights are tagged Apache-2.0 and its training data's terms are not stated. Both are
colour-led, like GrabCut, so they are a reserve and nothing more. [source]

### 3.2 Where the research file is wrong or out of date

| The research file says | What the primary source says |
|---|---|
| BiRefNet: "apply per surface, or as a refiner" of a coarse boundary | It takes an image only. Refining from a given mask is on the author's to-do list. |
| BiRefNet: Swin-T 39 MB, Swin-L 215 MB | The published files are 444.5 MB (standard) and 177.6 MB (lite). |
| BiRefNet: "check" the DIS data restriction | The author confirms the restriction and that he has no permission. |
| HQ-SAM 2: "drop-in checkpoint swap for SAM 2.1 you already run" | Only `sam2.1_hq_hiera_large` exists. We run small. It also needs its own fork of the code. |
| SAMRefiner: "using the SAM already loaded" | Its code uses SAM v1 ViT-H or HQ-SAM. The method carries over; the code does not. |
| BiRefNet-V2: repository returned 404 | The repository is live. General-use weights are still "not available yet". |
| Depth Anything 3: the commercial metric fallback | True only for one variant, and that one needs an external focal length. |
| "Fixable with the 847 taxonomy" (skirting) | The 847-class list does contain "baseboard, mopboard, skirting board", and the 150-class list does not. But no pretrained model that outputs the 847 classes was found. |
| SAM 3: "commercial with restrictions" | The licence text neither allows nor forbids commercial use in so many words. |

The research file's own caveat stands and is the most useful line in it: **no paper reports
edge error in pixels at 1200-1600 px for floor, wall or countertop junctions.**

### 3.3 Research for straight edges (2026-12-06)

The question: what makes a surface's edge against the room a straight line, also where the
photo shows none? Two research lanes ran, each with live web search: this session's own and
OpenAI's. Two more (Google, Perplexity) have no key on this machine and did not run. The
links of this section (the last block of section 16) were each fetched and checked for the
phrase they are cited for. Code licences are GitHub's own classification. The licence
texts themselves, and the terms of each model's weights and training data, were not read
against the originals. The "Verdict" column and the two sentences under the table are my
reading. [source] [judgement]

| Candidate | What it gives | Ship | Verdict |
|---|---|---|---|
| Plane-instance models (ZeroPlane, PlaneRecTR++, PlaneSAM, AirPlanes) | a mask and a 3D plane per surface | ZeroPlane: MIT code, but its released model sits on DUSt3R weights and runs at 640 x 480. PlaneRecTR++: Apache-2.0 code, evaluated on ScanNet and Matterport. PlaneSAM: no licence shown. AirPlanes: its README says non-commercial. | **No.** Their masks are blobs too. Straightness comes from where planes meet, and the app already fits planes. |
| Room-layout models (LayoutNet, the LSUN room code) | a box room: floor, ceiling, three walls | old code (Torch, MATLAB), LSUN's own terms | **No.** They assume a box and work at a few hundred px; a low wall under a window is not in their model. |
| Learned line detectors (HAWPv3, DeepLSD, ScaleLSD) | more and cleaner line segments than the detector we have | all three MIT code. DeepLSD's models were trained on Wireframe and MegaDepth, ScaleLSD's on SA-1B: the data's terms still apply. | **Not now.** They can only find a line the photo shows. A reserve if the gate's pictures show our detector misses lines a person sees. |
| Outline regularisers from map-making (building footprints: learned regularisation, frame fields, Douglas-Peucker) | a blob turned into a polygon | mixed | **The idea, not the code.** They work on a flat map. Our surfaces are in perspective, so the same step belongs in the surface's flattened view. |
| Geometry the app already has: fitted planes, gravity, the surface's homography, the photo's lines | lines where planes meet, the room's directions, a flattened view of every surface | ours | **Yes.** Both lanes reached this on their own: straight edges from geometry first, models only as extra line evidence, objects kept as a separate cut in front. |

No source gives a number in pixels for any of these on wall-floor edges at our size. What
other visualisers do inside is not published; the open demos found segment the floor and warp
one texture, and say nothing of straight edges.

## 4. The recommendation

**Use the evidence the app already has at the photo's own resolution, and prove it on a
benchmark that was repaired first.**

| Part | Fixes | New model | Why |
|---|---|---|---|
| Zoomed SAM 2.1, prompted from our own mask, its confidence kept | F5, F1 | none | The only untried evidence that is not colour. Apache-2.0. The SAMRefiner paper shows the prompting recipe works without training. |
| The floor line from the photo, with a skirting rule | F2, F3, F4 | none | Never attempted at scan time. The line detector and the precedent (`layout._edge_planes` does this for a worktop's front edge) are in the code. |
| Two trials for missed countertops | F6 | one small detector in one arm | 94 % of the error is the label; rules failed twice. Twelve kitchens cannot prove either trial. |

**Why not the research file's order.** Its day 1 (SAMRefiner) is my first row, moved onto
SAM 2. Its day 2 (HQ-SAM 2) cannot be done on our model. Its step 3 (BiRefNet on crops)
fails on the input contract and on the licence. Its DeepLSD snap is my second row with the
detector we have. Its SAM 3 labeller is an option under decision D6. [source] [judgement]

**The honest risks.** [judgement]

1. **The first row partly repeats a failure.** Letting the safety ring go where the model is
   sure is the 2026-11-29 attempt with different evidence. That attempt put tile on a
   camouflaged table leg. SAM on a zoomed crop may be fooled by the same leg, and nobody has
   measured it. So in this plan SAM's word alone never releases an object's pixel: a second,
   independent kind of evidence must agree (section 5.2), and the ring is a separate switch
   that can stay off while the rest ships.
2. **Later steps can eat the gain.** GrabCut redraws any SAM outline by colour, and the
   compose's straightener sets edges 1 px inside. A sharper scan that the customer never sees
   is worth nothing, so the gates read the drawn result.
3. **It costs upload time.** Every crop is a full SAM encode. The budget is the README's own
   target: an upload stays under 10 s on a 1600 px photo. If the probe says that cannot hold,
   the stage is not built.
4. **The benchmark as it stands cannot judge any of it** (section 5.1, A1). That is why Part A
   exists.

**What this plan does not fix.** F7 (size and end caps) and F8 (unwanted walls). F8 needs a
product rule from you; Part A hands you the options with the numbers.

## 5. The plan

Each stage states what must be true when it is done, the files it may touch, and the line
that decides whether its switch may be turned on. How the code gets there is the
implementer's call. Every new behaviour sits behind a `MARBLE_*` switch that is **off** until
its gate passes and you have seen the numbers. The gate numbers are my judgement; change any
of them.

### 5.1 Part A: before the 20th (the part to approve now)

**A1. A benchmark that can tell better from worse.**

The problem, found in review and checked in the code: the benchmark's "truth" is the scan's
own alpha with a person's corrections on top (`app/benchmark.py: kind_masks`). A fix starts
from the scan's outline and keeps it wherever nobody drew (`services/selections.py`, the
`kept` mask). So along most edges the truth **is** the old method's outline, safety ring
included, and a sharper method scores worse against it. Reviewer's counts from the logs:
175 of 191 fixes started from the scan's outline; 16 of 34 floors and 23 of 133 walls were
never touched; three quarters of the hand loops have eight points or fewer. [review]

Done means:

- The benchmark reports, per room and per kind, beside today's numbers: the outline score at
  2 and 3 px (1 px as information only; the distance transform is the precise one), a
  **seam** distance, a **gap** (seam pixels with no tile within 2 px), a **climb** (floor
  tile above the seam), the **halo** per object (blocked label pixels plus untiled rim, from
  `scripts/edge_acceptance.py`) and its counterweight, **object eroded** (pixels of the label
  model's object, eroded 1 px, that ended up tiled).
- Every edge number is given twice: over all truth edges, and over **edges a person drew**
  (truth boundary within 1 px of an add, cut or edge loop, from the `start.png`, `added.png`,
  `cut.png` and loop records already in `storage/training/`), with the count of such pixels
  beside it. Where that count is small, the number is marked "too few to judge".
- Every number is given on the scan's alphas **and** on the alphas the compose draws. The
  drawn outlines (the straightener, the walls' joins, their corner seams) move out of
  `api/compose.py` into one function of `services/drawing.py` that the compose and the
  benchmark both call, so the benchmark cannot score a room the app does not draw. The
  compose's reference images stay identical.
- Numbers are per room and normalised by the room's size; summaries are medians and counts of
  rooms that moved, never one total a single room dominates.
- One committed file names the **holdout**: 12 of the 36 rooms, chosen once, with the five
  edge rooms kept out of it and the missed kitchens split across both halves. The benchmark
  (`--split`), the export (`--exclude-rooms`, new) and the fine-tune all read that file, so
  no fine-tune can train on a room that judges it.
- Timing of a scan is measured in memory on real rooms, per step.
- A dated baseline is written to `docs/`.

Files: `backend/scripts/benchmark.py`, `backend/app/benchmark.py`,
`backend/app/services/drawing.py`, `backend/app/api/compose.py` (the move only),
`backend/scripts/edge_acceptance.py`, `backend/scripts/export_training.py`,
`backend/scripts/finetune_labeler.py` (reading the holdout file only), new
`backend/scripts/benchmark_holdout.json`, `backend/tests/test_benchmark.py`, new
`docs/benchmark-<date>.md`.

Line: today's numbers come back within 0.001 IoU of `docs/benchmark-2026-12-01.md` (the scan
is seeded; two runs differed by at most 0.0006), and each new measure is proven on synthetic
masks (section 9).

**A2. The walls our own steps drop (F9).** Trace `c096dcf65c3143b2` and `2c9ebe195b504b40`
from the label model's output to the step that removes the wall, with the number of pixels
each step takes. The result is a short report and, if the cause is a plain bug, a failing
test and a proposed fix. The fix lands in Part A only if every reference image stays
identical; if a reference moves, it waits for your word.

**The owner's window room comes first, before anything else in this plan is built**
(version 4). It is read-only and takes about an hour. An agent finds the room among the
rooms on this machine (D2) and writes down seven things, because what this plan can do for
that photo hangs on them:

1. How far the floor's edge wobbles under the window, in px, against today's tolerance.
2. What the label model itself called the low wall (its class), and what the scan made of it.
3. Whether the room's points there lie on the plane of the wall the window is in.
4. Which step lost the wall, with the pixels each step took.
5. Whether that room's floor was made or fixed by hand.
6. How wide the strip is that the depth gate removes along the floor's far edge.
7. How far the seam the scan drew lies from the line where the upright planes meet.

The step is not assumed. `layout.drop_furniture_walls` is one suspect; the red team named
others that can lose a small, far wall earlier: `_fit_walls` needs at least 200 points or
5 % of the wall's points and keeps at most four walls, only six class names fold to a
surface and every other class becomes object, and the depth gate and `refine_objects` can
remove it too. [review: `pipeline/layout.py` 40-42, 395-426; `pipeline/labels.py` 31-40]

Three outcomes, each written into the report with the picture.

| The trace finds | Then |
|---|---|
| The label model called it wall and one of our steps dropped it | A failing test that reproduces it, and a fix behind a new switch, `MARBLE_LOW_WALLS`, off until its gate passes. |
| The label model itself called it a thing | No fix here. A proposal for finding upright walls in the room's depth, the way worktops are already found, as a stage of its own, and decision D10. |
| The wall was never in the photo's labels or depth at all | Said so. The manual "Add a missing wall" stays the way. |

A fix has a hard problem to solve first, found by the red team: the test that guards today's
rule, `test_wall_below_the_counter_height_is_not_tiled`, is the same geometry as a low wall
under a full-width window. "Stands on the floor line" cannot keep one and drop the other.
The fix must name what separates them. Three candidates, for the trace to choose from:
the dropped piece's points lie on the plane of a wall the scan **kept** (the wall under a
window is in the window's own wall; a cabinet stands in front of its wall, which is the
test `drop_furniture_walls` itself uses); what lies between the two pieces is glass or an
opening at or behind that plane, not a shelf board in front of it; the label model's class
there is a window pane. Without the classes it behaves as today.

The fix's gate, because no reference scene has such a wall and "references identical" would
pass anything: [review: `tests/render_cases.py` 45-62]

- the two existing tests named in section 7 pass unchanged;
- the benchmark on both halves: no room's wall IoU down by more than 0.01;
- every room that gains a wall is listed. Where a person's truth has no wall there, the fix
  waits for your word, because a wall the customer does not want is already the largest
  share of the wall's wrong pixels (F8). The count goes into A5;
- your window photo, scanned again in memory with the switch on: the low wall is a wall
  surface, and the floor's far edge lies within 3 px of one straight line between the side
  walls. The before and after pictures go to you with the numbers.

A wall found this way is a plain wall: "All walls" tiles it, the room's frame holds it, and
5.3a gives it its skirting. It shows in rooms scanned after the fix, or rescanned on your
word, and never in a room somebody fixed by hand (the rescan leaves those alone).

Files: read-only on `backend/app/pipeline/`; new `docs/trace-dropped-walls-<date>.md`; a fix
touches only the file the trace names, plus `backend/app/pipeline/config.py` (the switch),
`backend/tests/synthetic.py` (one additive option, a window with a low wall under it), new
tests in `backend/tests/test_layout.py`, and `README.md`.

**A3. The licence lock.** A switch, `MARBLE_LABEL_FALLBACK` (new, default as today), that a
commercial deploy sets to `off` so a failed label model means "scan unavailable, manual tools
only" instead of a silent switch to the non-commercial SegFormer. The README's Mask2Former
line is corrected and the four questions of page one are written into the README's licence
section.

Files: `backend/app/pipeline/labels.py`, `backend/app/pipeline/config.py`,
`backend/tests/test_labels.py` (new tests only), `README.md`.

**A4. The census.** For each of the 36 rooms: is there a skirting, is it the floor's
material, what does the label model call it, and is there a visible bare strip or climb
today. One table in `docs/`. It needs somebody to look at the photos (decision D2). It also
runs the open measurement of `docs/flaws.md` section 10: which step put the skirting where it
is in the two crops named there.

**A5. The wall rule (F8), as a proposal.** Two or three options for which walls are offered
by default (for example: never a wall seen through a doorway), each with how many of the
eight affected rooms it would have got right, from the benchmark's own data. Nothing is
built. You pick, or leave it.

### 5.2 Part B1: outlines at the photo's resolution (after sellers; its own yes)

First a **probe**, on real rooms, with nothing built: run the installed SAM 2.1 on zoomed
crops of the fixtures in the five edge rooms, prompted from the stored labels. It reports the
outline's shift, the time per crop, **the number of crops a room needs**, the GPU's peak, and
the two questions the whole stage hangs on: does the zoomed outline of a known fixture sit
closer to the hand-drawn edge than today's, and how does SAM answer on the synthetic
camouflaged leg and box. The stage is built only if crop time times the largest crop count
keeps an upload under 10 s and the camouflage answers are not confidently wrong.

Done means:

- **1A.** `SamSegmenter` can answer for a crop: boxes, points and an optional mask prompt in,
  **logits** at the crop's pixel size out. After the crops the click path is as fast and as
  right as today (no stale embedding, no slower first click). A failure returns nothing and
  the caller falls back to today's path.
- **1B.** Behind `MARBLE_ZOOM_REFINE`, object outlines that border a tileable surface are
  redrawn from zoomed crops, with prompts mined from the label the way SAMRefiner does it.
  This is its own branch in `objects.refine_objects`: its outline is **not** redrawn by
  GrabCut's colour snap. A pixel of the label's object is given to the surface only when two
  independent kinds of evidence agree: SAM says "not the object" strongly in at least two
  overlapping crops, **and** either the depth puts the pixel on the surface's plane or the
  photo shows a step at the new outline (`pipeline/edges.py: step_contrast`, written and
  unused). Where only SAM speaks, today's rule stands: an unsure pixel is the object's.
- **1D.** The same refiner redraws a surface's **free** edges: floor or wall against
  something that is neither a fitted plane nor an object. The depth gate does not re-cut that
  band in 4 px blobs.
- **1C, separately switched (`MARBLE_ZOOM_RING`).** Where 1B's two kinds of evidence back the
  final outline, the safety ring is not added and the alpha is the model's own coverage. This
  is the retry of the 2026-11-29 failure and may never be turned on. 1A, 1B and 1D do not
  depend on it.
- One function, `coverage.object_cut`, gives the object cut everywhere it is taken today
  (`coverage.py`, `api/rooms.py` line 183, `api/compose.py` line 100, `pipeline/countertop.py`,
  `services/drawing.py`), so a surface fixed by hand is cut by the same rule as a scanned one.
- What the stage stores is part of the scan itself: fields of `RoomScan`, written and read by
  `save_scan` / `load_scan`, kept through a fix, a split and a rescale (today `save_scan`
  deletes every PNG it does not know). With the switch off nothing new is read.
  `SCAN_VERSION` stays 3; what made an outline is a new optional key.
- Where a stored confident outline covers a run, the compose's straightener does not set it
  1 px inside, and stage 5.3b (built first) does not refit it from the room's planes.
- With both switches off, the scan and the compose are bit for bit today's, and all three
  reference harnesses clear the new switches.

Files: `backend/app/pipeline/segment.py`, `objects.py`, `coverage.py`, `scan.py`,
`straighten.py`, `countertop.py`, `edges.py`, `config.py`, new `surface_edges.py`;
`backend/app/api/rooms.py`, `api/compose.py`; `backend/app/services/drawing.py`,
`services/scanning.py`; tests: new `test_zoom_refine.py`, new `test_surface_edges.py`, new
tests in `test_objects.py` and `test_coverage.py`, `tests/synthetic.py` (additive options
only), `tests/test_reference.py`, `tests/test_compose_reference.py` and
`scripts/freeze_reference.py` (their `SWITCHES` tuples only); `scripts/edge_acceptance.py`;
new `backend/scripts/zoom_probe.py` (the probe, and the real SAM on the synthetic camouflage
scenes); `README.md`.

Gate, on the holdout and, reported apart, the five edge rooms. All on the drawn result.

| Measure | Line |
|---|---|
| The camouflage scenes run **through the zoom refiner** with a fake SAM that is confidently wrong by 2 px | zero tile on the object's body, in every scene |
| The real SAM on the synthetic camouflaged leg and box (a script) | at most 10 px of the object lost |
| The pinned safety tests | pass unchanged |
| Object eroded | not up in any room |
| Halo | median down, more rooms better than worse, by more than the difference A1 measures between two identical runs |
| Outline within 2 and 3 px, on edges a person drew | median up; no room down by more than 0.01 |
| Upload, measured on 1600 px photos | under 10 s, and the first click no slower |
| GPU peak | under 5.5 GB |
| Crops of the **compose's render with a contrasting tile**, before and after, read by someone who did not build it | no new defect class in any room |

If the gate is missed the switch stays off and the numbers go into `docs/`. One reserve trial
is allowed, offline: an alpha in a 3 px band from a matting step on a trimap cut from our
mask (`pymatting`, MIT, no weights). It is colour-led, so the camouflage scenes are its first
hurdle.

### 5.3 Part B2: the floor line (after sellers; its own yes)

**Built only if A4's census says it is worth it:** a skirting, or a visible bare strip or
climb, in at least 12 of the 36 rooms. Otherwise it is parked and the census is the result.
The census decides this stage only. The skirting itself (5.3a) is the owner's rule and is
built either way.

Done means:

- For each wall, the scan finds the photo's own line where the floor meets the wall. The
  line detector proposes it (it works at 1000 px and 480 px, so it is not full resolution);
  the line is then placed on the full-size photo's gradient. A line counts only when it runs
  along the predicted seam and is backed along a set share of the wall's visible foot.
- What a line is gets decided by geometry and by the photo, never by the labels alone (a
  skirting cut from the floor's tile is labelled floor, and its lower edge looks like a grout
  joint): the floor line is where the depth starts to rise off the floor's plane; a skirting
  is a band 40-150 mm tall above it whose top shows a step in the photo.
- Each wall's upright plane is moved along its normal so that its meeting with the floor
  projects onto the found line. That one correction per wall is stored in the scan and used
  by everything that places the wall: the scan's alphas, `level.wall_frames`, the corner
  seams, the editor's selection. The frames' cache keys on the switch.
- The floor, drawn first, reaches `level.UNDERLAP_PX` under the wall's edge, as walls already
  do under each other, so no hairline of photo shows on the line.
- What is drawn on the skirting is decision **D3**, built by stage 5.3a. This stage only
  finds the line; its corrected wall plane reaches 5.3a through `level.wall_frames`.
- Where no line is found, the result is today's, bit for bit. Everything sits behind
  `MARBLE_FOOT_LINE`.

Files: new `backend/app/pipeline/footline.py`, `scan.py`, `coverage.py`, `level.py`,
`straighten.py`, `roomscale.py`, `config.py`; `backend/app/services/geometry_cache.py`,
`services/selections.py`; `backend/app/api/compose.py`; tests: new `test_footline.py`, new
tests in `test_level.py`, `tests/synthetic.py` (additive only), the three `SWITCHES` tuples;
`README.md`.

Gate, on the holdout, on the drawn result, against floor lines **a person traced** (D4).
Without traced lines the seam number is information and the decision rests on gap, climb and
the browser check.

| Measure | Line |
|---|---|
| Seam, on walls where a line was found | median at most 2 px, 90th percentile at most 4 px |
| Seam, on walls where none was found | unchanged |
| Gap and climb | median down; more rooms better than worse |
| Wall and floor IoU | no room down by more than 0.01 |
| Reference images with the switch off | identical |
| A real room with a skirting, in the real app, in a browser | the strip is neither bare nor floor tile lying in the floor's perspective; someone who did not build it confirms on the screenshot |

### 5.3a Part B2S: the skirting and its switch (the owner's rule; built after 5.3b's probe and stage)

**Parked as built on 2026-12-06: `MARBLE_SKIRTING` exists and is off.** The module, the
wiring, the checkbox and their tests are in the tree; two fix rounds were used; the gate
below is missed on three lines (object eroded up in one room, the climb's median up, the
compose 13 to 31 % slower). The verdict, line by line, and what reopening it would take:
`docs/upgrade-run-2026-12-06.md`, "The skirting's gate: the verdict".

**The rule, set by the owner on 2026-12-06 (D3).** A skirting is there by default: a strip of
the **floor's** tile, standing upright along the foot of the walls, 100 mm tall. Whoever
shows the room can switch it off in the room view. With it off, a laid wall carries the
**wall's** tile down to the floor line, never the floor's.

| Skirting | Floor and wall laid | Only the floor laid | Only the wall laid |
|---|---|---|---|
| **On** (default) | the floor's tile upright for 100 mm, the wall's tile above it | the floor's tile upright for 100 mm along the walls the laid floor reaches, the photo above it | today's picture: there is no floor tile to cut a skirting from, so the photo's own stays |
| **Off** | the wall's tile down to the floor line | today's picture: the wall's foot is the photo | the wall's tile down to the floor line |

**It does not wait for the census, and it does not need 5.3.** It is a product rule, not a
repair whose worth is in doubt. It needs only the floor line the walls' frame already has:
`level.wall_frames` puts every wall's grid origin on it, so the origin's `v` is the floor
line on that wall's plane. [read: `pipeline/level.py` lines 128-151] If 5.3 is built, its
corrected plane arrives through the same frames and nothing here changes. If 5.3 is parked,
the band stands on the planes' own seam, a few px off (F4). A band 100 mm tall covers most
of the strip where F2 and F3 happen, so this stage may hide both without 5.3; that is not
measured. [judgement] It does not wait for 5.3b's verdict either. It needs one small piece
of that stage, `room_edges.on_plane` (which pixels' depth points lie on a given plane),
which is built with whichever of the two stages is built first. Where 5.3b is on, the band
starts from the wall that stage straightened, and this stage's `under` owns the floor's
edge at the wall's foot.

Done means:

- **The geometry** is a new module, `pipeline/skirting.py`, arrays in and arrays out.
  `alpha` is a float mask the photo's size, `plane` the wall's `geometry.Plane` from the
  room's frame, `floor_v_mm` the frame's grid origin `v`, `blocked` a bool mask of what may
  never be tiled (objects with their margin, and the other surfaces **except the floor**:
  the band is drawn over the floor, and the floor's ragged label edge must not become the
  band's bottom), `on_wall` a bool mask of the pixels whose depth point lies on the wall's
  own plane (`room_edges.on_plane`, with a tolerance in millimetres).
  - `foot(alpha, plane, floor_v_mm, blocked, on_wall) -> np.ndarray`: the wall's alpha
    closed down to its floor line and ended on it. It closes only where the wall's own
    outline comes within `FOOT_REACH_MM` (200) of the line, so a foot hidden behind a sofa
    is left alone. With nothing to do it returns `alpha` itself.
  - **It adds only pixels that are `on_wall`**, and none in a room without depth points.
    The labels alone are not enough: they are stored before the depth gate cuts a wall, so
    a pipe or a low cabinet the label model called wall is a hole only in the wall's alpha,
    and filling that hole by nearness would tile the thing. [review: `pipeline/scan.py`
    324-328] It fills downward, column by column of the wall, and never sideways across a
    gap.
  - `band(foot, plane, floor_v_mm, height_mm) -> np.ndarray`: the part of `foot` within
    `height_mm` above the floor line, its top edge anti-aliased; never more than `foot`.
  - `under(floor_alpha, feet, blocked) -> np.ndarray`: the floor's alpha closed up to the
    feet drawn over it, reaching `level.UNDERLAP_PX` under their edge, as `level.join_walls`
    does for two walls.
  - `HEIGHT_MM = 100.0`, in real mm.
- **The server's switch.** `config.skirting_enabled()` reads `MARBLE_SKIRTING` on every
  call, on only for `on` / `1` / `true` / `yes`, like `band_enabled`. While it is off the
  compose draws today's image, bit for bit, whatever the request says.
- **The request and the answer.** `schemas.ComposeIn.skirting: bool = True`. The compose's
  answer gains `"skirting"`: `"on"` or `"off"` as drawn, and `"none"` where the switch can
  do nothing (the server's switch is off, or no wall of the room is in the room's frame).
- **The compose** (`api/compose.py`) follows the table above for every plain wall that has
  a frame, laid or not.
  - It works on the frames **after** `roomscale.scaled_frames`, so 100 mm is real mm.
  - **The order, under the switch only:** every framed plain wall, laid or not, goes
    through the straightener, then `foot`, then `level.join_walls`, then
    `level.corner_seams`. Those alphas serve both the wall and its band. Today only the
    laid walls take that path; a band standing on a raw outline would jog at every corner.
  - A wall's foot is closed before `drawing.parts`, so a split's lines run through it.
  - **On a wall that is not laid**, the band is drawn only where that wall's foot meets the
    laid floor's drawn edge. A wall seen through a doorway, which the floor in the request
    does not reach, gets none. Otherwise a floor-only demo would put a strip of tile on
    every wall the customer does not want (F8).
  - The band is drawn after every plain wall and before the clad objects' faces, and its
    pixels count as tiled for what is drawn after it (the rim's re-tone, a slab's shadow).
  - The band takes the **floor layer's** tile (not a split part's), laid straight and
    unrotated whatever the floor's own layout, with the floor layer's grout and finish.
  - The band's top is a joint of that tile, and no joint runs along inside it (the grid's
    origin is in the tests).
  - It is lit by the wall it stands on (`light_ref` is the wall's own pixels: lit on its
    own, a band in a wall's dark foot would come out as a bright strip), without the
    glossy mirror image (`reflect=False`).
- **Left alone:** a clad object's faces (no band, no foot), countertops, a wall without a
  frame (drawn as saved, as today), and the editor's `/api/render` preview.
- **The room view.** A checkbox **Skirting** in `AdjustPanel`, under Wall and under Floor,
  with the line "A strip of the floor's tile along the foot of the walls. Off: the wall's
  tile runs down to the floor." It shows only after a compose answered `"on"` or `"off"`.
  `useRoomView` holds it (on for every new room), sends it with every compose and keeps it
  in the room link. The compose's answer is kept only for the request that is current, and
  forgotten when a compose fails or the room has no layer. `api.compose` takes the setting
  as an optional third argument, so today's callers and tests stand.
- **The link.** `roomLink(roomId, kind, layers, skirting = true)` writes `&skirting=off`
  before `&layers=`, and only when it is off. `parseRoomLink` returns `skirting: boolean`;
  a link without that part, or with any other value in it, opens with the skirting on.
  Every link made before this stage reads as it did.
- All three reference harnesses clear `MARBLE_SKIRTING`.

What will bite first, each pinned by a test in section 9: furniture standing on the wall's
foot; a room without depth points; an old or hand-edited link; a room the customer measured
(real mm against the model's); a compose with only the floor, or only a wall, laid.

Known limits, said now. [judgement]

- One switch for the whole room, not one per wall. Anybody who has the room open can flip
  it, a customer too; there is no default per seller (D7).
- The skirting shows in the room view only. The editor's preview has none.
- **A skirting in the photo that the label model calls a thing gets no band over it**: the
  safety rule wins, and the old skirting shows. How often that happens is one column of
  A4's census; what to do about it is decision D10.
- A room without depth points gets no band and no closed foot, on or off.
- A floor tile shorter than 100 mm puts a joint inside the band.
- On an unlaid wall whose own skirting is taller than 100 mm, the old one shows above the
  band.
- The band has no shadow line on its top. Where floor and wall carry the same product it
  reads by its joints alone; the gate's pictures say whether an edge line must follow.
- No skirting around a clad box or pillar.

Files: new `backend/app/pipeline/skirting.py`; `backend/app/pipeline/room_edges.py` (its
`on_plane`, new here if 5.3b was parked); `backend/app/pipeline/config.py`;
`backend/app/schemas.py`; `backend/app/api/compose.py`, `backend/app/services/drawing.py`
(the shared outline function); new `backend/tests/test_skirting.py`;
`backend/tests/synthetic.py` (one additive option, `Scene(skirting_mm=...)`, shared with
5.3); the three `SWITCHES` tuples; `frontend/src/api/rooms.ts`, `api/types.ts`,
`lib/restore.ts`, `lib/shell.ts`, `hooks/useLinks.ts`, `hooks/useRoomView.ts`,
`components/AdjustPanel.tsx`, `pages/RoomView.tsx`, `styles.css`; tests: `restore.test.ts`,
`adjustPanel.test.tsx`, new `skirtingSwitch.test.tsx`; `README.md`, `CLAUDE.md`.

Gate, on five real rooms with a floor and at least one wall, on the drawn result, with the
app on a **copy** of the storage (every compose writes a render).

| Measure | Line |
|---|---|
| Reference images with the switch off (all three harnesses) | identical |
| Object eroded (A1's measure), skirting on and off | not up in any room |
| Gap and climb (A1's measures), on and off, against today | median down; no room worse |
| Compose time | at most 20 % slower than today on the same rooms |
| Crops of the wall's foot, on and off, with a floor tile and a wall tile that contrast, read by someone who did not build it | on: one straight band of the floor's tile, the same height on both walls of a corner and unbroken through it, lit like its wall, none on furniture, none on a wall the floor does not reach. Off: the wall's tile reaches the floor and no floor tile stands on the wall. No strip of photo in either, except over a photo's skirting the labels call a thing, counted room by room. |
| The real app in a browser: flip the switch, reload the link, open an old link | the picture follows the switch, the reloaded link keeps it, the old link opens with the skirting on |

Without A1 the two number lines are information, and the gate rests on the crops and the
browser check.

### 5.3b Part B2E: straight edges (the owner's rule; a probe first, built only if it says so)

**Status, 2026-12-06: parked by the kill rule below.** The probe ran on the 24 tuning rooms. Of the outline length that wobbles more than 3 px in the room view, 11.1 % lies beside another found surface or an opening (4.9 % without wall-against-wall seams, which this stage would leave to `corner_seams`); 71 % lies beside things the scan holds to be objects and 17.5 % beside wall or floor labels no surface owns. The straightener causes 1 % of it. Nothing below was built, and `MARBLE_STRAIGHT_EDGES` does not exist. The table is `docs/edge-probe-2026-12-06.md`. [measured]

**The owner's words (D8).** The laid area on a floor, a wall or a countertop is a
straight-sided shape, not the model's wobbly one. Where the photo shows no clear line, the
app still draws the best straight line.

**Where this stage stands, said plainly.** [review] Its design was broken on paper twice in
one day.

- The first design asked the depth: is this point nearer the camera than the surface's
  plane? Seen from the floor's plane a wall is nearer too, and so is a sideboard. Nearly
  every edge of the room would have been called "something in front" and left alone.
- The second took each edge from where two of the room's planes meet, which stands (both
  research lanes put it first, section 3.3). But it let the floor claim pixels that the
  scan holds to be an object wherever the label model's own class said wall or floor. That
  class map is made at a quarter of the model's size and enlarged in blocks of about 7 px,
  so "class wall, label object" is true along a ragged strip beside **every** object, and a
  chair leg a few px wide is "floor" in it. It also found again every cabinet that
  `layout.drop_furniture_walls` exists to remove. [review: `pipeline/labels.py` 276-284,
  `pipeline/layout.py` 1520-1554]

Both failed for one reason: I designed from the code, without one measured real room. So
this stage starts with a **probe**, as B1 does, and its design is fixed only after it.

**What no probe result changes.**

1. Tile is never added on anything the scan holds to be an object, its margin included
   (`drawing.not_this_surface`, today's guard). With the switch on, that guard covers every
   stretch this stage redraws, also the ones placed on a line of the photo, which are
   unguarded today. There is no new permission anywhere in this stage.
2. A stretch is the room's edge only on positive evidence. Where the evidence is mixed or
   missing it is treated as a thing's outline, exactly as today.
3. A really curved edge stays curved. What a person drew by hand is not moved. With the
   switch off the result is today's, bit for bit.
4. A wall the scan dropped is not this stage's business. That is A2.

**What follows for the owner's window photo.** If the scan holds the low wall to be an
object, this stage cannot make the floor's edge straight there. Straight would mean either
tile on what the app believes is furniture, or a bare strip of the old floor along it. The
repair for that photo is the scan finding the wall (A2). Once the wall is a surface, the
scan itself draws the floor's edge on the corner of the two planes, and that line is
straight today. [review: `pipeline/coverage.py` 392]

**The probe.** Read-only, about half a day, on the five edge rooms, the owner's window room
and the tuning half of the benchmark. Nothing is built. For every edge of the room in the
truth masks it records:

| Measured | Why |
|---|---|
| How far the drawn outline strays from a straight line, in px | The size of the problem, against today's tolerance |
| What the scan holds to be across the edge: a found surface, an object, nothing, or an opening | Only the first and the last can legally be straightened by adding tile |
| Which step made the wobble: the label model's outline, the depth gate, the cut around objects, or the straightener itself | Says where a repair belongs |
| The width of the strip the depth gate removes along a seam | The depth rounds a corner (26 px on one real room), so the points just outside a gated edge lie on neither plane, and a test for "the other plane is across" must look past that strip |
| The gap between the seam the scan drew and the line where the upright, refitted planes meet, and which of the two is nearer an edge a person drew | The scan fits planes freely, the room's frame holds walls upright; a real wall leaned 2.2 degrees between the two. Moving a seam that is already right would be a new fault |

Its result is one table: of all the wobbling edge length, the share by cause.

**The kill rule.** [judgement] The stage is built only if at least a third of that length
lies where the rules above allow a repair. If most of it lies beside things the scan holds
to be objects, the stage is parked, the table is the result, and the owner's rule is pursued
through A2 and decision D10 instead.

**The design, if the probe says build.** An outline, fixed in detail after the probe.

1. **The room's planes** are those of the surfaces the scan found, in the depth model's own
   mm: the floor, every plain wall, the ceiling, a worktop's top. Without a floor or without
   depth points there are none, and every edge is treated as today.
2. **Each stretch of an outline** is the room's edge when the depth points across it, taken
   beyond the gated strip and out to `SEAM_REACH` (3 times today's tolerance), lie on
   another of those planes within a tolerance in **millimetres** (a share of the distance
   would call a radiator 80 mm off a wall "the wall"), and that plane's meeting line with
   this one runs along the stretch. It is an opening when the points lie clearly behind
   this plane and the scan holds nothing there to be an object. Everything else is a thing:
   points on this surface's own plane (a rug, a picture), a mirror, a glass door, missing
   depth. Thing beats room.
3. **The line.** Against a plane: the two planes' meeting line, one per pair, used by both
   surfaces, the one drawn first reaching `level.UNDERLAP_PX` under the other. It needs no
   line in the photo, which is D8. Which planes give it, the scan's own or the upright
   refits, is the probe's answer. A seam the scan already drew straight is not moved. At an
   opening: today's snap to a line of the photo, with today's reach; else a line through
   the plane's vanishing point fitted in the photo's pixels and taken only where the
   outline stays within today's tolerance of it; else today's free fit.
4. **The order.** Classify first, then cut the outline into room stretches and the rest.
   The wide reach exists only around a planes' line. The arc test and the corners' reach
   stay at today's tolerance.
5. **What a person drew.** A save from "Fix a surface" also stores the pixels the person's
   own strokes put in or cut, as `<id>.drawn.png` beside the surface's alpha, kept by
   `save_scan`, read by `load_scan` and merged with the record of an earlier fix. A stretch
   within today's tolerance of them is treated as today. A hand-made surface that did not
   start from the scan's outline, or has no such record (every fix saved before this
   stage), is treated as today, whole.

Done means, if built:

- New `pipeline/room_edges.py`, arrays in and arrays out, on the model's mm: the answer per
  outline point with the plane across it, the planes' line in the photo, and `on_plane`
  (which pixels' points lie on a given plane), which 5.3a also uses.
- `straighten.straighten_alpha(alpha, image_bgr, lines=None, forbid=None, edges=None)`.
  Without `edges`, today's result, bit for bit: every one of today's eighteen calls passes
  at most four arguments.
- `config.straight_edges_enabled()` reads `MARBLE_STRAIGHT_EDGES` on every call.
- The compose applies it to the floor, every plain wall and a countertop's top.
- **Left alone:** a clad object's faces, a worktop's front faces and the strip above its
  slab seam, the seam of two walls (`level.corner_seams` owns it), stretches along the
  photo's border, the editor's `/api/render` preview. With the skirting on, 5.3a's `under`
  owns the floor's edge at a wall's foot.
- When B1 is built, a stretch it marked as a confident outline is never refitted here.
- The benchmark gains two measures, on edges taken from the **truth** masks, over stretches
  at least today's minimum run long. **Straightness:** the share of the drawn edge within
  1 px of one straight segment. **Position:** its median distance in px from the truth's
  edge. Straightness alone would pass a straight line in the wrong place.
- All three reference harnesses clear `MARBLE_STRAIGHT_EDGES`.

Known limits, said now. [judgement]

- Beside a thing nothing changes: no new bare strip, and no straighter edge either. That
  includes the owner's window until the scan finds the low wall.
- The line is as good as the two fitted planes. A wall the scan did not fit has no line.
- The ray-cast test rooms have exact depth at a seam, and real depth rounds it. A test
  room that smooths its depth over about 25 px at the seam is part of the stage, and the
  real rooms are still the judge.
- Rooms fixed by hand before this stage keep today's edges on the fixed surface.
- `SEAM_REACH` is a starting value, tuned on the tuning rooms only.
- B1's stage 1D (free edges redrawn from zoomed crops) overlaps with this. It is judged
  again after this stage, on what is still ragged.

Files. The probe: new `backend/scripts/edge_probe.py` and `docs/edge-probe-<date>.md`,
read-only on everything else. The build: new `backend/app/pipeline/room_edges.py`;
`backend/app/pipeline/straighten.py`, `countertop.py`, `scan.py` (the drawn record in
`save_scan` and `load_scan`), `config.py`; `backend/app/api/compose.py`, `api/rooms.py` (the
save); `backend/app/services/drawing.py`, `services/selections.py`,
`services/geometry_cache.py`; `backend/scripts/benchmark.py`, `backend/app/benchmark.py`;
tests: new `tests/test_room_edges.py`, new tests in `tests/test_straighten.py`,
`tests/test_api.py` and `tests/test_benchmark.py`, `tests/synthetic.py` (additive only), the
three `SWITCHES` tuples; `README.md`, `CLAUDE.md`.

Gate, on the holdout and, apart, the five edge rooms. All on the drawn result, with the app
on a **copy** of the storage (section 8).

| Measure | Line |
|---|---|
| Reference images with the switch off (all three harnesses) | identical |
| The pinned safety tests, and their twins through the compose with the switch on | pass unchanged |
| Object eroded (A1) | not up in any room |
| Untiled strip beside things (A1's halo) | not up in any room |
| Straightness | median up; no room down |
| Position, on rooms whose truth has the edge | median at most 3 px; no room worse than today by more than 1 px |
| Photo showing on a seam both of whose surfaces are laid | not up in any room |
| Floor, wall and countertop IoU | no room down by more than 0.01 |
| Compose time | at most 10 % slower than today |
| Crops of every room edge with a contrasting tile, before and after, read by someone who did not build it | no wobble on an edge between two surfaces the scan found; no tile on anything standing in the room; no bare strip wider than before; no seam moved that was right |
| The real app in a browser | a room from the probe's list, switch on, read on a screenshot by an agent that did not build it |

### 5.4 Part B3: the countertops the label model misses (two trials; its own yes)

**Expect "inconclusive".** Five failures among twelve kitchens cannot carry a decision: 3 of
5 found has a 95 % interval of 23-88 %. The trials are worth running because they are cheap
and say how many more kitchens are needed. Two other label models already failed on the same
bare slabs. [measured] [review]

- **3A, a text-prompted finder.** A script runs `IDEA-Research/grounding-dino-tiny`
  (Apache-2.0 by its card, loads through `transformers`) with phrases **written down before
  the first run**, turns its boxes into masks with the SAM 2.1 already loaded, and keeps a
  candidate only when the geometry agrees (a level plane 600-1200 mm above the floor, at
  least 600 x 250 mm). It reports per kitchen, counts false worktops in **every** room,
  working kitchens included, and gives intervals. First step: a probe that the model loads
  and runs on this machine.
- **3B, the fine-tune that was never run.** First the known defect: the script trains with
  the "sum" folding (`finetune_labeler.py` line 155) while the app labels with "top1". Then
  the export without the holdout rooms, a fine-tune with the backbone frozen, and the
  benchmark on the holdout. The script's own note says a frozen backbone suits "a few hundred
  photos"; we have 24 rooms.

Files: new `backend/scripts/find_counters_trial.py`, `backend/scripts/finetune_labeler.py`,
`backend/scripts/export_training.py`, `backend/tests/test_finetune.py` (new tests only), new
`backend/tests/test_counters_trial.py`; outputs under `backend/storage/models/`,
`backend/storage/datasets/`, `backend/storage/diag/`.

No line decides integration from these numbers. The report states the kitchen count below
which no decision should be taken.

### 5.5 The order

```
First:    the hour on the owner's window room (read-only; page one's box is filled in from it)

Part A:   A1 measures ──► baseline
          A2 trace        A3 lock        A4 census        A5 proposal      (independent)

Then:     B2E probe ──► (build only if it says so) room_edges.py, straighten.py ──► wiring ──► gate
          B2S skirting.py and the browser's files ─► B2S wiring ──► gate   (after B2E's gate, or its parking)

Part B:   B1 probe ──► 1A ──► 1B ──► 1D ──► gate ──► (1C, if ever)         (after sellers)
          B2 core (new files) ───────────────────► B2 wiring ──► gate      (after B1 lands)
          B3A trial script                                                 (independent)
          B3B fold fix and export                                          (needs A1's holdout file)
```

B1 and B2 both edit `coverage.py`, `scan.py`, `straighten.py` and `api/compose.py`, so their
wiring is serial. B2E and B2S come first, by the owner's order. They share `api/compose.py`
with each other and with B1 and B2, and B2E shares `straighten.py` with B1: no two wirings
run at the same time, and B1 starts from B2E's `straighten.py`. One GPU job runs at a time, and none while you demo from this laptop.

## 6. What changes: structure, code, architecture, operation

| Area | Part A | Part B | Reference |
|---|---|---|---|
| File structure | one new script data file, new docs | four new pipeline modules (`room_edges.py`, `skirting.py`, `surface_edges.py`, `footline.py`), their tests, two scripts (the probe, the countertop trial). **No restructuring.** | `docs/PROJECT.md` "Where new code goes" |
| Layers | no | no: the new modules take arrays and return arrays | `tests/test_layers.py` |
| Code | scripts, one switch in `labels.py`; the drawn outlines moved into one function of `services/drawing.py`; a fix in `layout.py` behind `MARBLE_LOW_WALLS`, only if the trace ends in one | B2E: `straighten.py` takes the room's planes, the save records what a person drew. B2S: the compose draws a band. The rest: `segment.py` a crop call with logits; `objects.py` a new branch; `coverage.py` one cut function and a cut on the floor line; `scan.py` new stored fields; `level.py` a per-wall correction; `straighten.py` no inset where an edge is known | section 5 |
| Architecture | no | one addition: a step that looks at the photo at full size, and two new pieces of state inside the scan | section 1, facts 3 and 4 |
| Database | no | no table, no column, no migration | `models._migrate` untouched |
| API and frontend | no | B1, B2, B3: no route, no request body, no key added to the scan block the browser reads. **B2S only:** one optional field in the compose's request (`skirting`), one key in its answer, one checkbox in the room view. No new route. | `routes.json`, `apiContract.test.ts` untouched |
| Persisted names | no | additive only: new optional keys in `scan.json`, (B2E) one new optional file per hand-fixed surface, `<id>.drawn.png`, and (B2S) one optional part in the room link, written only when the skirting is off. Old scans read as before. Old links still open; once the skirting's default is on they open **with** the skirting. | `docs/PROJECT.md` |
| Settings | `MARBLE_LABEL_FALLBACK`, `MARBLE_LOW_WALLS` (only with a fix from A2) | `MARBLE_STRAIGHT_EDGES`, `MARBLE_SKIRTING`, `MARBLE_ZOOM_REFINE`, `MARBLE_ZOOM_RING`, `MARBLE_FOOT_LINE`; all read per call, all in the README | `tests/test_readme.py` |
| Operation | none while `MARBLE_LOW_WALLS` is off; on, new scans may find one more wall | an upload gets slower by the crops (ceiling: 10 s on 1600 px). Rooms already scanned keep their scan until you ask for a rescan. No fifth model on the GPU except in trial 3A. B2E and B2S change no scan that exists: they act when the room is composed, so every room already scanned gets them the day each switch is on (a surface fixed by hand before B2E keeps today's edges), and the compose is a little slower (ceilings: 10 % and 20 %). B2E adds one file to a scan when a surface is fixed by hand from then on. A2's fix, if it lands, shows only in rooms scanned after it, or after a rescan you ask for. | `scripts/rescan_rooms.py` |
| Dependencies | none | 3A only: one model download through the `transformers` already installed (size not confirmed) | `backend/requirements-ml.txt` |

## 7. Permissions: what may change, what may not, what needs your word

**May change, and only in the stage that names it:** the files listed under each stage in
section 5, plus `README.md`, `CLAUDE.md` and `docs/PROJECT.md` for the documentation of what
was built, and new files under `docs/`. A task that finds it needs a file not on its list
stops, says which and why, and waits; it does not widen its own fence.

**May not change:**

| What | Why |
|---|---|
| `backend/tests/reference/*.png`, `backend/tests/reference_compose/*.png` | They are the record of what the renderer did. A stage that moves one with its switch off has a bug. |
| The pinned safety tests: `test_floor_textured_box_with_exact_labels_is_kept`, `test_floor_textured_leg_with_exact_labels_is_kept`, `test_leg_narrower_than_the_point_grid_is_kept`, `test_unrefinable_labels_are_kept_and_grown`, `test_object_alpha_is_conservative`, the `test_gate_*` tests of `test_coverage.py`, and for A2's fix `test_wall_below_the_counter_height_is_not_tiled` and `test_cabinet_labelled_wall_is_not_a_wall` | They hold "no tile on an object". A task that needs to edit one has gone wrong. |
| Existing colours, labels and part codes in `backend/tests/synthetic.py` | The reference images are rendered from them. |
| `backend/app/auth.py`, `api/accounts.py`, `api/catalogue.py`, `api/files.py`, `storage.py`, `models.py`, `tests/test_tenancy.py` | Nothing here touches who may see what. |
| `frontend/`, outside the files stage 5.3a names | No other stage needs it. |
| Routes, tables, columns, existing `scan.json` keys, surface ids, existing `MARBLE_*` names, the link format | Persisted names never change. 5.3a adds one optional part to the link and one optional field to the compose's request; it renames and removes nothing. |
| `.env.local` | Never read, never edited. |
| `backend/storage/` outside `diag/`, `benchmark/results/`, `models/`, `datasets/` | Customers' rooms and your data. Read-only. |
| `researchh/`, `fall_image/`, `docs/flaws.md`, `docs/benchmark-2026-12-01.md` | Your untracked files. `git clean` is never run. |

**Customers' photos.** [read: `CLAUDE.md` gotchas]

- No room photo, crop or dataset leaves this machine. Reviews are done by agents of this
  session's own provider; no other vendor's model is sent a photo or a crop.
- The export and the fine-tune copy customers' photos into `storage/datasets/` and into a
  model's weights. Both are deleted when their report is written, unless you say keep.
- Crops written to `storage/diag/` are deleted after the gate they were made for.
- A browser check that needs a rescanned room runs against a **copy** of the storage
  (`MARBLE_STORAGE` pointed at it), deleted afterwards. Your rooms are not rewritten.
- Whether your sellers' and customers' terms allow training on their photos is yours to say
  before 3B runs.

**Needs your word, each time:**

| Action | Why |
|---|---|
| Starting any stage of Part B other than 5.3b and 5.3a, which D1 covers | Each has its own cost and its own odds. |
| Turning a new switch on by default (one line in `config.py`, its own commit), and the re-freeze of reference images that follows | It changes what every customer sees. You get the numbers and the crops first. Agents never touch `.env.local`, so "on" is a default in the code and "off again" is one line you or the deploy's settings add. |
| Any choice among D10's options | It is the one place where the owner's rule and "no tile on an object" pull against each other. |
| A fix from A2 that moves a reference image | The same. |
| `scripts/rescan_rooms.py --run` | It rewrites customers' scans. |
| A merge into your branch, a push, a deploy | D5 covers commits on the side branch only. |
| Installing CascadePSP or ViTMatte weights, a gated download (SAM 3), any spend | Licence and money. |
| Weakening any test, gate or guard | Never done to make a stage pass. |

## 8. Commands

Run from the repository root in Git Bash. "New" marks what this plan adds.

| Command | What it does | Why | When |
|---|---|---|---|
| `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings` | The whole backend suite | Every task must leave it green | Before a stage starts (the count is written down) and after every task |
| `... -m pytest -q -p no:warnings tests/test_objects.py::test_name` | One test | The failing test is written and seen to fail before the code | While building |
| `cd backend && .venv/Scripts/python scripts/freeze_reference.py --check` | Compares today's renders with the frozen ones, pixel by pixel | Proves a switch that is off moved nothing | After every task that touches `pipeline/` |
| `... -m pytest -q -p no:warnings tests/test_compose_reference.py` (without `FREEZE_COMPOSE`) | The room view's references | The same proof for the compose path | After every task that touches `pipeline/`, `level.py` or `api/compose.py` |
| `cd backend && .venv/Scripts/python scripts/benchmark.py --run` | Scans every benchmark room in memory and scores it; writes one result JSON; 78 s on this laptop | The judge of every stage | A1's baseline, then at each gate |
| `... scripts/benchmark.py --run --split holdout` (new) | The same, on the 12 rooms nothing is tuned on | A gate judged on the tuning rooms proves nothing | At each gate |
| `... scripts/benchmark.py --compare A.json B.json` | Before against after | The gate's table | At each gate |
| `... scripts/edge_acceptance.py --rooms <ids> --out storage/diag/<name> --json storage/diag/<name>.json` | The halo per object, with crops | The halo's number and the pictures | B1's gate |
| `nvidia-smi --query-gpu=memory.used --format=csv -l 1` | The GPU's memory every second | Paging turns seconds into a minute and raises no error | During a timed scan |
| `MARBLE_STRAIGHT_EDGES=on`, `MARBLE_SKIRTING=on`, `MARBLE_ZOOM_REFINE=on`, `MARBLE_ZOOM_RING=on`, `MARBLE_FOOT_LINE=on` in front of a command (new) | Turns a stage on for that process | All are off by default | Gates and acceptance runs |
| `... scripts/edge_probe.py --rooms <ids> --out storage/diag/edge-probe` (new) | For every edge of the room in the benchmark's truth: how far it wobbles, what is across it, which step made the wobble | Decides whether B2E is built | Before B2E; read-only on the rooms, no model loaded beyond a scan in memory |
| `... -m pytest -q -p no:warnings tests/test_straighten.py tests/test_room_edges.py` (the second file new) | The straightener's tests, old and new, and the room / opening / thing answer | B2E; no model is loaded | While building B2E |
| `MARBLE_STRAIGHT_EDGES=off` or `MARBLE_SKIRTING=off` in the server's settings, then a restart | Takes a stage away again after its default was turned on | A seller complains; no data changes | Whenever you want it gone |
| `... -m pytest -q -p no:warnings tests/test_skirting.py` (new) | The skirting's own tests: the module on ray-cast rooms, and the compose with the switch on and off | B2S; no model is loaded | While building B2S |
| `MARBLE_LABEL_FALLBACK=off` in the deploy's settings (new) | A failed label model means "scan unavailable", never SegFormer | The licence lock of A3 | Every commercial deploy |
| `... scripts/zoom_probe.py --rooms <ids>` (new) | The installed SAM 2.1 on zoomed crops: outline shift, time per crop, crops per room, GPU peak, and its answer on the synthetic camouflage scenes | Decides whether B1 is built, and is one line of its gate | Before B1, and at its gate |
| `MARBLE_STORAGE=<copy> .venv/Scripts/python -m uvicorn app.main:app --port 8010` | The app on a copy of the storage | The browser check must not rewrite your rooms, and every compose writes a render | The gates and browser checks of B2E, B2S, B1 and B2 |
| `... scripts/export_training.py --out storage/datasets/<name> --exclude-rooms scripts/benchmark_holdout.json` (flag new) | The logged fixes as a dataset, without the holdout | Input of the fine-tune | B3 |
| `... scripts/finetune_labeler.py storage/datasets/<name> --out storage/models/oneformer-finetuned-<date>` | Fine-tunes the label model, backbone frozen | B3; needs the GPU alone | B3 |
| `... scripts/find_counters_trial.py` (new) | The text-prompted finder on the 36 rooms | B3's report | B3 |
| `cd frontend && npm run build && npm run test` | Type-check, build, vitest | Only B2S changes frontend files | After every B2S task that touches `frontend/` |

Upload time is measured by timing the scan in memory on real rooms (A1), not with
`scripts/bench_scan.py`: that script needs photo files, and the only ones outside customers'
storage are four synthetic scenes with almost no outlines.

## 9. Test cases

Tests never load a real model: they use fake SAMs and the ray-cast `Scene` of
`tests/synthetic.py`. Real-model checks are scripts. `Scene` cannot express some of what is
needed (an opening, true sub-pixel coverage, a skirting, a fake SAM with logits), so each
stage adds those as **new optional** scene features that leave every existing scene's pixels
unchanged.

**A1** (`tests/test_benchmark.py`)

1. Identical masks: outline 1.0 at 2 and 3 px; seam 0; gap 0; climb 0; object eroded 0.
2. A seam shifted by k px (k = 1, 3, 6) reads k.
3. A bare strip 4 px tall along the seam reads as gap, and not as climb.
4. Floor tile 5 px up the wall reads as climb, and not as gap.
5. An object grown by 2 px lowers the rim and leaves the halo; an object shrunk by 2 px
   raises "object eroded".
6. An edge with a loop record is counted as "drawn by a person"; the same edge without one
   is not.
7. The holdout file's rooms are all benchmark rooms, none is an edge room, and the export
   with `--exclude-rooms` contains none of them.
8. On a scene whose compose straightens an edge, the scan's number and the drawn number
   differ, and each is reported under its own name.
9. A `--run` still writes nothing of a room (the existing test stays).

**A2** (`tests/test_layout.py`, only if the trace ends in a fix; the scene is built to
reproduce what the trace found and is seen to fail on today's code first)

1. `MARBLE_LOW_WALLS` unset: the scan of every scene below is today's.
2. On, a room with a window in the far wall and a low wall under it (a new, optional scene
   feature): the scan has a wall surface that covers the low wall, and the floor's edge
   against it is the two planes' seam.
3. On, `test_wall_below_the_counter_height_is_not_tiled` and
   `test_cabinet_labelled_wall_is_not_a_wall` pass unchanged.
4. On, three look-alikes stay objects: the wall seen between a console table's legs, the
   wall under a wall-hung basin, a radiator under a window.
5. On, without the label model's classes: today's scan.

**A3** (`tests/test_labels.py`)

1. With the lock off and the chosen model failing, no labeller is returned and the scan says
   "unavailable". With the lock at its default, today's fallback.

**B1** (`test_zoom_refine.py`, `test_objects.py`, `test_coverage.py`, `test_surface_edges.py`)

1. Both switches off: the scan and the compose of every reference scene are today's.
2. A fake crop SAM with the true logits: the outline is within 1 px of the truth on a box
   and a thin leg.
3. A fake crop SAM that is **confidently wrong by 2 px into a camouflaged leg**, box and
   narrow leg: zero tile on the object's body. (SAM alone releases nothing.)
4. SAM and depth agree, or SAM and a colour step agree: the label's halo is released.
5. A fake SAM that fails or returns nothing: today's path, no exception.
6. After the crops, a click gives the same mask as today.
7. A fixture under a label three times its width: its own outline, not the label's.
8. A scan saved, fixed by hand, split, rescaled and reloaded still has what the stage
   stored, and the hand-fixed surface is cut by the same rule as a scanned one.
9. A free floor edge at an opening: within 2 px of the truth, where today's is the label's
   staircase.
10. With `MARBLE_ZOOM_RING` on: no ring where both kinds of evidence back the outline, and
    exactly today's ring everywhere else.
11. A scan made before the stage still loads and composes.
12. A straight run covered by a stored confident outline is drawn on that outline, not 1 px
    inside it; a run without one is inset as today.

**B2** (`test_footline.py`, `test_level.py`)

1. A scene with a skirting: both lines found within 2 px; the lower is the floor line.
2. A wall plane 1 % too far: the drawn seam lands within 2 px of the true line.
3. No visible line (same colour, or furniture along the whole foot): bit for bit today's.
4. A tiled floor with a joint parallel to the wall, near it: the joint is not the floor line.
5. A dado line, or two wall-tile joints 80 mm apart above a hidden foot: not a skirting.
6. A skirting of the floor's own tile: found by the depth, and the floor tile does not climb.
7. Two walls at a corner: both floor lines meet at the corner; joints 600 mm up still agree
   on both walls (the existing `test_level.py` contract).
8. The correction is stored, survives a fix and a reload, and the compose uses it; a scan
   without one composes as before; switching the setting does not serve a stale frame.
9. No pixel on the floor line shows more than a set share of the photo (no hairline).
10. What is drawn on the skirting is tested under B2S below.

**B2E** (only if the probe says build; new `tests/test_room_edges.py`,
`tests/test_straighten.py`, `tests/test_api.py`, `tests/test_benchmark.py`)

`tol` is today's tolerance for the test image's size. Scenes are ray-cast. "Rounded depth"
is a new, optional scene setting that smooths the points over about 25 px at a seam, as the
real depth model does; every seam test runs with it and without.

1. `MARBLE_STRAIGHT_EDGES` unset: `straighten_alpha` with `edges` gives the array it gives
   without, element for element, and the compose's image is today's.
2. The answers, each on its own scene. Room: a floor against a wall, a wall against the
   floor at its foot, a worktop against the wall behind it. Opening: a doorway in a wall.
   Thing: a floor against a box standing mid-room, a worktop against a box standing on it,
   a rug on the floor, a mirror on a wall, a radiator 80 mm off a wall seen from 3 m, a box
   whose ring of depth points is missing.
3. A floor whose far edge wobbles by 2.5 x `tol` around the true seam, the wall found: the
   drawn edge is within 2 px of the planes' line all along. Switch off: the wobble stays.
4. The same where floor and wall are one colour (no line in the photo): the same result.
5. Floor and wall both laid: their two edges are one line, and at most 1 % of the seam's
   pixels show the photo.
6. Pixels beside the floor that the scan holds to be an object (the owner's window before
   A2 finds the wall): not one of them gains tile, and the result there is today's.
7. A cabinet the label model called wall and the scan dropped: the compose's image with
   the switch on is today's, pixel for pixel (the twin of the pinned
   `test_cabinet_labelled_wall_is_not_a_wall`).
8. A thin leg standing on the seam that the scan holds to be an object, too thin for the
   depth grid to see: zero tile on the leg and on its margin. The same for a box whose
   labels come from a map enlarged in 7 px blocks.
9. A box in front of the edge: the outline around the box is unchanged pixel for pixel, and
   the edge on its two sides is one line.
10. Lines of the photo that are not the edge: a floor joint parallel to the seam and 2 x
    `tol` from it, a skirting with a line at its top and at its foot, a shadow line 3 px
    inside a thing. None is taken as the edge, and no pixel of a thing gains tile.
11. A wall 6 degrees off square to the floor's axes: the floor's edge follows the planes'
    line, with no wedge wider than 2 px at either end.
12. A stretch that bends one way, with a sag between today's arc limit and 3 times it (a
    round worktop's end): unchanged.
13. A wall's edge at a doorway, no line in the photo: straight, and pointing at the upright
    vanishing point within 0.5 degrees.
14. Two room edges meeting at a corner: one sharp corner at their lines' crossing, no notch.
15. No depth points, or no floor: today's result.
16. A room measured to scale 1.5: the drawn edge is where it is at scale 1, within 1 px.
17. A seam the scan drew straight, with the upright refit's line 5 px from it: not moved.
18. A floor fixed with one small loop: the rule applies away from the loop, and nothing
    within `tol` of the person's strokes moves. The record of the strokes survives a second
    fix (both fixes' strokes are in it), a split save, the removal of another surface and a
    change of the room's scale. A hand-made surface without the record: today's result.
19. A rectangular worktop whose back edge wobbles against the wall: straight on the planes'
    line. An L-shaped worktop keeps its inner corner sharp. A sink's hole and the strip
    above the slab's seam are unchanged.
20. `straighten_alpha` with a plane seen nearly edge-on: no error, today's result.
21. Straightness reads 1.0 on a polygon's mask and falls as its edge is made to wobble; it
    ignores stretches shorter than the minimum run. Position reads the shift in px when the
    polygon is moved.

**B2S** (`tests/test_skirting.py`; the browser's in `restore.test.ts`, `adjustPanel.test.tsx`,
new `skirtingSwitch.test.tsx`)

The floor's and the wall's product are two flat colours, so "reads as the floor's tile" is
the nearer of the two. Heights are real mm above the wall's floor line.

1. `MARBLE_SKIRTING` unset: the compose's image with `skirting` true, false and left out is
   one image, pixel for pixel, the same as the image made before this stage (the compose's
   reference), and the answer says `"none"`. The editor's `/api/render` gives the same
   image with the switch on and off.
2. On, floor and wall laid, `skirting` left out: 50 mm up reads as the floor's tile, 150 mm
   up as the wall's; the answer says `"on"`.
3. The same room with `skirting: false`: 50 mm up reads as the wall's tile, no pixel of the
   wall's foot reads as the floor's, and the answer says `"off"`.
4. Only the floor laid. On: 50 mm up reads as the floor's tile and 150 mm up is the photo's
   own pixel. Off: the image is test 1's.
5. Only a wall laid. On: the image is test 1's. Off: 50 mm up reads as the wall's tile.
6. A room measured to scale 2: the band is half as many pixels tall as in the same room
   unmeasured, within 1 px.
7. A box standing on the floor against the wall: no band pixel and no foot pixel on the
   box's body, on and off. Run three times: the box labelled object, labelled **wall**,
   and a leg labelled wall that is narrower than the depth grid (the twin of the pinned
   `test_leg_narrower_than_the_point_grid_is_kept`). Zero foot and band pixels on each.
8. A room without depth points: both settings draw test 1's image, and the answer is
   `"none"`.
9. A clad box in front of the wall: its faces carry no band, and they cover the band behind.
10. Two walls at a corner: the band's top edge is on the same row on both, within 1 px, no
    pixel of the corner's strip shows the photo, and the band's joints run on through the
    corner. Again with one wall laid and its neighbour not.
11. A split wall with one part set to "no tile". Off: that part's foot is the photo, the
    other part's foot is its own tile. On: the band runs along both. A split **floor**: the
    band carries the floor layer's tile, not a part's.
12. A 600 x 600 mm floor product with a dark 4 mm grout, the floor laid staggered and
    turned 45 degrees: no grout row inside the band, upright joints every 600 mm from the
    frame's corner, and the band's top row is a joint (its grid starts at the frame's `u`
    and 100 mm above the floor line).
13. A scene with an 80 mm green skirting (`Scene(skirting_mm=80)`, new and optional), floor
    and wall laid, run three times. Skirting labelled wall, and labelled floor: no green
    pixel is left between the floor's tile and the wall's, on or off. Labelled object: no
    band pixel on it, and the answer still says `"on"` (the known limit, D10).
13a. Only the floor laid, a second wall seen through a doorway that the floor does not
    reach: no band on that wall.
13b. The floor's outline wobbling 4 px above the floor line: the band's bottom edge is
    straight within 1 px.
13c. A wall whose light falls off towards the floor: the band's brightness follows the
    wall's on the same rows, within a set tolerance.
13d. With `MARBLE_BAND` on: the band's pixels are counted as tiled.
14. One product on both floor and wall: the compose answers 200, on and off.
15. `skirting.band` is never more than `skirting.foot`; `foot` returns its input for a wall
    that already ends on its floor line; a wall whose outline stops more than 200 mm above
    the line is not closed.
16. `roomLink(id, "wall", layers)` is today's string, character for character; with `false`
    it has `&skirting=off` before `&layers=`.
17. `parseRoomLink`: a link made before this stage gives `skirting: true`; `&skirting=off`
    gives `false`; `&skirting=banana` still opens the room, with the skirting on.
18. The first compose of a room sends `skirting: true`. After the checkbox is clicked the
    next compose sends `false` and the address bar holds `&skirting=off`. A compose that
    fails hides the checkbox again; an answer that arrives after a newer request is ignored.
19. The checkbox shows under Wall and under Floor after an answer of `"on"` or `"off"`. It
    does not show under Countertop, nor after `"none"`.
20. A second room opened from another link starts with the skirting on.

**B3** (`tests/test_finetune.py`, new `tests/test_counters_trial.py`)

1. `finetune_labeler` trains with the folding rule the app uses.
2. The trial script on a room without a kitchen reports zero candidates, not an error.

## 10. When something breaks

1. **Reproduce first.** The failure is made to happen again, on purpose, before any suspect
   code is read. A failure that cannot be reproduced is written down as such, not "fixed".
2. **One cause, one failing test, one fix.** The test that shows the bug is written and seen
   to fail, then the fix, then the whole suite.
3. **Two fixes that did not hold end the patching.** The third move is a fresh diagnosis by
   an agent that has not seen the attempts and reads the code and the failure cold.
4. **A pinned test is never edited to pass.** If a task seems to need that, the task is
   wrong: it stops, its files go back, and the reason is written into the stage's record.
5. **A reference image that moved with the switch off is a bug**, found by bisecting the
   stage's own edits, never by re-freezing.
6. **Out of memory or paging:** nothing else is on the GPU, the crops' batch is lowered, and
   the peak is measured again. A stage that cannot stay under 5.5 GB does not pass.
7. **A missed gate is a result.** The switch stays off and the numbers go into `docs/`.
8. **Going back.** Every stage is one switch (off is today's behaviour) and one set of files.
   With decision D5 each task is one commit on the side branch and is reverted as one.
   Without it, the shadow history the earlier plans used (`.superpowers/g`) restores any file.
9. **A class, not an instance.** A defect found in one place is searched for in its siblings
   before the task closes.
10. **A seller complains about a stage that is on.** Set its switch to `off` in the server's
    settings and restart. That is the whole of it: nothing was written to a scan, a room or
    a link that has to be undone. For the skirting, the customer's own checkbox does the
    same for one room.

## 11. Who does what

The main session orchestrates: it holds this plan, hands out the tasks, runs every GPU job
(one at a time), reads every agent's result on disk before trusting it, and writes the stage
records. Agents get the outcome, the files they may touch, the tests that must stay unchanged
and the command that proves the task, never a script of steps.

| Task | Difficulty | Agent | Why |
|---|---|---|---|
| A1 measures, the holdout file, the export flag | medium, but the provenance of "edges a person drew" is subtle | Opus | A wrong measure misleads every later stage |
| A2 trace of the dropped walls | medium, a diagnosis | Opus | Reading a pipeline for the step that removes a right answer |
| A3 the lock and the README | low | Sonnet | A switch and its tests |
| A4 census | low, needs eyes on photos (D2) | Sonnet | A judgement per photo, written to a table |
| A5 the wall-rule options | medium | the main session | A product proposal from numbers |
| B1 probe | low | Sonnet builds, the main session runs it | A throwaway script on the GPU |
| B1 1A-1D | **high**, the core risk | Opus | Judgement about evidence and the safety rule |
| B2 `footline.py` and its tests | **high** | Opus | New files, real design choices |
| B2 wiring | high | Opus, after B1 lands | Shared files |
| The hour on the owner's window room | medium, needs eyes on photos (D2) | Opus | It decides what 5.3b can promise; done first and alone |
| B2E probe | medium | Sonnet builds the script, the main session runs it and reads the table | A measurement, not a design |
| B2E `room_edges.py`, the straightener, the save's record, the compose | **high**, and its design was wrong twice on paper | Opus builds from the probe's table; a second Opus that has not seen the build reviews the design before any code, and `room_edges.py` before the wiring | It moves the line between "tile" and "not tile" on every room; the safety rule is the hard part |
| B2S `skirting.py`, its tests, the compose | medium-high | Opus | Where a wall's foot may be closed without tiling furniture is a judgement |
| B2S the room view's checkbox and the link | low | Sonnet | The interface is fixed in 5.3a; a field, a checkbox, three test files |
| B3A script, B3B fold fix and export | medium | Sonnet builds, the main session runs the GPU jobs | Scripts and reports |
| Review of each stage | high | a model that did not build it: Opus in audit mode for Sonnet's work, the main session for Opus's | The builder never grades its own build |
| The picture check at each gate | fresh eyes | a new agent with the before and after renders and no account of what was built | The same rule |

Independent tasks run side by side (A1 to A5; B2's new files beside B1; B2S's module beside
its browser files; B3's two arms).

## 12. The run rules

- **The run covers what you approved and no more.** A yes to this plan starts the hour on
  your window room, then A1 to A5, then 5.3b's probe and, only if the probe says build,
  its stage, then 5.3a. It does not start the rest of Part B, and it turns no switch on.
- **The first hour and the probe report before anything of theirs is built.** You get the
  seven facts and the picture, then the probe's table. If the first lands on page one's
  second or third row, or the probe says park, I say so then, not at a gate.
- **Inside that, it does not stop** until every task is done or parked. Done means its line
  passed on evidence; parked means it was missed or blocked and that is written down.
- **A blocked task never holds the others.** The run moves to the next independent one.
- **It stops only for** the actions in section 7's last table, and at the end.
- **Nothing is called done on a step.** A green suite and a result file are steps. Done is
  the line's table filled with numbers and the reference checks run after the last edit. For
  B1, B2, B2E and B2S, done also needs a real room opened in a real browser through the real app
  with the switch on, the screenshot read by an agent that did not build it. For B2S that
  check flips the room view's *Skirting* checkbox both ways and reloads the link.
- **Status is short and regular.** One line when a task starts and ends, the table when a
  stage ends. The run says its expected length up front and says when it slips.
- **The GPU is yours first.** Tell me when you demo from this laptop; no GPU job runs then.

Rough sizes, all estimates: Part A a day and a half to two days (the benchmark's new
measures, a trace of three rooms, a census of 36 photos, a proposal). B2E half a day for
the probe and, if built, three to four days: it grew in review, and it is serial with B2S
because both edit the compose. B2S two days. So what one yes starts is **five to eight
working days if no gate fails** (five if the probe parks B2E), longer on
days you demo from this laptop, since the browser check loads all four models. B1 two to
three days including the probe. B2 two days. B3 a day per arm.

## 13. Decisions that are yours

| # | Decision | My pick | If you say otherwise |
|---|---|---|---|
| D1 | What a yes starts | **Decided by you on 2026-12-06:** straight edges (5.3b), the low wall and the skirting (5.3a) right after Part A. **Mine, not yet answered by you:** the rest of Part B waits for five sellers, and the public deploy does not wait for any of this. Nothing starts before your yes to this plan. | My caution stays on the record: this is five to eight working days inside your fourteen, and edge work has missed its gate three times before. A missed gate leaves its switch off and costs nothing a customer sees. I would deploy first. |
| D2 | May agents open room photos and crops on this machine (the census, the picture checks, finding the window room)? | **Decided by you on 2026-12-06: yes,** on this machine only, crops deleted after each gate. | Settled. |
| D3 | What happens to a skirting | **Decided by you on 2026-12-06.** On by default: a skirting of the floor's tile, upright, at the foot of the walls. Switched off in the room view: a laid wall carries its own tile down to the floor line, never the floor's. Built by stage 5.3a. (My earlier pick, the wall's tile always covering the skirting, is withdrawn.) | Settled. |
| D4 | Will you trace true edges on the 12 holdout rooms (floor lines and a few object outlines; one to two hours, in the editor)? | Yes, but only when B1 or B2 is about to start. | Fine-edge numbers stay "information", and those gates rest on the 3 px score and the picture check. |
| D5 | Commits | Each task is a commit on a side branch (`upgrade/edges`) in its own working copy, cut from the commit you name (the tree is on `tile-scan` today). Never on your branch, never pushed. | The work sits uncommitted in the same tree your deploy is built from. |
| D6 | Money and gated models for the countertop | None. SAM 3 on a rented GPU is reconsidered when B3's report is in. | The missed kitchens stay missed a little longer. |
| D7 | Calls I made inside the skirting (5.3a), yours to overturn | (1) 100 mm tall in every room. (2) One switch for the whole room, and anybody with the room open may flip it, a customer too; you said "if the seller desires", and there is no setting per seller. (3) On in every new room. (4) Cut from the floor layer's tile, laid straight, whatever the floor's own pattern. (5) With only the floor laid, a band only on the walls that floor reaches. | A height stepper (60-150 mm) is a small addition. A default per seller is a column and a setting on the seller's page: about a day. |
| D8 | An edge of the room where the photo shows no clear line | **Decided by you on 2026-12-06: still straight.** The app draws the best straight line. Stage 5.3b takes it from where two of the room's flat surfaces meet, which needs no line in the photo. | Settled. |
| D9 | Calls I made inside straight edges (5.3b), yours to overturn | (1) A measurement first; the stage is built only if at least a third of the wobble can be repaired safely. (2) Beside a thing, and beside anything the app takes for a thing, the edge stays exactly as today: no tile on it and no bare strip along it. Your rule gives way there. (3) A really curved edge (a round worktop, an arch) stays curved. (4) What a person drew by hand is not moved; the rest of a surface fixed after this stage is straightened. (5) An edge is taken from two surfaces only within three times today's tolerance of the outline (about 43 px on a 1200 px photo); beyond that the surface itself is wrong and the editor is the tool. (6) A worktop's front edge and its sink are left alone. | (1), (3), (4), (5) and (6) are a line each to change. (2) is the project's oldest safety rule; overturning it is the 2026-11-29 failure again, and I would not. D10 is where you can move it, narrowly. |
| D10 | Where the owner's rule and the safety rule collide: an edge or a skirting beside something the label model itself calls a thing (a low wall it took for a radiator; the photo's own skirting it took for an object) | **Open until the first hour's picture and A4's census.** My pick today: leave those places as they are, count them, and decide with the numbers. | The other way is to trust two fitted planes over the label model within a narrow band: a low upright plane at least a metre long that stands on the floor, or a strip no taller than 150 mm within 30 mm of the wall's plane. It makes more rooms right and will, in some room, put tile on a sideboard's plinth. |

Three things only you know, which reorder Part B:

1. **Which rooms your first sellers sell into.** If it is floor and wall tile, the countertop
   trials go last. If it is worktop slabs, they go first and need more kitchens before
   anything else.
2. **Where the app will be deployed and on what GPU.** Every budget here is this laptop's.
3. **What your sellers' terms say about using their customers' photos for training.**

**The challenge to my own plan.** The strongest case against doing any of this now: nobody
has complained yet, edge work hit its limit three times, the failures a seller sees first are
not edge failures, and you have fourteen days. My answer is that Part A is small, changes no
pixel a customer sees except by your word, and removes a licence trap you would otherwise
meet at the first invoice. If even that is too much this week, approve A3 alone.

## 14. Review record

**Red team** (2026-12-06): three independent reviewers read the first version against the
code. Two attacked the engineering and the measures (Opus, audit mode), one read it as the
owner (Sonnet). All were read-only; none opened a photo. No model from another vendor was
used, so the cross-vendor signal the skill prefers is absent. Their headline findings agreed
with each other. Each key citation was checked again in the code by the main session.

| # | Finding | Severity | Disposition |
|---|---|---|---|
| 1 | The benchmark's truth is the old method's own outline wherever nobody drew, safety ring included; a sharper method scores worse | critical | **Adopted.** A1 scores on edges a person drew, pairs every number, and D4 asks for traced edges. |
| 2 | The rim gate falls just by growing objects or dropping the ring; the pinned tests never run the new code | critical | **Adopted.** Halo plus "object eroded"; new camouflage tests through the zoom refiner with a confidently wrong fake SAM. |
| 3 | The plan does not change what a seller sees, and never says so | critical | **Adopted.** Page one says it; F9, the lock and the wall proposal moved first; Part B waits for sellers. |
| 4 | Plugged in at `get_refiner`, SAM's outline is redrawn by GrabCut and blocked by the 1.5 px rule; "confidence" would describe another outline | critical | **Adopted.** Own branch, no colour snap, two kinds of evidence required. |
| 5 | Relaxing the ring is the failed 2026-11-29 attempt under another name | high | **Adopted.** Named as a retry, separately switched, not needed by the rest. |
| 6 | The compose's straightener and the depth gate overwrite the gain; gates measured the scan, not the drawn result | high | **Adopted.** Gates read the compose's alphas; `straighten.py` and `api/compose.py` are in the file lists. |
| 7 | New scan-folder state is deleted at the first edit (`save_scan`) | high | **Adopted.** Stored as fields of the scan, with a save-fix-reload test. |
| 8 | A 2D line cannot be the walls' datum unless a plane moves; the frames' cache ignores the switch | high | **Adopted.** One per-wall plane correction; the cache keys on the switch. |
| 9 | The holdout contradicted the fine-tune's own split and could leak | high | **Adopted.** One committed holdout file read by all three scripts. |
| 10 | "6 s slower" doubles the upload and breaks the README's own target | high | **Adopted.** The ceiling is the README's 10 s; the probe counts crops per room. |
| 11 | The licence section read as clearance and buried the SegFormer fallback | high | **Adopted.** Page-one box; the lock is in Part A. |
| 12 | D2, the run rules and the deadline contradicted each other | high | **Adopted.** Part A / Part B; the run covers only what was approved. |
| 13 | The file fences did not match what the stages need (hand-fix path, five cut sites, `roomscale`, the freeze script) | medium-high | **Adopted.** Lists extended; a task that needs an unlisted file stops. |
| 14 | The line detector is not full resolution; labels cannot tell a floor-tile skirting from a grout joint | medium | **Adopted.** Detector proposes, gradient places; decided by depth and a colour step. |
| 15 | A shared anti-aliased seam leaves a hairline | medium | **Adopted.** The floor reaches under the wall's edge. |
| 16 | Stage 2 was sized before the census; a measurement from `docs/flaws.md` was dropped | medium | **Adopted.** Kill rule on the census; the crop trace is in A4. |
| 17 | Stage 3's lines were noise as statistics; 3B likely null | medium | **Adopted.** No integration line; "expect inconclusive"; phrases frozen first. |
| 18 | Customers' photos: export, crops, another vendor's model | medium | **Adopted.** Privacy rules in section 7; no other vendor; D2. |
| 19 | `Scene` cannot express several planned tests | medium | **Adopted.** Additive scene options named in section 9. |
| 20 | The timing command could not time real rooms | medium | **Adopted.** Timed in memory in A1. |
| 21 | Totals dominated by one room; "not up" without a tolerance; the 1 px score's distance | medium | **Adopted.** Medians and counts, a noise floor, 1 px as information. |
| 22 | Estimates and gate numbers were judgements shown as facts | medium | **Adopted.** Marked as judgement; sizes revised upward. |
| 23 | Too long and technical for the approver | medium-low | **Partly adopted.** Page one carries the decision; the reference stays long because "everything in one file" was asked for. |
| 24 | Marigold with fewer steps might win back upload time | low | **Left open.** Not measured; noted in section 3.1. |
| 25 | Paper verdicts ("dormant", "doubtful") cannot be checked from the links by a reader | low | **Adopted in wording.** Marked as readings of summarised pages. |

What the reviewers tried to break and could not: the scan is seeded and repeatable to 0.0006
IoU; the installed SAM 2 has the mask prompt and the logits; a 256 px crop gives about one
answer per pixel; a crop's encode has the same shape as today's, so no higher GPU peak is
expected (an inference until measured); the fold mismatch in the fine-tune is real; the seam
is not a line today.

**Discuss** (2026-12-06): the questions only the owner can answer are D1 to D10 and the
three facts under them, each with my recommended answer, plus the challenge to the plan
itself. Answered since: D2, D3, D8 and the first half of D1 (below). Still open: D4, D5, D6,
D7, D9, D10 and the second half of D1. The round could not be written into a LifeOS record
because this session may not write outside the project folder; this section is its record.

**The owner's skirting rule** (2026-12-06, version 3). D3 was answered in the owner's words:
the skirting is there by default on the walls, it can be removed, and where it is removed
the wall's marble is there, not the floor's. Two questions were put back and answered: the
skirting that is on is cut from the **floor's** tile and stands upright, about 100 mm; the
switch is in the **room view**, not in the seller's account. Stage 5.3a, D7, and the changed
lines of sections 0, 5.3, 5.5, 6, 7, 8, 9, 11, 12 and 13 follow from that. Stage 5.3a went
through the second red team below.

**The owner's straight-edge rule** (2026-12-06, version 4). The owner's words: the laid
area "should be a rectangle or square or some fixed straight geometrical shape", and the
model "gives any shape which is neither straight nor geometrical". Two pictures came with
it: the app's result with the floor's far edge wavy under a window, and the owner's own
edit with that edge as one straight line between the side walls.

| Asked | Answered by the owner |
|---|---|
| Only the floor's edge made straight, or the low wall under the window found and tiled too? | "Both." |
| What to draw where the photo shows no clear line? | "Still straight, draw the best straight line, we want to achieve the best results as possible." (D8) |
| When are straight edges, the low wall and the skirting built? | Right after Part A, ahead of the rest of Part B. (D1) |
| May agents open room photos on this machine to find and check that room? | Yes, this machine only. (D2) |

Then a research round on the best way (section 3.3), which ended where my own reading of
the code had: geometry first, no new model. One thing I told the owner in that talk was
wrong and is corrected here: the straightener's limits are not "4 px over 40 px". Those are
its floors; on a 1200 px photo it accepts a stretch within about 14 px of a line and at
least 96 px long. [read: `pipeline/straighten.py` 35-36]

**Second red team** (2026-12-06, on versions 3 and 4): three reviewers that had not written
the plan. Two read stages 5.3b, 5.3a and A2 against the code (Opus, audit mode); one read
the whole plan as the owner (Sonnet). All read-only; none opened a photo or ran a test. No
model from another vendor was used, so the cross-vendor signal is absent again. The owner
reviewer's verdict on the draft was "I would not approve it as written".

| # | Finding | Severity | Disposition |
|---|---|---|---|
| 1 | 5.3b's test "is the point nearer the camera than the plane" calls every wall, seen from the floor, a thing in front. The stage's core was wrong | critical | **Adopted.** Stage redesigned around the room's known planes and the edge on the planes' line. That redesign was broken in turn (third pass, below). |
| 2 | `foot` (5.3a) could tile things the labels never called objects: the stored labels do not record what the depth gate cut from a wall | critical | **Adopted.** `foot` adds only pixels whose depth lies on the wall's plane, column by column; three new tests. |
| 3 | The owner's own window photo might not show the fix, and page one did not say so | critical | **Adopted.** The first hour of work measures that room; page one has the box with the three outcomes; no promise before it. |
| 4 | Lines snapped to the photo are not guarded today; a wider reach would take a floor joint, a skirting's top or a shadow for the edge | high | **Adopted.** The guard covers every redrawn stretch; the wide reach exists only around a planes' line; test 10. |
| 5 | Floor and wall straightened separately leave a strip of photo between two lines | high | **Adopted.** One line per pair of planes, used by both; test 5 and a gate row. |
| 6 | A floor's axes do not follow the walls in a room that is not square; a fit in the flattened view is unstable near the horizon | high | **Adopted.** Direction from the planes' line; at openings a one-number fit in the photo's pixels, taken only where the outline already agrees; test 11. |
| 7 | Leaving out every hand-fixed surface leaves out most floors that matter, the owner's too | high | **Adopted.** Only what a person drew is left alone; the save records it; older fixes stay as today. |
| 8 | The two tests A2's fix must hold are one geometry; "references identical" gates nothing for it | high | **Adopted.** The fix must name what separates them, sits behind `MARBLE_LOW_WALLS`, and is gated on the benchmark with every gained wall listed. |
| 9 | "Both" (find the low wall) was a maybe with no fallback | high | **Adopted.** Three outcomes of the trace, the second with a proposal and D10. |
| 10 | A floor-only room would get a band on every wall the customer does not want | high | **Adopted.** On an unlaid wall the band is drawn only where the laid floor reaches it; test 13a. |
| 11 | The band's corners: unlaid walls are not straightened or seamed today, and `foot`'s place in the order was unsaid | high | **Adopted.** Every framed wall takes the full path under the switch; test 10 widened. |
| 12 | A real skirting labelled object: the owner's rule and the safety rule collide, undecided | high | **Adopted as a decision.** Known limit, counted by the census, D10. |
| 13 | "Decided by you" covered calls that were mine; several calls were listed nowhere | high | **Adopted.** D1 and D8 split into the owner's words and mine; D7 and D9 list every call. |
| 14 | Approving changed nothing a demo shows, and nothing said who turns a switch on or off | high | **Adopted.** Page one; section 7 (a default in the code on the owner's yes); section 10 item 10. |
| 15 | Countertops were promised on page one with no test | high | **Adopted.** Page one narrowed to what is built; test 19. |
| 16 | The arc test and corner reach would triple with a wide tolerance and flatten curves | medium-high | **Adopted.** Both stay at today's tolerance; test 12. |
| 17 | Missing depth read as "room"; plane sources and units unsaid; no test at a scale other than 1 | medium | **Adopted.** Missing or unclear depth counts as a thing; planes in the model's mm; tests 2, 15 and 16. |
| 18 | Straightness judged itself and the benchmark did not see the drawn result | medium | **Adopted.** Edges from the truth masks, a position measure, one shared outline function made in A1. |
| 19 | B1's confident outlines against this stage's refit | medium | **Adopted.** One line in both stages. |
| 20 | The band's light, its ragged bottom from the floor's labels, its place in `tiled`, tiles under 100 mm, the gates writing into customers' storage | medium | **Adopted.** `light_ref`; the floor left out of `blocked`; counted as tiled; a known limit; gates on a copy. |
| 21 | Contradictions left by three rounds of edits; estimates that did not add up; marks claiming more than was checked | medium | **Adopted.** Sections 0, 5.3, 6, 7, 8, 12, 15 edited; five to eight days; section 3.3 reworded. |
| 22 | Sentences a non-engineer cannot act on | low | **Partly adopted.** Page one and section 13 reworded; the stage texts stay technical for the builder. |
| 23 | Front-end state: the answer's guard, the optional argument | low | **Adopted.** In 5.3a's done-means and test 18. |

**Third pass** (2026-12-06): one more reviewer (Opus, audit mode, read-only) read the
redesigned stage 5.3b, which until then only its author had read. Its verdict: approve the
read-only first hour; no build before these are in the plan.

| # | Finding | Severity | Disposition |
|---|---|---|---|
| 1 | The redesign's one new permission (claim a pixel the scan holds to be an object where the label model's class says wall or floor) tiles thin things: the class map is enlarged in blocks of about 7 px, so that condition is true beside every object | critical | **Adopted.** The permission is deleted. Tile is never added inside today's guard. The owner's window is A2's to fix, at scan time. |
| 2 | "Walls the scan dropped" finds again every cabinet `drop_furniture_walls` removes | critical | **Adopted.** Dropped walls are out of this stage. A2's fix counts a piece only on a kept wall's plane; a twin of the pinned test runs through the compose. |
| 3 | The room / thing / unknown test left cases out (a rug, a mirror, a radiator near a wall) and named no tolerance | high | **Adopted.** A tolerance in mm; own-plane points and anything unclear are a thing; thing beats room; test 2. |
| 4 | The wobble the stage aims at is probably answered "thing" on real rooms, because depth rounds a corner, and the ray-cast tests cannot show it | high | **Adopted.** A probe on real rooms before any design is fixed, a kill rule, and a test room with rounded depth. |
| 5 | The stage would move seams the scan already drew straight, onto another fit's line | medium | **Adopted.** Measured by the probe; a straight seam is not moved; test 17. |
| 6 | The record of what a person drew would be deleted by `save_scan`, lost at a second fix, and empty for surfaces made by clicks | medium | **Adopted.** `<id>.drawn.png`, kept and merged; surfaces without it treated as today; test 18. |
| 7 | The class map does not say which model made it | medium | **Moot.** The stage no longer reads classes. A2's fix runs at scan time, where the model's own class names are at hand. |
| 8 | Gaps with 5.3a: `on_wall` had no source; two steps wrote the floor's top edge | low | **Adopted.** `room_edges.on_plane`; with the skirting on, `under` owns that edge. |

What they tried to break and could not: with its switch off every stage is today's result,
because every caller of the straightener passes only today's arguments; a wall's frame
origin is the floor line in real mm, so the band's top is a joint; frames exist for walls
that are not in the request; the "not offered for wall" refusal is a check on the request
only; the link's new part parses and old links open; hand-made surfaces and clad faces are
identifiable when a room is drawn; a low wall, once found, can get a frame; the
straightener's limits at 1200 px are 14 px and 96 px, as corrected above.

## 15. How this document was checked

| Check | Result |
|---|---|
| Every existing test, script, argument and constant named here exists | Checked with `grep` on 2026-12-06: the five pinned tests, the `test_gate_*` tests, `edge_acceptance.py`'s three arguments, `export_training.py`'s four, the fine-tune's split and fold, `straighten.photo_lines`, the unused `SEAM_*` constants, the `SWITCHES` tuples in all three harnesses, `SCAN_VERSION = 3`, the README's licence lines |
| Every file marked new does not exist yet | `footline.py`, `surface_edges.py`, `room_edges.py`, `skirting.py`, `find_counters_trial.py`, `benchmark_holdout.json`, `--split`, `--exclude-rooms`, the seven new switches (checked again for version 4, below) |
| Numbers quoted from the benchmark | Read from `docs/benchmark-2026-12-01.md` and the result file `20261201-014848.json` (36 rooms, 78 s, 29 of 34 floors at 0.90 or better) |
| Reviewers' citations | The ones the findings rest on were re-read in the code (`selections.py` 159-164, `app/benchmark.py` 51-58, `edge_acceptance.py` 56-68, `test_objects.py` 101-110 and 170-176, `render_cases.py` 105, `api/compose.py` 94 and 156, `scan.py` 376-394, `api/rooms.py` 178-187, `geometry_cache.py` 49-54, `geometry.py` 170-184, `docs/flaws.md` 347-348). Their counts from the training logs were not re-counted and carry the [review] mark. |
| A fresh reader, after the rewrite | One more reviewer (Sonnet, read-only) checked version 2 for contradictions, for dispositions without a change, and for names that do not exist. It found eight contradictions or gaps (page one omitted A5; two scripts and two switches had no file list or command; four "done" lines had no test; B3B's dependence on A1; a noise figure without a source), all fixed, and none of the other two kinds. |
| The repository's own documentation tests | `tests/test_project_doc.py` and `tests/test_readme.py`: 16 passed, run again after the last edit of version 4 |
| Nothing was built | `git status` after version 4 shows this file as the only new one beside the four that were already untracked; no file under `backend/` or `frontend/` changed; no commit was made |
| Version 3: what stage 5.3a names | Read in the code on 2026-12-06: `schemas.ComposeIn` and `ComposeLayer`, `api/compose.py` (the frames, the order of drawing, the answer), `pipeline/level.py` 88-151 (the frame's origin is on the floor line), `config.band_enabled`, `frontend/src/api/rooms.ts` (`compose`), `lib/restore.ts` (`roomLink`, `parseRoomLink`), `hooks/useLinks.ts`, `hooks/useRoomView.ts`, `components/AdjustPanel.tsx`. Not yet there, as they must not be: `pipeline/skirting.py`, `tests/test_skirting.py`, `skirtingSwitch.test.tsx`, `MARBLE_SKIRTING`, `Scene(skirting_mm=...)`. |
| Version 4: what the second red team's findings rest on | Re-read in the code by the main session on 2026-12-06: `straighten.py` 35-40 (the tolerance, the minimum run, the snap distance); all eighteen calls of `straighten_alpha` (none passes a fifth argument); `scan.py` 320-330 (the labels are final before `surface_alphas` gates the walls); `layout.py` 40-42 and 395-426 (`MAX_WALLS` 4, 200 points, 5 %); `labels.py` 31-40 (the names that fold to a surface); `scan.py` 81-83 (`RoomScan.classes`); `selections.py` 107 (`Edits`); the three `SWITCHES` tuples (`freeze_reference.py` 53, `test_reference.py` 29, `test_compose_reference.py` 32); the three tests named as pinned exist (`test_layout.py` 318 and 356, `test_objects.py` 203). Not yet there, as they must not be: `room_edges.py`, `skirting.py`, `MARBLE_STRAIGHT_EDGES`, `MARBLE_LOW_WALLS`, `MARBLE_SKIRTING`. The reviewers' other line numbers were not re-read and carry the [review] mark. |

Not checked: any claim about speed, memory or how SAM behaves on a zoomed crop (nothing was
run); the licence readings against the original texts; what the 36 rooms' fixes did with
skirtings (no photo was opened); for version 3, whether `lib/shell.ts`, `pages/RoomView.tsx`
and `styles.css` are all needed by 5.3a (they are in its fence so the build does not stop on
them), and how a drawn band looks on a real room. For version 4: **the owner's window room
itself** (not found, not opened, nothing about it measured), so every statement about it is
a hypothesis; whether the room's planes are good enough on real rooms for their meeting
line to beat the outline; and the redesigned stage 5.3b, which was written after the second
red team and read once more by a reviewer that had not written it, which broke it again
(section 14, third pass). The version in this file is the answer to that: fixed safety
rules, a probe, and an outline of a design that the probe fixes. That outline has again
been read by nobody but its author, which is why the probe and a design review come before
any code (section 11).

## 16. Sources

Read on 2026-12-05/06 through a fetch tool that summarises.

**Edge and mask models**

- BiRefNet: https://arxiv.org/abs/2401.03407 · https://github.com/ZhengPeng7/BiRefNet · no mask input: https://github.com/ZhengPeng7/BiRefNet/issues/228 · training-data licence: https://github.com/ZhengPeng7/BiRefNet/issues/306 and https://github.com/ZhengPeng7/BiRefNet/issues/331 · sizes: https://huggingface.co/ZhengPeng7/BiRefNet and https://huggingface.co/ZhengPeng7/BiRefNet_lite
- BiRefNet-V2: https://arxiv.org/abs/2611.11272 · https://github.com/ZhengPeng7/BiRefNet-V2
- HQ-SAM: https://arxiv.org/abs/2306.01567 · https://arxiv.org/html/2306.01567 · https://github.com/SysCV/sam-hq/blob/main/sam-hq2/README.md · https://huggingface.co/lkeab/hq-sam
- Matting Anything: https://arxiv.org/abs/2306.05399 · https://github.com/SHI-Labs/Matting-Anything
- SAMRefiner: https://arxiv.org/abs/2502.06756 · https://arxiv.org/html/2502.06756 · https://github.com/linyq2117/SAMRefiner
- SAM2Refiner: https://arxiv.org/abs/2502.09660
- SegRefiner: https://arxiv.org/abs/2312.12425 · https://github.com/MengyuWang826/SegRefiner
- DeepLSD: https://arxiv.org/abs/2212.07766 · https://github.com/cvg/DeepLSD
- CascadePSP: https://github.com/hkchengrex/CascadePSP
- ViTMatte: https://github.com/hustvl/ViTMatte · https://huggingface.co/docs/transformers/model_doc/vitmatte
- pymatting: https://github.com/pymatting/pymatting
- SAM 2 (mask input, logits, licence): https://github.com/facebookresearch/sam2/blob/main/sam2/sam2_image_predictor.py · https://raw.githubusercontent.com/facebookresearch/sam2/main/README.md

**Geometry, labels, light**

- Depth Pro: https://arxiv.org/abs/2410.02073 · code licence https://raw.githubusercontent.com/apple/ml-depth-pro/main/LICENSE · weights licence https://huggingface.co/apple/DepthPro/blob/main/LICENSE
- Depth Anything 3: https://arxiv.org/abs/2511.10647 · https://github.com/ByteDance-Seed/Depth-Anything-3 · https://huggingface.co/depth-anything/DA3METRIC-LARGE
- MoGe-2: https://arxiv.org/abs/2507.02546 · https://github.com/microsoft/MoGe · https://huggingface.co/Ruicheng/moge-2-vitl-normal
- SAM 3: https://arxiv.org/abs/2511.16719 · https://github.com/facebookresearch/sam3 · https://raw.githubusercontent.com/facebookresearch/sam3/main/LICENSE · https://huggingface.co/facebook/sam3
- PlaneRecTR: https://arxiv.org/abs/2307.13756 · https://github.com/SJingjia/PlaneRecTR · ScanNet terms: https://github.com/ScanNet/ScanNet
- Layout Anything: https://arxiv.org/abs/2512.02952 · https://arxiv.org/html/2512.02952v1
- RGB-X: https://arxiv.org/abs/2405.00666 · https://raw.githubusercontent.com/zheng95z/rgbx/main/LICENSE
- Marigold: https://arxiv.org/abs/2505.09358 · https://huggingface.co/prs-eth/marigold-iid-lighting-v1-1 · https://huggingface.co/docs/diffusers/main/en/using-diffusers/marigold_usage
- OneFormer: https://github.com/SHI-Labs/OneFormer · https://huggingface.co/shi-labs/oneformer_ade20k_swin_large · ADE20K terms: https://ade20k.csail.mit.edu/terms/ · https://huggingface.co/datasets/zhoubolei/scene_parse_150
- Mask2Former weights: https://github.com/facebookresearch/Mask2Former/blob/main/MODEL_ZOO.md
- ADE20K class lists: 150 classes https://raw.githubusercontent.com/CSAILVision/sceneparsing/master/objectInfo150.csv · 847 classes https://raw.githubusercontent.com/facebookresearch/ov-seg/main/open_vocab_seg/data/datasets/register_ade20k_full.py
- Grounding DINO: https://github.com/IDEA-Research/GroundingDINO · https://huggingface.co/IDEA-Research/grounding-dino-tiny · Grounded-SAM-2: https://github.com/IDEA-Research/Grounded-SAM-2

**Straight edges (section 3.3; each link fetched on 2026-12-06 and checked for the phrase it is cited for)**

- ZeroPlane: https://arxiv.org/abs/2506.02493 · https://github.com/jcliu0428/ZeroPlane · its DUSt3R configuration: https://github.com/jcliu0428/ZeroPlane/blob/main/README.md
- PlaneRecTR++: https://github.com/SJingjia/PlaneRecTR-pp · PlaneSAM: https://arxiv.org/abs/2410.16545 · https://github.com/DCSI2022/PlaneSAM · AirPlanes (non-commercial): https://github.com/nianticlabs/airplanes
- Room layout: LayoutNet https://arxiv.org/abs/1803.08999 · https://github.com/zouchuhang/LayoutNet · the LSUN room code https://github.com/leVirve/lsun-room
- Lines: HAWP https://github.com/cherubicxn/hawp · its legal note https://github.com/cherubicXN/hawp/blob/main/LEGAL.md · DeepLSD's training data https://github.com/cvg/DeepLSD/blob/main/README.md · ScaleLSD https://arxiv.org/abs/2506.09369 · https://github.com/ant-research/scalelsd · its checkpoints https://huggingface.co/cherubicxn/scalelsd
- Outline regularisation in map-making: https://arxiv.org/abs/2007.12587 · a Manhattan room from one view: https://arxiv.org/abs/1905.07482
- Code licences as GitHub records them (read through its public API): ZeroPlane MIT, HAWP MIT, DeepLSD MIT, ScaleLSD MIT, PlaneRecTR++ Apache-2.0, the LSUN room code MIT; AirPlanes and MoGe carry licence files GitHub does not classify.

**This repository**

`researchh/tile-fit-research-papers-links.md`, `researchh/Top 10 Research Papers for tile_fit.html`,
`docs/flaws.md`, `docs/benchmark-2026-12-01.md`, `docs/acceptance-edges.md`, `docs/PROJECT.md`,
`CLAUDE.md`, `README.md`, `plans.md`, `docs/superpowers/2026-11-30-halo-decisions.md`, and the
code under `backend/app/` and `backend/scripts/`.
