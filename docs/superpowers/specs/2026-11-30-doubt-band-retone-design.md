# Re-toning the band of doubt around objects: design

Date: 2026-11-30. Follows `2026-11-29-object-edge-halo-design.md` and `docs/acceptance-edges.md`.

## Why

Around every object the room view leaves a rim of the old surface, 2-4 px wide. Against a tile of
another colour it reads as a dirty halo (the customer's render of room `d26d3ac523a645e6`: a beige
rim round a shower arm on a wall retiled in dark granite).

The rim exists because nothing proves where the object's edge is at this photo size, and the scan
rightly refuses to guess. Every source of proof was measured on that shower:

| Evidence | Blocked rim, px | Why it fails |
|---|---|---|
| The photo's colour at the proposed outline | 613 -> 495 | Chrome reflects the wall; every variant broke a camouflage safety test |
| Depth at every pixel instead of every fourth | 540 -> 485 | The depth map is itself soft by 2-3 px near a thin object |
| Depth tolerance on the point's range | 544 -> 518 | The plain wall already passes the tolerance (97-100 %) |
| No safety ring where the photo shows a step | rim -21 % on 5 rooms | Tile lands on the outer pixel of a camouflaged object: all 8 safety tests fail |

The photo was 960 x 1280 at its source, under the 1600 cap, so a larger working copy would not have
changed it; and the label model (640 px), SAM (256 logits) and the stored depth (400 per side) all
work at fixed sizes.

## The idea

Stop deciding. In the band where a pixel may be surface or object, do not show the old photo; show
the photo **re-toned from the old surface to the new tile**:

    out = new + (photo - old) * gain,   gain = clamp((new + 4) / (old + 4), 0, 2)

`old` is the old surface's local colour and `new` the laid tile's, both averaged over pixels that are
surely tiled, a few pixels away. If the pixel is surface, `photo = old` and it becomes the tile,
exactly. If it is object, it keeps its own detail, scaled, and sits in the tile's tone instead of the
old wall's. For a dark tile on a light wall this is `photo x new / old`.

The band is:

- **the ring**: pixels that are not object, carry the label of a surface that was laid, are not yet
  surely tiled, lie within 6 px of an object, and can be reached from the tile without crossing the
  object (so the far side of a pipe between a laid wall and a bare one is left alone);
- **into the object**: fading to nothing over 3 px, measured from the ring, so only the side that
  faces the tile is touched.

It is a last pass over the composed image, in `main.compose`. The scan, its labels and every surface's
alpha are untouched, so the safety tests about alphas are not in play and the stored rooms get it
without being scanned again.

## What was checked before writing this

A prototype of the pass, on the customer's own render (`fabbbbdc2ec54707.jpg`), looked at on a 4x crop
of the shower and on the whole room: the beige rim round the arm, the wall plate and the head is gone.
It takes 0.25 s for the room and changes 22,926 of 1,228,800 pixels.

On synthetic worlds (a wall of 180 retiled in 30 around an object of 60): the ring becomes the tile
exactly (0 levels off); under a light gradient it stays within 1 level of `tile x light`; the object's
outer pixel goes 60 -> 17 and its core does not change; an untiled worktop beside the wall does not
change; a 5 px object between a laid wall and a bare one fades from the laid side only
(17, 34, 51, 60, 60) and the bare wall does not change; a light tile on a black wall does not
overflow.

## What it costs

- The outer 3 px of every object next to a laid surface take the tile's tone. Seen on the real room:
  the wall plate looks slightly thinner; a white cistern against the dark wall gets a thin dark,
  bluish edge.
- An object the colour of the old surface looks up to 3 px narrower: in the band its pixels become
  tile, as a surface pixel would. This is the trade the safety ring was there to avoid; here it is
  bounded to the band and to the render, and the scan's own alphas keep the old rule.
- The tile under the band is a smooth stand-in (a local mean), not the tile's own pattern: a grout
  joint that runs behind a thin object is interrupted for the band's width.
- A small piece of old surface deeper than 3 px inside an object's label (the concave corner at the
  shower's wall plate) stays.

## Switch and scope

`MARBLE_BAND=off` (`pipeline/config.py`, read per call) restores today's image, pixel for pixel.

In: `POST /api/rooms/{id}/compose`. Out: the editor's preview (`/api/render`), a countertop face's own
cut, the unused `pipeline/edges.py` and its reserved switch (a clean-up of its own).

## Acceptance

On the five rooms of `docs/acceptance-edges.md`, with a wall product whose tone differs clearly from
the room's own wall: the share of old surface left in the ring (0 = the tile, 1 = the old photo) falls
from near 1 to under 0.1 in every room; and a person looks at a 4x crop of each object: no rim of old
surface, and no edge that reads as a defect. The second part is a judgement, and it decides.
