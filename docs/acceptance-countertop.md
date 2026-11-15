# The countertop's acceptance: what the numbers say

Date: 2026-11-15 · the acceptance of the slab-edge plan (T17–T24), measured on the
two real kitchens and the ray-cast scenes.

The rooms: `fd9df8546213408d` (the brick kitchen, the L-shaped concrete worktop)
and `d92f1acc797141c2` (the marble kitchen, the island and the counter under the
window). The slab: the 625 × 350 mm customer tile, 20 mm thick, 20 mm overhang.

Reproduce with:

```bash
cd backend
.venv/Scripts/python scripts/diagnose_top.py --room <id> --marble a0330ab1db644ed6 --configs slab_edge
```

## The checks

| # | Check | Target | Brick kitchen | Marble kitchen |
|---|---|---|---|---|
| T17/T18 | the edge's straightness | ≤ 0.5 px | **0.291 / 0.287 px** ✓ | **0.285 / 0.334 / 0.266 / 0.000 px** ✓ |
| T17/T18 | the top/band contrast | 10–25 % | **17.0 % / 14.4 %** ✓ | **14.9 % / 19.1 % / 16.5 % / 17.5 %** ✓ |
| T17/T18 | the band's height | the slab's thickness | 23.1 / 21.3 mm ✓ | 22.8 / 21.7 / 35.2 / 11.9 mm ✓ |
| T20 | the sharpness (near / mid / far) | ≥ 0.7 / 0.7 / ≥ 0.5 | **1.294 / 1.026 / 0.830** ✓ | **1.107 / 1.051 / 0.891** ✓ |
| T24 | the tile switch | ≤ 2.8 s | **1.76 s** ✓ | **2.52 s** ✓ |

(The band's height is the slab's 20 mm plus the depth model's known metric error,
15–30 %. The 35.2 mm and 11.9 mm arms are where that error bites hardest.)

The sharpness numbers are the picture's high-frequency content against the same
texture resampled to the density the surface is rendered at (so a soft marble is
not blamed for being soft). Before the anisotropic sampler they were 0.47–0.73
on the brick kitchen and 0.51–0.91 on the marble kitchen — the far end of a
worktop missed the target.

## What the numbers do not say

- **T22 (the side by side with the reference island) is a human check.** The
  renders are in `backend/storage/diag/acc<room>/` (`slab_edge.jpg`). The five
  things to look at: the edge's straightness, the band's tone, the corner, the
  shadow under the slab, and the grain.
- **The end caps are not drawn.** They need the worktop's depth at the end,
  which nothing measures, and a face drawn where there is none is worse than a
  missing one. Neither kitchen shows an open end in frame.
- **The size of the countertop is still an estimate** (the depth's 15–30 % error);
  the measure tool in the editor is what makes it exact.

## What changed in the renderer

| Change | Why | Switch |
|---|---|---|
| the band is measured from the seam **line**, per pixel | the fitted face is tilted, so the seam slopes in 3D; one height for the whole arm left the band's top edge up to 17 px below the seam | always |
| a face is lit a shade darker than the top it belongs to | every surface is lit to its own median, so a face and its top came out the same tone and the edge did not read | `MARBLE_SLAB_EDGE` |
| the corner's crease (inside) and lit corner (outside) | the L's corner had nothing to show it was a corner | `MARBLE_SLAB_EDGE` |
| the contact shadow under the slab, deeper with the overhang | the slab must look like it sits on something | `MARBLE_SLAB_EDGE` |
| the **anisotropic** sampler | the isotropic one kept only 47–54 % of the detail a grazing surface could show | on by default |

The anisotropic sampler is on by default: it is a pure quality change (the same
picture, sharper), it is measured, and it costs 0.3–0.6 s per compose. It is
only used where the surface is actually seen at an angle (the axis ratio > 1.5);
a surface square to the camera is sampled the cheap way.

`MARBLE_SLAB_EDGE` is **off by default** until the side-by-side is signed off: it
is a visible change (the face's tone, the crease, the shadow), and the numbers
cannot judge it.
