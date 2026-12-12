# Which walls to offer by default: a proposal (A5)

Date: 2026-12-06 · Part A5 of `docs/research-upgrade-plan.md` · **nothing is built.** You
pick an option, or leave it.

Marks: **[measured]** a number from the 36 benchmark rooms today, from each room's first
automatic scan (`storage/training/<room>/auto/`) against the truth a person left
(`storage/benchmark/rooms/<room>/gt_wall.png`). **[judgement]** my reasoning.

## The problem in numbers

The scan found 108 walls in the 36 rooms. [measured]

| What the person did with the wall | Walls | Rooms |
|---|---|---|
| Kept it (90 % or more of it is in the truth) | 85 | |
| Kept part of it (25 to 90 %) | 14 | |
| **Threw it out (25 % or less is in the truth)** | **9** | **9** |

The nine thrown out are real walls the customer did not want tiled: the wall beside the
doorway the photo was taken through, a pillar's face in front of the room, the far wall
seen through an opening, the wall behind open shelves, the wall under a worktop. They are
53 % of all the wall's wrong pixels in the benchmark (`docs/benchmark-2026-12-01.md`).
Eight rooms have a wall that was deleted by hand.

## What I tested, and what failed

I looked for something the app already knows that separates the nine from the 85.
[measured]

| Idea | Result |
|---|---|
| The wall is seen nearly edge-on | Fails. The nine are seen at 28 to 79 degrees. Seven *wanted* walls are seen at under 15 degrees. |
| The wall is much nearer than the others and touches the photo's edge | Catches 6 of the 9, and throws out 8 walls people kept. |
| The wall lies behind another wall's plane | Catches 1 of the 9, and would throw out 14 walls people kept. |
| The wall does not touch the floor | Catches 3 of the 9, and would throw out about 20 walls people kept. |
| The wall's placed grid is a sliver (under 150 mm wide) | Catches 4 of the 9, 48 % of their pixels, and **no** wall people kept. See option B. |

## The options

| | Option | Of the 9 rooms, right without a tap | Walls people kept that it would hide | Cost |
|---|---|---|---|---|
| A | **Leave it.** Every wall is offered; the cross beside a wall's chip removes it, as today. | 0 | 0 | None |
| B | **Sliver walls are not offered.** A wall whose placed grid is under 150 mm wide is kept in the scan but left out of "All walls" until the customer ticks it. | 4 (3 of the 8 rooms with a hand-deleted wall) | 0 of 85 | About half a day, behind a switch. Fragile: see below. |
| C | **Ask once.** When a room has three or more walls, the room view opens with each wall's chip visible and a one-line hint: "Tap a wall to leave it out." No wall is hidden by a rule. | 0 by rule; every room in one tap | 0 | A small change in the room view only |

## My pick: A now, C when sellers ask

[judgement] Option B looks good on paper and I do not trust it. It rests on four walls. I
cannot say *why* those four have a sliver for a grid: they are not seen edge-on, and three
of them are scattered pieces that the scan joined into one "wall". The nearest wall people
kept is at 174 mm, so the line between right and wrong is 24 mm wide. A rule I cannot
explain, tuned on four examples, is how a wanted wall goes missing in a seller's demo.

The plain fact under all of this: which walls a customer wants is a choice, not something
in the photo. No rule gets the pillar, the far wall through an opening, or the wall behind
shelves. One tap already removes a wall. So the honest improvement is to make that tap
obvious (C), not to guess.

Two things would change my pick:

1. A reason for the slivers. If the trace of the dropped walls (A2) or the probe (5.3b)
   shows those four are one failure of the scan, for example pieces of different surfaces
   fused into one wall, then that failure is fixed at its source and B is not needed.
2. Your sellers. If the first five all trip over an extra wall in their demos, C is built
   first.

## What was not checked

- The nine walls were classed by overlap with the truth only. I looked at the numbers, not
  at each of the nine photos.
- "Placed grid under 150 mm" was read from the stored scans, where a grid is shrunk to stay
  on screen. It is a signal the app has, not a real width in the room.
- 36 rooms, 9 unwanted walls. Any percentage here is a count of a handful.
