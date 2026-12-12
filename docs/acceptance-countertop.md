# The countertop's acceptance: what the numbers say

Date: 2026-11-16 · the acceptance of the slab-edge plan (T17–T24), measured on the
two real kitchens and the ray-cast scenes. Updated when the product-level square
/eased profile and the anti-aliased slab face were added.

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
15–30 %. The 35.2 mm and 11.9 mm arms are where that error bites hardest. The
square profile measured 15.4–21.4 % top/band contrast on the same arms, within
the same target, and left the seam geometry unchanged. The reproduction command
above uses the stored eased product; set that product's profile to `square` to
repeat the square column.)

The sharpness numbers are the picture's high-frequency content against the same
texture resampled to the density the surface is rendered at (so a soft marble is
not blamed for being soft). Before the anisotropic sampler they were 0.47–0.73
on the brick kitchen and 0.51–0.91 on the marble kitchen — the far end of a
worktop missed the target.

## What the numbers do not say

- **T22 (the side by side with the reference island) is a visual check.** The
  renders are in `backend/storage/diag/acc<room>/` (`slab_edge.jpg`). The five
  things to look at: the edge's straightness, the band's tone, the corner, the
  shadow under the slab, and the grain. The stored acceptance rooms were reviewed
  again for the square/eased profiles on 2026-11-16; a physical designer check is
  still recommended before using the result in marketing material.
- **The end caps are not drawn.** They need the worktop's depth at the end,
  which nothing measures, and a face drawn where there is none is worse than a
  missing one. Neither kitchen shows an open end in frame.
- **The size of the countertop is still an estimate** (the depth's 15–30 % error);
  the measure tool in the editor is what makes it exact.

## What changed in the renderer

| Change | Why | Switch |
|---|---|---|
| the band is measured from the seam **line**, per pixel | the fitted face is tilted, so the seam slopes in 3D; one height for the whole arm left the band's top edge up to 17 px below the seam | always |
| the product's square/eased profile reaches the renderer | the product field used to be stored but ignored; the render always used the global eased profile | always |
| the slab face has fractional edge coverage | a straight geometric seam still looked stepped when rasterised from pixel centres; the local scale is analytic so an arm's end cannot widen the transition | always |
| a face is lit a shade darker than the top it belongs to | every surface is lit to its own median, so a face and its top came out the same tone and the edge did not read | `MARBLE_SLAB_EDGE` |
| the corner's crease (inside) and lit corner (outside) | the L's corner had nothing to show it was a corner | `MARBLE_SLAB_EDGE` |
| the contact shadow under the slab, deeper with the overhang | the slab must look like it sits on something | `MARBLE_SLAB_EDGE` |
| the **anisotropic** sampler | the isotropic one kept only 47–54 % of the detail a grazing surface could show | on by default |

The anisotropic sampler is on by default: it is a pure quality change (the same
picture, sharper), it is measured, and it costs 0.3–0.6 s per compose. It is
only used where the surface is actually seen at an angle (the axis ratio > 1.5);
a surface square to the camera is sampled the cheap way.

`MARBLE_SLAB_EDGE` is **on by default** after the 2026-11-16 review of the two
stored acceptance kitchens. It remains an environment-variable rollback:
`MARBLE_SLAB_EDGE=off` restores the previous lighting exactly. The pixel
references under `backend/tests/reference/`, `backend/tests/reference/edge-eased/`
and `backend/tests/reference/edge-off/` protect the ordinary square render, the
eased product profile and the rollback separately.

## 2026-11-27: thickness, overhang, profiles, L-shapes, basins

Five failures customers reported, each traced to its cause on the stored scans,
reproduced in `backend/tests/test_countertop_bugs.py`, and fixed:

| Failure | Cause | Fix |
|---|---|---|
| a thicker slab looked the same | the band was cut by the blanket object cut (the cabinet below is "object"), capping it at the scan's 40 mm strip; the straightening snapped a taller band back onto the photo's edge | the slab model (`countertop.build_slab`): only what stands **in front** of the face, by its depth, cuts it; the face is not straightened |
| the overhang changed nothing | it only lengthened a shadow already at its cap for the default 20 mm | 20 mm is the photo's edge; more moves the front out (the top fills the strip); the shadow grows with it |
| the profile never showed | one row × 1.25 on a face drawn at × 0.8 = 1.0 | profiles are cross-sections: every ray meets the profile, the light follows the turning surface; bevel, half and full bullnose added |
| an L's second arm stayed bare | `counter-1-edge2` was outside its top's group, and face 1's infinite plane won the other arm's top | every face groups with its top and competes only along its own arm; arms are cleaned, grown along their seam and clipped at their corner |
| a basin / toilet became a countertop | the worktop finder took any level object at 600–1200 mm, and the scan relabelled it | the label model's classes: only worktop-like objects (shelf, cabinet) may be promoted, a fixture never is; a size test on the plane; merges must be joined |

Measured on real rooms (`scripts/countertop_acceptance.py`, images and numbers in
`fall_image/countertop/`; the rooms scanned again in memory):

| Room | Before | After |
|---|---|---|
| 2338 (brick L-kitchen) | the right arm's top: 0 px tiled (columns 800–1080) | 92–96 % of its labelled top; faces meet at one column |
| 3db6ad3c (concrete L, an arm towards the camera) | the top only, no face | the whole L and three faces |
| 080dd, e634, 0aec (bathrooms) | marble on the toilet lid, the cistern and the basin | no countertop |
| face height, 2338 arm 1, for 20 / 40 / 60 / 100 mm | 10 / 18 / 18 / 18 px (capped) | 10.0 / 20.0 / 30.0 / 50.0 px |
| overhang 20 → 40 mm | 0 px changed | the front moves out; a 1 900 px strip of top in front of the old edge |

Eased stays about a pixel at these scales (an honest 3 mm round): bevel and the two
bullnoses are the visible choices. Two judgement calls remain for a person: the
side-by-side images in `fall_image/countertop/`, and running
`scripts/rescan_rooms.py --run` on the stored rooms (a dry run lists them).
