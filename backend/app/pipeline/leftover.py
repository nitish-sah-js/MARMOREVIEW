"""What the scan left bare: wall the label model saw that no surface covers.

The label model says which pixels are wall; the scan then fits wall planes and gives each
plane its alpha. A wall the plane search lost (a second wall, a pillar's side) stays
WALL in the labels and is under no surface, so the render leaves it as the photo. This
module measures that and says why: `bare_wall` is the wall-labelled pixels under no
surface, in pieces big enough to be a wall somebody would notice, `bare_wall_share` is
how much of the room's wall that is, and `judge` gives each piece one reason it is bare
(`REASONS`), with the faces of a piece that is really a pillar or a box. It tiles nothing.

A pixel is under a surface when that surface's alpha is at least 0.5; surfaces of every
kind count (a wall-labelled pixel the floor's alpha covers is not bare).
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import clad, layout, straighten
from . import faces as faces_mod
from .labels import OBJECT, WALL

# The scan leaves a safety margin of a few pixels of untiled wall beside every object: that is
# not a piece of wall anybody forgot. A bare strip narrower than 2 * OPEN_PX + 1 vanishes.
OPEN_PX = 7
# A piece smaller than this share of the photo is a speck, not a wall.
MIN_PIECE_FRAC = 0.002
# A plane holds a piece when this share of its points lies within the points' noise band of it.
FLAT = 0.8
# A pillar or a box stands before a found wall: a vertical face of it is parallel to that wall
# (within `BOX_PARALLEL_DEG`) and stands at most `BOX_REACH_MM` before it, and the whole piece is no
# deeper than `BOX_MAX_DEPTH_MM` along the wall's normal. A far wall seen over a half wall, or a
# strip on the photo's border, is not a box.
BOX_REACH_MM = 1000.0
BOX_PARALLEL_DEG = 10.0
BOX_MAX_DEPTH_MM = 1500.0

# Why a piece is bare: one per piece, the first that holds, in this order.
REASONS = {
    "no_floor": "the scan found no floor, so nothing can be said about the piece's height or faces",
    "no_wall": "the scan found no wall to stand it on",
    "no_depth": "the depth model left too few points under the piece to say what it is",
    "low": "it stands under a metre tall: a box, a cabinet or a half wall, not a wall",
    "beyond": "it lies behind a wall's plane: wall seen through an opening, left bare",
    "clad": "a pillar or a box that stands off the wall: its faces are in `Piece.faces`",
    "on_wall": "it lies on a wall's plane: the depth check cut it out of that wall, and that judgement stands",
    "not_flat": "none of the above: a round column or clutter, no plane holds it",
    "not_a_box": "flat, but it stands before no wall that it is parallel to, or it is deeper than a box: not a pillar",
    "untiled": "a pillar or a box whose faces the scan could have laid, with the switch off",
    "too_many": "more pillars or boxes than the scan lays (`MAX_BOXES`): the smaller ones stay bare",
    "no_quad": "a pillar or a box with a face that has no quad that can be drawn",
}


def bare_wall(labels: np.ndarray, surfaces: list) -> np.ndarray:
    """Wall-labelled pixels under no surface, opened with a disk of `OPEN_PX` (the margin
    beside an object is not a piece), keeping the connected pieces of at least
    `MIN_PIECE_FRAC` of the photo. A bool array the photo's size."""
    bare = labels == WALL
    for surface in surfaces:
        bare &= surface.alpha < 0.5
    if not bare.any():
        return bare
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * OPEN_PX + 1, 2 * OPEN_PX + 1))
    # The default border does not erode at the photo's edge: a strip along it is a piece.
    opened = cv2.morphologyEx(bare.astype(np.uint8), cv2.MORPH_OPEN, disk)
    count, comp, stats, _ = cv2.connectedComponentsWithStats(opened, connectivity=8)
    keep = np.zeros(count, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= MIN_PIECE_FRAC * labels.size
    return keep[comp]


def bare_wall_share(labels: np.ndarray, surfaces: list) -> float:
    """The bare wall's pixels over the wall-labelled pixels; 0.0 when there is no wall."""
    wall = int((labels == WALL).sum())
    if wall == 0:
        return 0.0
    return float(bare_wall(labels, surfaces).sum()) / wall


@dataclass(eq=False)  # arrays: compared by identity
class Piece:
    mask: np.ndarray  # bool, the photo's size: one connected piece of `bare_wall`
    reason: str  # one of `REASONS`
    faces: list = field(default_factory=list)  # `faces.Face`s, for the reason "clad"
    group: str | None = None


def _points_under(mask: np.ndarray, geo, pp: layout._PixelPoints) -> tuple[np.ndarray, int]:
    """The valid depth points under a piece (one per grid cell its pixels map to) and how many
    grid cells it covers."""
    ys, xs = np.nonzero(mask)
    gw = geo.valid.shape[1]
    cells = np.unique(pp.iy[ys] * gw + pp.ix[xs])
    gy, gx = np.divmod(cells, gw)
    ok = geo.valid[gy, gx] & np.isfinite(geo.points[gy, gx]).all(-1)
    return geo.points[gy[ok], gx[ok]].astype(np.float64), len(cells)


def _band(plane) -> float:
    """How far from a wall's plane a point is still on it (mm)."""
    return max(layout.SUPPORT_TOL_FRAC, plane.band) * plane.distance


def judge(image_bgr: np.ndarray, labels: np.ndarray, planes: list, surfaces: list, geo) -> list[Piece]:
    """One `Piece` per piece of `bare_wall`, largest first, each with the first reason that
    holds (the order of `REASONS`)."""
    bare = bare_wall(labels, surfaces)
    count, comp, stats, _ = cv2.connectedComponentsWithStats(bare.astype(np.uint8), connectivity=8)
    order = sorted(range(1, count), key=lambda k: -stats[k, cv2.CC_STAT_AREA])
    floor = next((p for p in planes if p.kind == "floor"), None)
    walls = [p for p in planes if p.kind == "wall"]
    pp = layout._PixelPoints(geo, labels.shape) if floor is not None and order else None
    return [_judge_piece(image_bgr, comp == k, floor, walls, geo, pp) for k in order]


def _judge_piece(image_bgr, mask, floor, walls, geo, pp) -> Piece:
    if floor is None:
        return Piece(mask, "no_floor")
    if not walls:
        return Piece(mask, "no_wall")
    pts, cells = _points_under(mask, geo, pp)
    if len(pts) < layout.PILASTER_MIN_POINTS or len(pts) < 0.5 * cells:
        return Piece(mask, "no_depth")
    # The floor's plane is {X : n @ X == d}, the camera on its near side: a point above the
    # floor has the smaller n @ X.
    heights = floor.distance - pts @ floor.normal
    low, high = np.percentile(heights, [2, 98])
    if high - low < layout.PILASTER_MIN_HEIGHT_MM:
        return Piece(mask, "low")
    if any(float(np.median(pts @ w.normal)) - w.distance > _band(w) for w in walls):
        return Piece(mask, "beyond")
    found = faces_mod.split_faces(mask.astype(np.float32), geo, floor.normal, image_bgr=image_bgr)
    if len(found) >= 2:
        # Each vertical face against the walls, by the face's own points.
        for face in found:
            if face.role == "top":
                continue
            under = _points_under(face.alpha >= 0.5, geo, pp)[0]
            for w in _walls_before(face.normal, under, walls):
                span = np.percentile(pts @ w.normal, [2, 98])
                if span[1] - span[0] <= BOX_MAX_DEPTH_MM:
                    return Piece(mask, "clad", found)
        return Piece(mask, "not_a_box")
    fit = layout._ransac(pts, layout._vertical(floor.normal), np.random.default_rng(0))
    if fit is None:
        return Piece(mask, "not_flat")
    plane = fit[0]
    near = np.abs(pts @ plane.normal - plane.distance) < faces_mod.band_mm(pts[:, 2])
    if near.mean() < FLAT:
        return Piece(mask, "not_flat")
    # Where the plane lies against each wall's, by its own points (signed: negative is nearer
    # the camera, in front of the wall's plane).
    own = pts[near]
    off = [(w, float(np.median(own @ w.normal)) - w.distance) for w in walls]
    if any(abs(d) <= _band(w) and _parallel(plane.normal, w.normal) for w, d in off):
        return Piece(mask, "on_wall")
    if _walls_before(plane.normal, own, walls):
        face = faces_mod.Face(plane.normal, plane.distance, mask.astype(np.float32), "front")
        return Piece(mask, "clad", [face])
    return Piece(mask, "not_a_box")


def _parallel(a: np.ndarray, b: np.ndarray) -> bool:
    """Whether two unit normals are within `BOX_PARALLEL_DEG` of each other, either sign."""
    return abs(float(a @ b)) >= np.cos(np.radians(BOX_PARALLEL_DEG))


def _walls_before(normal: np.ndarray, pts: np.ndarray, walls: list) -> list:
    """The walls a vertical face (its `normal`, its own points `pts`) stands before: parallel to
    the wall, on the wall's side of the camera, nearer than the wall's band and at most
    `BOX_REACH_MM` nearer. `n @ X` is negative for a point on the far side of the camera from a
    wall's plane, which "nearer than the plane" alone would call proud of every wall."""
    if len(pts) == 0:
        return []
    out = []
    for w in walls:
        if not _parallel(normal, w.normal):
            continue
        m = float(np.median(pts @ w.normal))
        if m > 0 and w.distance - BOX_REACH_MM <= m < w.distance - _band(w):
            out.append(w)
    return out


# Pillars or boxes the scan lays in one room: a room with more bare "boxes" than this is a
# room the label model got wrong, not a room of pillars.
MAX_BOXES = 3
# The order surfaces are drawn in (`services/drawing.render_key`, which a pipeline module cannot import).
_DRAW_RANK = {"floor": 0, "wall": 1, "countertop": 2, "counter_edge": 2}


def _draw_key(surface) -> tuple[int, int]:
    return _DRAW_RANK.get(surface.kind, 3), 1 if surface.group else 0


def _lay_piece(image_bgr: np.ndarray, piece: Piece, geo, floor, lines: np.ndarray):
    """The faces of a clad piece as the scan lays them, or None when none has a quad.

    A piece is laid the way a hand-made box is: its mask blurred and straightened, the faces
    found again on that selection (`clad.clad_faces`). When that gives nothing (a one-face
    piece is one plane to it, or the second split found no face) the faces `judge` found are
    laid as they are, a one-face piece on the blurred and straightened selection, and where
    that has no quad on the raw mask."""
    laid = clad.clad_faces(image_bgr, piece.mask, geo, floor.normal, floor, lines)
    if laid is not None:
        return laid
    raw = piece.mask.astype(np.float32)
    if len(piece.faces) == 1:
        sel = clad.selection(image_bgr, piece.mask, lines)
        one = dataclasses.replace(piece.faces[0], alpha=sel)
        laid = clad.lay_faces(image_bgr, sel, [one], geo.focal_px, floor.normal, floor)
        if laid is not None:
            return laid
    return clad.lay_faces(image_bgr, raw, piece.faces, geo.focal_px, floor.normal, floor)


def tile_leftovers(image_bgr: np.ndarray, labels: np.ndarray, planes: list, surfaces: list, geo) -> list[Piece]:
    """Judge the bare wall and clad each piece that has faces, largest first, up to `MAX_BOXES`
    (the rest become "too_many"; a piece whose faces have no quad becomes "no_quad").

    `surfaces` is changed in place: each box's faces are added (`clad.add_clad`, source "scan")
    and the list is put back in drawing order, a box's faces after the last plain wall. A box is
    laid like a hand-made one (`_lay_piece`): on its mask blurred and straightened, so its edge
    is soft and straight, not the label map's own ragged one. The straightened edge may reach
    onto an object, so nothing may gain tile on an object: on every OBJECT pixel the surfaces
    already there keep at most the alpha they had and a new face has none."""
    pieces = judge(image_bgr, labels, planes, surfaces, geo)
    floor = next((p for p in planes if p.kind == "floor"), None)
    objects = labels == OBJECT
    lines = None  # the photo's straight edges: found once, and only when a piece is clad
    made = 0
    for piece in pieces:
        if piece.reason != "clad":
            continue
        if made >= MAX_BOXES:
            piece.reason, piece.faces = "too_many", []
            continue
        if lines is None:
            lines = straighten.photo_lines(image_bgr)
        laid = _lay_piece(image_bgr, piece, geo, floor, lines)
        if laid is None:
            piece.reason, piece.faces = "no_quad", []
            continue
        before = [s.alpha for s in surfaces]
        group = clad.next_group(surfaces)
        clad.add_clad(surfaces, laid, group, source="scan")
        for s, was in zip(surfaces, before):
            s.alpha = np.where(objects, np.minimum(s.alpha, was), s.alpha).astype(np.float32)
        for s in surfaces[len(before):]:
            s.alpha = np.where(objects, 0.0, s.alpha).astype(np.float32)
        clad.reach_under(surfaces[:len(before)], laid, objects)
        piece.group = group
        made += 1
    surfaces.sort(key=_draw_key)
    return pieces


def describe(pieces: list[Piece]) -> list[dict]:
    """The pieces as `RoomScan.leftovers` saves them: plain Python values only (`scan.json`
    is written with `json`)."""
    out = []
    for p in pieces:
        x, y, w, h = cv2.boundingRect(p.mask.astype(np.uint8))
        out.append({"reason": p.reason, "px": int(p.mask.sum()), "box": [int(x), int(y), int(w), int(h)],
                    "group": p.group})
    return out
