"""A wall is one wall: what the scan gives a wall's plane that is not that wall is taken back.

A plane is infinite and a wall is not. `layout`'s `assign` gives a wall-labelled pixel to the
plane its point is nearest, so a piece of wall far from the wall, on its plane, is drawn as that
wall: on a real room the left wall's plane runs on behind the back wall, and the corridor seen
through the back wall's doorway was "Wall 1" too (18,000 px, tiled in the left wall's grid, a
room away from it). Each plain wall is looked at as pieces (connected, alpha at least 0.5) and
its largest is the wall. Of the others:

- a **speck** (under `SPECK_FRAC` of the photo) goes: a little of a wall's tile on its own;
- a piece **cut off** from the wall goes: every way from it to the wall's largest piece crosses
  the room's shell, another plain wall's tile or the floor's (`SHELL_KINDS`: a doorway in the next
  wall, wall beyond the floor). A crack of photo between two of them (up to twice `CUT_CLOSE_PX`
  wide) is no way through;
- every other piece **stays**: what stands before a wall cuts it in two and the wall goes on
  behind it, on one plane with one grid, and a person tiles both parts. That is anything left
  untiled (a pillar, a shelf), a worktop, a clad box, and the ceiling's plane, which is no
  surface: a loft's slab across a wall is "ceiling" to the scan, and the wall above it was
  51,000 px a person had tiled.

It needs no depth: the rule is the picture's own. Measured on the benchmark's 24 tuning rooms
(2026-12-21, `docs/acceptance-wall-pieces.md`): 34 of 72 walls came in more than one piece. The
pieces cut off were 9, 189,896 px, of which a person had tiled 5 %; the specks 97, 6,402 px
(43 %); the 23 that stay 552,959 px (53 %: the wall beside a pillar or above a shelf, and the wall
under a worktop, which this does not judge).

Twice: `one_piece_walls` in the scan (`scan._one_piece`), on the planes' alphas, and
`whole_as_seen` when the room is drawn (`services/drawing.py`), on what is seen of each wall once
every surface is laid: straightening an outline and putting two walls' seam on their corner make
slivers of their own (815 px of the next wall's tile along a wall's edge, on a real room).

What the scan takes from a wall stays WALL in the labels, under no surface: the leftover step
(`leftover.py`, which runs after) lists it with its reason. `scattered` is the measure: what is
seen of each plain wall, in pieces, and how many of them the rule forbids (`scripts/benchmark.py`).
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

# A piece smaller than this share of the photo is a speck (1,080 px of a 1200 x 900 photo).
SPECK_FRAC = 1e-3
# Other surfaces' tile is grown by this before a way round it is looked for: the hairline of
# photo between two surfaces is not a way from a piece to its wall. The result is the same from
# 0 to 2 on the tuning rooms; at 4 it took two halves of a wall a person had tiled.
CUT_CLOSE_PX = 2
_CLOSE = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * CUT_CLOSE_PX + 1, 2 * CUT_CLOSE_PX + 1))
# The room's shell: what a wall cannot go on behind. A ceiling, a worktop, a clad box are not.
SHELL_KINDS = ("floor", "wall")


@dataclass
class Parted:
    """A piece taken from a wall."""
    wall: str  # the wall's id
    reason: str  # "speck" | "cut_off"
    px: int


def _not_the_wall(core: np.ndarray, others: np.ndarray) -> tuple[np.ndarray, list[tuple[np.ndarray, int, str]], int]:
    """A wall's pieces that are not the wall. `core`: where the wall is (bool); `others`: where
    another surface is. Returns the wall's largest piece, then (piece, pixels, reason) for every
    other piece that is a speck or cut off, then how many pieces there are beyond the largest."""
    count, comp, stats, _ = cv2.connectedComponentsWithStats(core.astype(np.uint8), connectivity=8)
    area = stats[:, cv2.CC_STAT_AREA]
    order = sorted(range(1, count), key=lambda k: -int(area[k]))
    if not order:
        return core, [], 0
    main, loose = comp == order[0], []
    rest = [k for k in order[1:] if area[k] >= SPECK_FRAC * core.size]
    loose += [(comp == k, int(area[k]), "speck") for k in order[1:] if area[k] < SPECK_FRAC * core.size]
    if rest:
        around = cv2.dilate(others.astype(np.uint8), _CLOSE) > 0
        _, reach = cv2.connectedComponents((core | ~around).astype(np.uint8), connectivity=8)
        home = reach[main][0]  # a piece is connected and all of it is in `core`: one label each
        loose += [(comp == k, int(area[k]), "cut_off") for k in rest if reach[comp == k][0] != home]
    return main, loose, len(order) - 1


def _without(alpha: np.ndarray, gone: np.ndarray, kept: np.ndarray) -> np.ndarray:
    """`alpha` without the pieces `gone` and their soft edges: of the pixels under half that hang
    together with a dropped piece, those nearer it than any kept piece."""
    out = alpha.copy()
    out[gone] = 0
    soft = (alpha > 0) & ~gone & ~kept
    if soft.any():
        _, loose = cv2.connectedComponents((alpha > 0).astype(np.uint8), connectivity=8)
        with_gone = np.zeros(int(loose.max()) + 1, bool)
        with_gone[np.unique(loose[gone])] = True
        to_gone = cv2.distanceTransform((~gone).astype(np.uint8), cv2.DIST_L2, 3)
        to_kept = cv2.distanceTransform((~kept).astype(np.uint8), cv2.DIST_L2, 3) if kept.any() else np.inf
        out[soft & with_gone[loose] & (to_gone <= to_kept)] = 0
    return out


def one_piece_walls(alphas: dict[str, np.ndarray], planes: list) -> tuple[dict[str, np.ndarray], list[Parted]]:
    """`alphas` (by plane id) with every plain wall's specks and its pieces cut off from it taken
    out, and what was taken. `planes`: the scan's (`layout.ScanPlane`); a wall without a plane
    here, and every other kind, is returned as given. Every wall is judged against the alphas as
    given, so the order of the walls does not matter. The arrays given are not changed."""
    walls = [p.id for p in planes if p.kind == "wall" and p.id in alphas]
    out, parted = dict(alphas), []
    shell = {p.id: alphas[p.id] >= 0.5 for p in planes if p.kind in SHELL_KINDS and p.id in alphas}
    for wall in walls:
        others = np.zeros(shell[wall].shape, bool)
        for i, core in shell.items():
            if i != wall:
                others |= core
        _, loose, _ = _not_the_wall(shell[wall], others)
        if not loose:
            continue
        gone = np.zeros(shell[wall].shape, bool)
        for piece, px, reason in loose:
            gone |= piece
            parted.append(Parted(wall, reason, px))
        out[wall] = _without(alphas[wall], gone, shell[wall] & ~gone)
    return out, parted


def _seen(drawn: list[tuple[str, np.ndarray]]) -> np.ndarray:
    """Which of `drawn` is seen at each pixel (its place in the list; -1 none): a later one covers
    an earlier one where its alpha is at least 0.5."""
    seen = np.full(drawn[0][1].shape, -1, np.int32)
    for i, (_, alpha) in enumerate(drawn):
        seen[alpha >= 0.5] = i
    return seen


def _as_seen(drawn: list[tuple[str, np.ndarray]], walls: set[str], shell: set[str] | None):
    """For every wall of `walls` that is seen at all: (its id, where it is seen, its pieces that
    are not the wall, how many pieces beyond one). `shell`: the ids whose tile cuts a piece off
    (the plain walls and the floor; `walls` when None)."""
    seen = _seen(drawn)
    cuts = np.array([sid in (walls if shell is None else shell) for sid, _ in drawn] + [False])  # [-1]: nothing
    for i, (sid, _) in enumerate(drawn):
        if sid not in walls:
            continue
        mine = seen == i
        if mine.any():
            _, loose, more = _not_the_wall(mine, cuts[seen] & ~mine)
            yield sid, mine, loose, more


def scattered(drawn: list[tuple[str, np.ndarray]], walls: set[str], shell: set[str] | None = None) -> dict:
    """What is seen of the plain walls, in pieces. `drawn`: (surface id, alpha) in the order the
    room view draws them; `walls`: the ids that are plain walls; `shell`: the ids whose tile cuts
    a piece off, the plain walls and the floor (`walls` when left out). `walls`: how many of them
    are seen at all; `pieces`: their seen pieces beyond one a wall (a wall a pillar cuts in two
    has one); `apart`: those of them the rule above forbids, the specks and the pieces cut off
    from their wall; `px`: the pixels in those; `share`: those pixels over all the walls' seen
    pixels."""
    count = extra = apart = px = total = 0
    for _, mine, loose, more in (_as_seen(drawn, walls, shell) if drawn else ()):
        count += 1
        extra += more
        apart += len(loose)
        px += sum(n for _, n, _ in loose)
        total += int(mine.sum())
    return {"walls": count, "pieces": extra, "apart": apart, "px": px, "share": px / total if total else 0.0}


def whole_as_seen(drawn: list[tuple[str, np.ndarray]], walls: set[str], shell: set[str] | None = None,
                  rounds: int = 3) -> dict[str, np.ndarray]:
    """The alphas of `walls` that change when every wall is one wall as it is seen: `drawn`,
    `walls` and `shell` as `scattered` takes them. A piece taken from a wall shows what is drawn
    under it, which can leave that surface a piece of its own: looked at again, `rounds` times at
    most. The arrays given are not changed."""
    alphas, changed = dict(drawn), {}
    for _ in range(rounds if drawn else 0):
        found = list(_as_seen([(sid, alphas[sid]) for sid, _ in drawn], walls, shell))
        if not any(loose for _, _, loose, _ in found):
            break
        for sid, _, loose, _ in found:
            if loose:
                gone = np.logical_or.reduce([piece for piece, _, _ in loose])
                alphas[sid] = changed[sid] = _without(alphas[sid], gone, (alphas[sid] >= 0.5) & ~gone)
    return changed
