# The real-room benchmark, 36 rooms, 2026-12-01

Today's scan, from the photo, against 36 rooms corrected by hand in the app ("Fix a
surface", the delete cross) and frozen with the admin's "This room is correct" button.

- Run: `cd backend && .venv/Scripts/python scripts/benchmark.py --run`
- Result file: `backend/storage/benchmark/results/20261201-014848.json`
- Overlays, one per room and kind: `backend/storage/diag/benchmark-20261201/`
  (green = right, red = the scan tiled it and the truth does not, blue = the truth has it
  and the scan left it bare). They are drawn from the scan saved at upload
  (`storage/training/{room}/auto/`), not from this run's output, which is not saved; the
  two are the same scan version (3).
- Code: `main` at `8097635`, scan version 3, default switches (`MARBLE_INTRINSIC=auto`
  from the settings file; no other switch set). Label model: the default (OneFormer Swin-L).
- 36 of 36 rooms scored, none failed. 78 s in all, 2.1 s per room on average (the first
  room took 16 s: it loads the models). The depth points are the frozen ones; MoGe and
  Marigold do not run in the benchmark.

## The numbers

| Kind | Rooms | IoU mean | IoU median | Missed | Extra (of the photo) | Outline F (3 px) | Wrong pixels the label model already had wrong |
|---|---|---|---|---|---|---|---|
| Floor | 34 | 0.926 | 0.991 | 6.8 % | 0.10 % | 0.763 | 86 % |
| Wall | 36 | 0.810 | 0.851 | 8.6 % | 5.61 % | 0.633 | 68 % |
| Countertop | 12 | 0.591 | 0.863 | 39.0 % | 0.16 % | 0.552 | 94 % |

Tile on what is no surface in the truth: 15.2 % of those pixels on average, 7.2 % median.

How the rooms spread:

| IoU | Floor | Wall | Countertop |
|---|---|---|---|
| 0.95 and above | 26 | 9 | 4 |
| 0.90 to 0.95 | 3 | 3 | 2 |
| 0.80 to 0.90 | 2 | 8 | 1 |
| 0.60 to 0.80 | 1 | 11 | 0 |
| below 0.60 | 2 | 5 | 5 |

Where the wrong pixels come from (share of each kind's wrong pixels):

| Kind | Missed, the label model's | Missed, lost after it | Extra, the label model's | Extra, added after it |
|---|---|---|---|---|
| Floor | 79 % | 12 % | 7 % | 1 % |
| Wall | 15 % | 31 % | 53 % | 1 % |
| Countertop | 92 % | 1 % | 2 % | 5 % |

## What the overlays show

**The floor is good.** 29 of 34 rooms are at 0.90 or better. The two real failures are the
label model's: a dark floor it did not call floor at all (`c9b817503ede4996`, IoU 0) and a
floor it found only half of (`cc7e75a1dbb94a37`, 0.553).

**The countertop works or fails outright.** In 7 of 12 kitchens it is at 0.81 or better
(six of them above 0.91). In 4 it is not found at all (`4568ccfb02604095`,
`6d5a1b02722a48d3`, `9565c07ed0344017`, `cf4c7cb817204e06`) and in one only half
(`bd16aaee314e4bd7`). The missed ones are bare concrete or stone slabs in kitchens under
construction: the label model does not call them a counter, and the scan's own search for
unnamed worktops does not find them either. 94 % of the countertop's wrong pixels were
already wrong in the label model's output.

**The wall has three different problems.**

1. *Wall the customer does not want (53 % of the wall's wrong pixels).* The label model
   says "wall" and it is one, but the truth leaves it out: the wall outside the doorway
   the photo was taken through (`f056020880dc4d41`, `b733b664cac845ef`), a pillar's face
   in front of the room (`3bbb728c15404b01`), the wall behind open shelves
   (`4c366313fc844257`), the wall under a worktop (`6d5a1b02722a48d3`). In 8 rooms a
   wall was deleted by hand; those rooms hold 42 % of all the extra wall. A window grille
   tiled as wall (`6d5a1b02722a48d3`) is the one plain mistake seen in this group.
2. *Wall the label model named and the scan then dropped (31 %).* The lower half of a
   wall with a boxed-in pipe (`c096dcf65c3143b2`, 40 % of the wall missed, all of it after
   the label), `2c9ebe195b504b40` (27 % missed).
3. *Wall the label model did not name (15 %).* `5b7e4710efc6424c`: one wall of three
   found, 45 % missed.

**"Tile on object" does not mean tile on furniture here.** These rooms are bare. The
15 % is almost all problem 1: wall pixels outside the truth. In the 8 rooms with a
deleted wall it is 29.8 %, in the other 28 it is 11.0 %.

**The outlines are loose.** Outline F is 0.63 for walls and 0.76 for floors: about a
third of the wall's outline is more than 3 px from the true one.

## How far to trust these numbers

- A surface kept from the scan is its own truth. The 16 floors nobody redrew score
  0.995; the 18 redrawn by hand score 0.865. So a kept surface says "a person found it
  good enough", not "exact to the pixel", and the outline numbers lean kind.
- 12 kitchens is a small sample. The countertop's mean (0.591) is four zeros and seven
  good rooms; the median (0.863) and the count of failures say more than the mean.
- Problem 1 is partly a choice, not an error: the scan cannot know which walls the
  customer wants. The benchmark charges it all the same.
- The scan is not exactly repeatable. The 10 rooms that were also in the run of
  2026-11-29 moved by at most 0.0006 IoU, with the code restructured in between: nothing
  that matters, and it shows the restructuring did not change the scan.
- No room was changed after it was frozen (every fingerprint matches).
- If the label model is fine-tuned on these 36 rooms, they can no longer judge that
  fine-tune. Rooms kept out of training are needed for that.

## Every room

`hand` is surfaces fixed by hand out of all the room's surfaces (a deleted surface is not
counted). `-` means the room has no surface of that kind.

| Room | Photo | Hand | Floor IoU | Wall IoU | Countertop IoU | Wall missed | Wall extra | Tile outside the truth |
|---|---|---|---|---|---|---|---|---|
| 0994311656544cae | 1200x1600 | 4/5 | 0.991 | 0.969 | - | 2.8 % | 0.06 % | 0.79 % |
| 0d8b39af90f8484e | 900x506 | 3/7 | 0.992 | 0.994 | 0.814 | 0.3 % | 0.12 % | 4.26 % |
| 163caff2d2674585 | 720x540 | 3/6 | 0.991 | 0.998 | 0.941 | 0.1 % | 0.06 % | 0.64 % |
| 1f75b09fd06d417b | 1500x1000 | 6/7 | 0.996 | 0.754 | - | 15.7 % | 4.46 % | 13.76 % |
| 2a43d565eed24d4b | 900x1200 | 4/5 | 0.988 | 0.859 | - | 10.9 % | 2.36 % | 11.39 % |
| 2c9ebe195b504b40 | 900x1200 | 6/6 | 0.959 | 0.729 | - | 27.0 % | 0.11 % | 0.46 % |
| 385d5ceff95e4dfa | 900x598 | 8/8 | 0.945 | 0.844 | - | 15.0 % | 0.55 % | 4.20 % |
| 3bbb728c15404b01 | 1260x807 | 0/3 | 0.999 | 0.395 | - | 0.5 % | 15.17 % | 26.82 % |
| 4568ccfb02604095 | 405x720 | 6/7 | 0.999 | 0.746 | 0.000 | 6.0 % | 8.71 % | 21.23 % |
| 4c366313fc844257 | 800x1066 | 6/6 | 0.992 | 0.460 | 0.980 | 9.9 % | 15.43 % | 21.76 % |
| 56111b68156741bd | 900x675 | 6/6 | 0.976 | 0.964 | 0.912 | 3.2 % | 0.15 % | 0.67 % |
| 5b7e4710efc6424c | 900x1598 | 4/4 | 0.782 | 0.550 | - | 44.7 % | 0.32 % | 1.02 % |
| 663dc7be411d4a69 | 720x540 | 5/6 | 0.991 | 0.953 | - | 1.2 % | 1.62 % | 5.97 % |
| 69952160793f44f5 | 800x1067 | 7/7 | 0.842 | 0.866 | - | 8.2 % | 2.88 % | 9.30 % |
| 6d5a1b02722a48d3 | 900x677 | 6/7 | - | 0.589 | 0.000 | 9.5 % | 23.56 % | 47.48 % |
| 6f51c4ccafe0482c | 900x1200 | 4/4 | 0.987 | 0.789 | - | 8.3 % | 8.68 % | 28.15 % |
| 804ae57c18234dda | 1200x900 | 3/4 | 0.984 | 0.942 | - | 0.8 % | 2.76 % | 8.22 % |
| 8797535e24054450 | 1600x1200 | 1/3 | 1.000 | 0.994 | - | 0.6 % | 0.00 % | 0.03 % |
| 8bbf519163ee4ac2 | 900x1199 | 5/6 | 0.991 | 0.748 | - | 6.0 % | 13.58 % | 47.06 % |
| 8e02c7983aaf4e60 | 1600x1200 | 5/6 | 0.994 | 0.861 | - | 13.7 % | 0.08 % | 0.16 % |
| 9565c07ed0344017 | 900x582 | 6/8 | 0.998 | 0.965 | 0.000 | 1.5 % | 0.86 % | 2.01 % |
| 9b3457a8b17647c2 | 900x1349 | 5/5 | 0.967 | 0.915 | - | 7.4 % | 0.44 % | 1.00 % |
| a9cb3d49dae74ef5 | 1152x768 | 6/6 | 0.968 | 0.893 | - | 5.5 % | 2.16 % | 6.12 % |
| b733b664cac845ef | 900x900 | 3/5 | 0.994 | 0.641 | - | 4.2 % | 19.76 % | 48.87 % |
| bd16aaee314e4bd7 | 900x675 | 5/7 | 0.964 | 0.999 | 0.508 | 0.1 % | 0.01 % | 2.48 % |
| c096dcf65c3143b2 | 800x1067 | 9/9 | 0.922 | 0.594 | - | 40.5 % | 0.10 % | 1.47 % |
| c322d270f3eb4353 | 1280x960 | 2/5 | 0.999 | 0.995 | - | 0.3 % | 0.17 % | 0.94 % |
| c9b817503ede4996 | 900x1200 | 4/8 | 0.000 | 0.787 | 0.988 | 8.3 % | 4.98 % | 11.35 % |
| cb4f763af1a34692 | 1600x1533 | 3/4 | 0.998 | 0.858 | - | 0.1 % | 6.12 % | 12.56 % |
| cc7e75a1dbb94a37 | 780x502 | 2/8 | 0.553 | 0.776 | 0.991 | 22.3 % | 0.04 % | 4.94 % |
| cf4c7cb817204e06 | 900x506 | 6/6 | - | 0.823 | 0.000 | 6.3 % | 7.36 % | 18.34 % |
| e5ea311a75084480 | 1200x1600 | 4/5 | 0.997 | 0.725 | - | 2.0 % | 14.34 % | 36.72 % |
| e8d311aa183c4e83 | 1600x1200 | 1/3 | 0.827 | 0.884 | - | 0.1 % | 7.28 % | 21.85 % |
| f056020880dc4d41 | 900x675 | 2/4 | 0.998 | 0.691 | - | 0.0 % | 24.50 % | 68.29 % |
| f330cfc156424fdd | 952x1600 | 7/7 | 0.916 | 0.937 | 0.962 | 5.2 % | 0.37 % | 2.10 % |
| f5b8f0d19a02474e | 900x1194 | 4/5 | 0.991 | 0.666 | - | 19.9 % | 12.86 % | 53.68 % |
