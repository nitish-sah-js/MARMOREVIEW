# Census of skirtings in the 36 benchmark rooms (A4), 2026-12-06

- Skirting: **1 room sure (`804ae57c18234dda`), 1 probable (`4c366313fc844257`), 29 no, 5 cannot tell** (wall foot hidden or too dark). [looked]
- Floor's own material: **1 of the 2** (`804ae57c18234dda`, same cream as the floor); the other one: cannot tell. [looked] [judgement]
- Scan labels the skirting an object (the count D10 needs): **0 of 2**. Both are labelled wall by the scan and by the label model (100 % of the skirting's pixels). [measured]
- Bare strip or climb visible today: **9 rooms** have a bare strip or a floor/wall alpha overlap of 5 px or more [measured]; **none of the 9 has a skirting.** The one sure skirting has a 3 px climb (floor alpha 3 px above the skirting's lower edge) and no bare strip. [measured] One more room (`cc7e75a1dbb94a37`) shows the floor alpha running up the riser of a tile step under a counter; that is a plinth, not a wall skirting. [looked]

**What this says in one sentence:** skirtings are rare in this set. Almost all of the 36 rooms are unfinished (brick, plaster, screed, bare concrete; only a few have a finished floor). Only one room has a clear finished skirting.

## The table

Marks: [looked] my eyes on the picture; [measured] a number from the stored files; [judgement] my reading.
"Bare strip" = a stretch of at least 25 columns where neither the floor's nor a wall's alpha covers the wall foot for 6 px or more, object pixels left out. Widths are median (max) in px. "Overlap" = floor alpha and a wall alpha both above 0.5 on the same pixels; the code's own underlap is 2 px by design (`level.UNDERLAP_PX`).
All 36 scans are version 3, so every room has `classes.png`. "-" = nothing to report because there is no skirting.

| Room | Skirting | Material | Height | Scan label there | Label model's class | Bare strip / climb | Note |
|---|---|---|---|---|---|---|---|
| 0994311656544cae | no [looked] | - | - | - | - | none; overlap 2 px | Bare concrete room. In crop 3 a window reveal stays bare (an object, not a wall foot). |
| 0d8b39af90f8484e | no [looked] | - | - | - | - | none | Earth floor, kitchen shell with brick pillars. |
| 163caff2d2674585 | no [looked] | - | - | - | - | bare strip 10 px (x 42-77) and 35 (43) px (x 127-227) [measured] | Dark rough cement fillet at the wall foot stays uncovered at x 127-227 [looked]. Not a skirting. |
| 1f75b09fd06d417b | no [looked] | - | - | - | - | none; overlap 2 px | Plaster stops about 150 mm above the floor and a rough dark band runs along the foot [looked]. Where a skirting will go later. |
| 2a43d565eed24d4b | no [looked] | - | - | - | - | bare strip 16 (22), 18 (32) and 28 (138) px at x 633-689, 693-732, 787-828 [measured] | Narrow bathroom shell. A dark strip along the left wall foot is uncovered [looked]. Waterproofing fillet, not a skirting [judgement]. |
| 2c9ebe195b504b40 | no [looked] | - | - | - | - | none; overlap 4 px | Bathroom shell with a raised dark cement fillet at the foot [looked]. |
| 385d5ceff95e4dfa | no [looked] | - | - | - | - | overlap 5.6 px (ridge 305 px) [measured] | Bathroom shell. The overlap shows as a pink strip in crops 1 and 3. |
| 3bbb728c15404b01 | no [looked] | - | - | - | - | none | Unfinished hall. Rough unplastered band at the foot; the wall alpha covers it [looked]. |
| 4568ccfb02604095 | no [looked] | - | - | - | - | none | Bare brick. |
| 4c366313fc844257 | probable [looked, low confidence] | cannot tell (dark grey, like the floor) | 70 to 110 mm [measured, see note] | wall (100 %) [measured] | wall (100 %) [measured] | no bare strip; no climb: floor alpha starts at the band's lower edge [measured] | A dark band at the wall foot with a clear top edge and a step beside the counter [looked]. Its lower edge is not visible, so the height is 70 mm (rows 735-747) or up to 110 mm (the 19 px the wall alpha covers), from the depth model [measured]. Floor and walls are hand-made here. |
| 56111b68156741bd | cannot tell [looked] | - | - | - | - | none | Foot hidden by cabinets and in shadow. |
| 5b7e4710efc6424c | no [looked] | - | - | - | - | overlap 10 px (ridge 1374 px) [measured] | Squat-toilet bathroom shell. Floor and wall alphas overlap along the diagonal foot (pink in crops 2 and 3). |
| 663dc7be411d4a69 | no [looked] | - | - | - | - | none; overlap 2.8 px | Bare brick, screed floor. |
| 69952160793f44f5 | no [looked] | - | - | - | - | none | Rough dark cement band at the foot of unplastered walls [looked]. |
| 6d5a1b02722a48d3 | cannot tell [looked] | - | - | - | - | none (the scan has no floor surface) | Brick kitchen shell. The floor is hardly in the photo. |
| 6f51c4ccafe0482c | no [looked] | - | - | - | - | none at a wall foot; overlap 4 px | A measured run at x 333-368 (94 px) is a dark pipe and shadow, not a wall foot [looked]. |
| 804ae57c18234dda | **yes** [looked] | floor's material: same cream as the floor tile [looked] [judgement] | about 100 mm: 20 px (rows 738-758), 97 mm at 5.0 m from the depth model, +/- 10 mm [measured] | wall (100 % of 2380 px) [measured] | wall (100 %) [measured] | no bare strip; climb 3 px: floor alpha starts at row 755, the skirting's lower edge is row 758 [measured] | Wall alpha covers the skirting down to row 754, so the wall's tile would be laid over it. |
| 8797535e24054450 | no [looked] | - | - | - | - | none | Plastered shell, rough screed floor. |
| 8bbf519163ee4ac2 | no [looked] | - | - | - | - | none at a wall foot | Two measured runs (x 359-384, 25 px; x 690-718, 102 px) are a pipe and a leaning pole [looked]. |
| 8e02c7983aaf4e60 | no [looked] | - | - | - | - | none | Rubble along the foot. |
| 9565c07ed0344017 | no [looked] | - | - | - | - | none | Plastered kitchen shell. |
| 9b3457a8b17647c2 | no [looked] | - | - | - | - | overlap 10 px (ridge 414 px) [measured] | Small toilet room, wet and dark. Overlap shows as pink strips in crops 1 and 2. |
| a9cb3d49dae74ef5 | no [looked] | - | - | - | - | bare strip 11 (12) px at x 830-855 [measured] | Brick hall. A grey lip of mortar along a brick foot stays uncovered [looked]. |
| b733b664cac845ef | no [looked] | - | - | - | - | none at a wall foot; overlap 6 px over only 30 px of ridge [measured] | The measured run at x 555-592 is a drain pipe [looked]. |
| bd16aaee314e4bd7 | no [looked] (a black plinth under the counters, not a wall skirting) | - | - | - | - | bare strip 22 (33) px at x 347-540 [measured] | The black strip at the cabinets' foot is covered by neither alpha [looked]. |
| c096dcf65c3143b2 | no [looked] | - | - | - | - | none; overlap 4 px | Bathroom shell. |
| c322d270f3eb4353 | no [looked] | - | - | - | - | overlap 10 px, but only 15 px of ridge [measured] | A black residue band about 150 mm high at the foot [looked]. Not a skirting. |
| c9b817503ede4996 | cannot tell [looked] | - | - | - | - | none | Kitchen, underexposed. |
| cb4f763af1a34692 | no [looked] | - | - | - | - | bare strip 8 (23) px at x 489-535 [measured] | Debris and rubble at the foot. |
| cc7e75a1dbb94a37 | no [looked] | - | - | - | - | none; overlap 4 px | Tiled floor under a counter with a tile step (the label model calls it "step, stair"). The floor alpha runs up that step's riser [looked]. This is a plinth under the counter, not a wall skirting. |
| cf4c7cb817204e06 | cannot tell [looked] | - | - | - | - | none (the scan has no floor surface) | Counter hides the floor. |
| e5ea311a75084480 | no [looked] | - | - | - | - | none; overlap 2 px | Dark concrete room. A small ridge at the foot in crop 1. |
| e8d311aa183c4e83 | no [looked] | - | - | - | - | overlap 6 px (ridge 437 px) [measured] | Brick room, rough plaster band at the foot. |
| f056020880dc4d41 | no [looked] | - | - | - | - | none | Wall tiles stand on bare earth. A dark strip under the tile is a shadow gap, and the wall alpha covers it [looked]. |
| f330cfc156424fdd | cannot tell [looked] | - | - | - | - | none (no wall foot in the scan's crops) | Foot hidden by counters; the photo has app chrome on it. |
| f5b8f0d19a02474e | no [looked] | - | - | - | - | none; overlap 2 px | Bathroom shell. |

## How the numbers were made

- Pictures: `backend/storage/diag/census/<id>.png` (photo small, three 3x crops, plain and tinted: floor alpha green, wall alphas magenta, half strength) and `<id>_maps.png` (scan labels and class map). Extra zooms for the two skirting rooms: `*_panel_*.png`, `*_zoom_*.png`. The scripts are `census.py`, `runs.py`, `panel.py`, `hgt.py` in the same folder.
- Crops sit at three places where the floor's alpha edge meets a wall, spread along the foot. A room is judged from those crops plus the small photo.
- Heights come from the depth points (`geometry.npz`): the 3D distance between two rows on the wall at the same column. The depth model's scale was not checked against anything real, and one pixel is about 5 mm here.
- Alphas are the stored ones. Most floors and walls here were drawn by hand (`made_by: hand`); both skirting rooms have a hand-made floor.

## docs/flaws.md section 10: which step put the skirting where it is

**The two crops cannot be tied to rooms from the stored files.** `docs/flaws.md` says "it needs the room ids" (line 264) and no document I searched names them (`flaws.md`, `research-upgrade-plan.md`, `acceptance-edges.md`). None of the 36 benchmark rooms shows the two flaws of 5.2 and 5.3 as described (a pale old skirting band between a wall tile and a floor tile, or floor tile climbing a wall foot): I found one clear skirting room and it shows neither. [looked] So the owner's two photos are probably not both in the benchmark. Two rooms in `benchmark.py --list` are not in it (`d26d3ac523a645e6`, `eb42e3d4445f4607`); I did not open their photos, because the permission I was given named the 36. [judgement] The trace needs the two ids from the owner.

What the stored files do say, for the one sure skirting room, `804ae57c18234dda` (columns 580-670, rows 715-790), all [measured]:

| What | Row |
|---|---|
| Wall to skirting edge in the photo (strongest brightness step) | 738 |
| Skirting to floor edge in the photo | 758 |
| Label model's own class: floor starts | 760 |
| The scan's `labels.png`: floor starts | 758-759 |
| Floor alpha starts | 755 |
| Wall alpha ends | 754 |

- The skirting's lower edge is already in the label model's outline: its floor class begins 2 px below the photo's edge, and its map is made of 4 px cells, so that is inside the resolution. The model calls the whole skirting wall.
- A later step moved the seam 3 px up, onto the skirting (alpha at 755, edge at 758; 5 px from the class edge at 760).
- Which later step cannot be told from the stored files. In this room the floor and the walls were drawn by hand, so the stored alphas are the editor's outline. The straightener works at render time and its result is not stored. The plane seam, the depth gate (not applied to hand-made surfaces) and the straightener are all candidates. A render of the room with each switched off would settle it.

For `4c366313fc844257` (x 395-415) the same trace gives: floor alpha starts 1 to 3 px below the wall alpha's end; the class edge is 2 to 5 px lower than the floor alpha. [measured] The photo's edges are ambiguous there (gradient peaks 12 px apart), so I do not state which of them is the skirting's lower edge.

## What was not checked

I looked at three crops per room and one small photo, not the whole wall foot, so a short skirting elsewhere in a room could be missed. [judgement] Five rooms are "cannot tell" and may hold a skirting. The material call on `804ae57c18234dda` is by colour only. The bare-strip and overlap counts use my thresholds (6 px, 25 columns; 5 px overlap), and an overlap of two alphas is not proof of a visible climb, because the draw order was not checked. No render was made, so I did not see what the app draws on the skirting rooms. The two owner crops of flaws.md 5.2 and 5.3 were not found, so section 10's trace is only the nearest case. Photos of rooms outside the 36 were not opened. No model was loaded and no GPU used.
