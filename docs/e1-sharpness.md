# E1: what makes the countertop soft, and what makes the slab not read

Date: 2026-11-15 · the experiment of the slab-edge plan, run before any algorithm change.

## The question

A countertop's tile looked softer than the wall and floor tiles in the same
picture, with a milky haze on the far arm. Four possible causes:

1. the gloss (the soft reflection) and the shading,
2. the slab's own veining (it is soft),
3. the texture's density (the slab photo is 625 × 350 px for a 625 × 350 mm slab),
4. the mip choice (the isotropic sampler takes the blur level from the longer
   axis of a pixel's footprint, so a surface seen at a grazing angle is blurred
   as much across it as along it).

One experiment tells them apart: render the same room with each of them changed
and measure. The measurement is against **the slab's own texture, resampled to
the density the surface is rendered at** (`app/pipeline/sharpness.py`), so a
soft marble is not blamed for being soft.

## What was measured

- `ratio` = the picture's high-frequency content ÷ the same texture sampled as
  sharply as the surface allows. Above 1 means the *lighting* carries more
  structure than the tile (the old pattern bleeding through).
- `sampling_keep` = the texture sampled the isotropic way ÷ the same sampled
  sharply. **What the mip choice costs**, with no lighting in the way.
- `density` = the texture's pixels per image pixel: above 1 the slab is
  magnified (its detail spread over more pixels than it has).
- `aniso` = how grazing the surface is (the footprint's long axis ÷ its short one).
- `residue` = the share of the picture's high frequencies that come from the
  lighting rather than the tile.

The rooms are the two real kitchens in the storage (`d92f1acc797141c2` = the
marble kitchen, `fd9df8546213408d` = the brick kitchen with the L-shaped concrete
worktop); the slab is the 625 × 350 mm customer tile (`a0330ab1db644ed6`).

## The result

**Marble kitchen** (the island and the counter under the window)

| configuration | near | mid | far | sampling_keep | density | aniso | residue |
|---|---|---|---|---|---|---|---|
| today | 0.672 | 0.720 | 0.533 | 0.475 | 3.0 | 5.4 | 0.04 |
| gloss off | 0.688 | 0.720 | 0.533 | 0.475 | | | |
| shading flat | 0.659 | 0.740 | 0.912 | 0.475 | | | |
| shading lowfreq | 0.679 | 0.757 | 0.588 | 0.475 | | | |
| **aniso** | **1.071** | **1.185** | **0.910** | 0.475 | | | |
| aniso + shading flat | 1.045 | 1.163 | 1.294 | | | | |

**Brick kitchen** (the L-shaped concrete worktop)

| configuration | near | mid | far | sampling_keep | density | aniso | residue |
|---|---|---|---|---|---|---|---|
| today | 0.826 | 0.635 | 0.468 | 0.544 | 1.8 | 4.5 | 0.42 |
| gloss off | 0.834 | 0.636 | 0.470 | 0.544 | | | |
| shading flat | 0.718 | 0.621 | 0.671 | 0.544 | | | |
| shading lowfreq | 0.829 | 0.656 | 0.458 | 0.544 | | | |
| **aniso** | **1.332** | **1.028** | **0.797** | 0.544 | | | |
| aniso + shading flat | 1.165 | 0.992 | 1.052 | | | | |

(The numbers above 1 mean the lighting carries more high-frequency content than
the tile: the old pattern showing through. That is the `residue` column.)

## What it says

1. **The mip choice is the cause of the softness.** The isotropic sampler keeps
   only **47 % (marble) / 54 % (brick)** of the detail the surface could show.
   With the anisotropic sampler the far end of the worktop goes from 0.53 to
   0.91 (marble) and from 0.47 to 0.80 (brick) — **above the plan's targets**
   (0.7 near and mid, 0.5 far) at every depth.
2. **The gloss is not the cause.** It costs 1–2 % (0.672 → 0.688). The "milky
   haze on the far arm" is not the reflection; it is the mip. *Phase 7.1 (the
   gloss split) is not worth doing on its own* — the switch stays, but the
   strength is not the problem.
3. **The shading costs 30–45 % at the far end** (0.91 → 0.53 with it on), and a
   hard low-pass does **not** recover it (0.588). So it is not the shading's
   high frequencies: it is the shading's *amplitude* — the far end is dimmer, so
   the tile's contrast is lower there. That is physically right, and the plan's
   "low-frequency shading" (Phase 7.2) would not have helped.
4. **The old pattern bleeds through the lighting in the brick kitchen**: 42 % of
   its near end's high frequencies come from the lighting, not from the tile.
   In the marble kitchen only 4 %. So the residue is a property of the room's
   old surface (a rough concrete worktop with old tiling), not of the renderer.
5. **The slab is the floor of what is possible.** It is magnified 3× (marble) or
   1.8× (brick) across the surface, and far more at the far end: the texture has
   no more detail to show. No renderer can beat that — but the *shop* can: a
   bigger slab photo. The publish-time check (source px/mm) is worth doing.

## What it changes in the plan

- **Phase 7 (the sharpness fixes) shrinks to the anisotropic sampler** — already
  written and switched (`MARBLE_MIP=aniso`). The low-frequency shading and the
  unsharp mask are not justified by the measurements; the gloss split is kept
  only as a switch.
- **Phase 2 (the band must read) is confirmed as the main visual work**: the
  measured top/band contrast is 0.5 % on one arm of the brick kitchen and
  8.8–9.3 % on the marble kitchen's, against the plan's target of 10–25 %. The
  band is there (11–21 px tall, 30–66 mm), it just does not read.
- **The wobble is in the seam, not in the top's outline.** The top's own alpha
  boundary is straight to 0.28–0.45 px, but the *seam* (the band's top edge)
  was off by 1.3–2.3 px. The gap between the two was a ragged strip of the old
  concrete along the front — that is the wobbly line.
- **The band's thickness is right** (40 mm as coded; the 30–66 mm spread across
  the arms is the depth model's metric error, 15–30 %, as known).

## What the edge work found (Phase 2 and 3, done)

**The wobbly line was a bug, not a wobble.** The fitted front face is tilted by
a few degrees (4.2° on the brick kitchen), so the seam — where the top's plane
and the face's meet — *slopes in 3D* and its height changes along the arm (49 mm
over one arm). The band was computed against **one height for the whole arm**,
so its top edge wandered up to 17 px below the seam. The band is now measured
from the seam line itself, per pixel:

| | before | after |
|---|---|---|
| the seam's residual (brick kitchen, two arms) | 2.23 / 1.17 px | **0.30 / 0.29 px** |
| the seam's residual (marble kitchen, four arms) | 1.3–2.3 px | **0.27–0.32 px** |
| the band's thickness | 17 / 16 px (short) | 19 / 16 px (the full 40 mm) |

**The band did not read because every surface is lit to its own median** — so a
face and its top ended up the same tone, whatever the photo said. A face is now
a shade darker than the top it belongs to (0.8), with the corner's highlight, the
hairline under the slab and the shadow the slab casts on the base below it:

| | before | after |
|---|---|---|
| the top/band contrast (brick kitchen) | 0.5 % / 5.3 % | **16.6 % / 13.9 %** |
| the top/band contrast (marble kitchen) | 8.8–9.3 % | **11.1–15.6 %** |

(the target is 10–25 %).

The shadow falls on what is below the slab — the cabinet — and never on a
surface that is tiled. All of it is behind `MARBLE_SLAB_EDGE` (off by default);
with it off the render is byte for byte what it was.

## Reproducing it

```bash
cd backend
.venv/Scripts/python scripts/diagnose_top.py --list-rooms
.venv/Scripts/python scripts/diagnose_top.py --room <id> --marble a0330ab1db644ed6 --matrix
```

The images and the numbers go to `storage/diag/<timestamp>/`.
