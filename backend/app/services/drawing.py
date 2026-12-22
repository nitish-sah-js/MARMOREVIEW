"""What the room view and the editor's preview draw with.

The order surfaces are drawn in, the parts of a split surface, the pixels a surface
may not tile, a worktop's corners and band, and the front faces of a countertop drawn
by hand. `POST /api/rooms/{id}/compose` and `POST /api/render` both use them, so the
two cannot drift apart.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache

import cv2
import numpy as np

from .. import storage
from ..models import Marble, Room, session
from ..pipeline import (config, countertop, coverage, depth, geometry, labels, layout, level, partition, pieces,
                        room_edges, scan, slab_edge, straighten)
from ..pipeline import skirting as skirt
from ..products import DEFAULT_EDGE_PROFILE, DEFAULT_OVERHANG_MM
from . import geometry_cache

log = logging.getLogger("marble")


@lru_cache(maxsize=8)
def photo_lines(image_name: str) -> np.ndarray:
    """The room photo's straight edges, which surface edges snap to (cached per photo)."""
    return straighten.photo_lines(storage.load_image("rooms", image_name))


def not_this_surface(label_map: np.ndarray | None, kind: str) -> np.ndarray | None:
    """Pixels a straightened edge without the photo's evidence may not tile more than the
    surface already does: the scan's objects (and countertops, for floors and walls), with
    their safety margin, as the surfaces were cut."""
    if label_map is None:
        return None
    codes = [labels.OBJECT] if kind in ("countertop", "counter_edge") else [labels.OBJECT, labels.COUNTERTOP]
    k = 2 * coverage.SAFETY_PX + 1
    return cv2.dilate(np.isin(label_map, codes).astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool)


@dataclass
class Drawn:
    """What the room view draws the plain walls and the floor with (`drawn_room`):
    `outlines` by surface id (the surfaces being drawn), and with the skirting the walls'
    `feet` (every wall in the room's frame, laid or not: what its band stands in and is
    lit by) and their `bands` of the floor's tile as they are drawn, by wall id; a laid wall's
    band is drawn right after its wall, covering `covers`, and in its `zones` (below the band's
    top line, where the wall is its band: `skirting.over_wall`) over what was there before the
    wall; or, where `after` names another wall, right after that one (a later wall laid over
    part of it that the depth says is this wall's)."""
    outlines: dict[str, np.ndarray]
    feet: dict[str, np.ndarray] = field(default_factory=dict)
    bands: dict[str, np.ndarray] = field(default_factory=dict)
    covers: dict[str, np.ndarray] = field(default_factory=dict)
    zones: dict[str, np.ndarray] = field(default_factory=dict)
    after: dict[str, str] = field(default_factory=dict)


def drawn_outlines(room_scan, surfaces, photo: np.ndarray, lines: np.ndarray | None,
                   wall_planes: dict, geo: depth.RoomGeometry | None,
                   skirting: str | None = None) -> dict[str, np.ndarray]:
    """The alpha every plain wall and floor of `surfaces` is drawn with, by id
    (`drawn_room`'s outlines; `skirting` as there, the room unmeasured)."""
    return drawn_room(room_scan, surfaces, photo, lines, wall_planes, geo, skirting).outlines


def room_floor(room_scan, geo: depth.RoomGeometry | None):
    """The floor's plane fitted to the scan's floor labels and the room's points (the
    model's mm), as `geometry_cache.room_down` fits it from the stored labels; None without."""
    if geo is None or room_scan.labels is None:
        return None
    pts = layout._class_points(room_scan.labels, labels.FLOOR, geo)
    fit = layout._fit_floor(pts, np.random.default_rng(0)) if len(pts) >= layout.MIN_POINTS else None
    if fit is None:
        return None
    return layout.ScanPlane("floor", "floor", fit.normal, fit.distance, room_scan.labels == labels.FLOOR)


def drawn_room(room_scan, surfaces, photo: np.ndarray, lines: np.ndarray | None, wall_planes: dict,
               geo: depth.RoomGeometry | None, skirting: str | None = None, frames: dict | None = None,
               floor=None) -> Drawn:
    """The outlines the room view draws `surfaces` with (the compose's layers, in drawing
    order), and the skirting's bands. `POST /api/rooms/{id}/compose` draws with these and
    `scripts/benchmark.py` scores them, so the benchmark cannot score a room the app does
    not draw.

    `skirting`: None, today's outlines (`_outlines_as_before`). "on" / "off" (the
    request's, under `MARBLE_SKIRTING`): the skirting's outlines (`_outlines_with_skirting`)
    where it can do something - "off" with a plain wall laid, "on" with the floor laid -
    and the room has depth points, a floor and walls in its frame; else today's. `frames`:
    the walls' frames as the room is drawn (`level.wall_frames`, after
    `roomscale.scaled_frames`); `floor`: the floor's plane (the model's mm). Without them
    they are fitted here, in the model's mm (the benchmark's unmeasured room)."""
    laid_walls = [s for s in surfaces if s.kind == "wall" and not s.group]
    floor_laid = any(s.kind == "floor" for s in surfaces)
    acts = (skirting == "off" and bool(laid_walls)) or (skirting == "on" and floor_laid)
    if acts and geo is not None and wall_planes:
        floor = floor if floor is not None else room_floor(room_scan, geo)
        if frames is None and floor is not None:
            frames = level.wall_frames(room_scan.surfaces, geo, floor, photo, wall_planes)
        framed = [s for s in room_scan.surfaces if s.kind == "wall" and not s.group
                  and s.id in (frames or {}) and s.id in wall_planes]
        if floor is not None and framed:
            return _outlines_with_skirting(room_scan, surfaces, photo, lines, wall_planes, geo, skirting,
                                           frames, floor, framed)
    return Drawn(_outlines_as_before(room_scan, surfaces, photo, lines, wall_planes, geo))


def _wall_blocked(photo, label_map) -> np.ndarray:
    """What no wall may be joined over: an object's (with the margin the scan keeps around
    it) and a worktop's pixels."""
    if label_map is None:
        return np.zeros(photo.shape[:2], bool)
    return coverage.object_alpha(photo, label_map, {labels.OBJECT, labels.COUNTERTOP}) > 0


def _frame_line(frame) -> tuple:
    """(plane, floor line's v) of a wall's frame."""
    plane, origin = frame
    return plane, origin[1]


def _outlines_with_skirting(room_scan, surfaces, photo, lines, wall_planes, geo, mode, frames, floor,
                            framed) -> Drawn:
    """The skirting's outlines (the order of `docs/research-upgrade-plan.md` 5.3a): every
    plain wall in the room's frame, laid or not, straightened, then closed down to its
    floor line (`skirting.foot`), then joined to its neighbours (`level.join_walls`) and
    seamed on their corners (`level.corner_seams`): those alphas are the walls' and their
    bands'. With "on" each such wall's band (`skirting.band`; a wall that is not laid only
    where its foot meets the laid floor's edge); the floor closed up to the laid walls'
    feet and the bands (`skirting.under`)."""
    shape = photo.shape[:2]
    label_map = room_scan.labels
    drawn_ids = [s.id for s in surfaces]
    walls = [s for s in surfaces if s.kind == "wall" and not s.group]
    walls += [s for s in framed if s.id not in drawn_ids]
    forbid = not_this_surface(label_map, "wall")
    alpha = {s.id: straighten.straighten_alpha(s.alpha, photo, lines, forbid) for s in walls}
    objects = forbid if forbid is not None else np.zeros(shape, bool)
    framed_ids = {s.id for s in framed}
    # a wall whose frame misses where the photo shows it meeting the floor is drawn as before
    # (the geometry misjudged it: its floor line, and a band on it, float off the wall's foot)
    scan_floor = np.zeros(shape, np.float32)
    for x in room_scan.surfaces:
        if x.kind == "floor":
            scan_floor = np.maximum(scan_floor, x.alpha)
    for s in list(framed):
        off = skirt.seam_offset(alpha[s.id], scan_floor, *_frame_line(frames[s.id]))
        if off is not None and abs(off) > skirt.SEAM_TOL_MM:
            framed_ids.discard(s.id)
    framed = [s for s in framed if s.id in framed_ids]
    on_walls: dict[str, np.ndarray | None] = {}

    def on_wall(sid: str) -> np.ndarray | None:
        """The pixels the depth puts on wall `sid`'s plane (`room_edges.on_plane`, the floor and
        the other walls beside it); None for a wall without a plane."""
        if sid not in on_walls:
            fit = wall_planes.get(sid)
            beside = [(floor.normal, floor.distance)] + [(p.normal, p.distance) for k, p in wall_planes.items()
                                                         if k != sid]
            on_walls[sid] = None if fit is None else room_edges.on_plane(
                geo, fit.normal, fit.distance, shape, skirt.ON_WALL_TOL_FRAC * fit.distance, beside=beside)
        return on_walls[sid]

    for s in walls:
        if s.id not in framed_ids:
            continue
        # objects and worktops with their margin, every other surface but the floor and the
        # other walls in the frame: where two of those meet, `corner_seams` below draws their
        # seam on the planes' line (blocked by each other's soft corner, at 0.5 each, neither
        # foot was closed and the corner kept a hairline of the photo's skirting)
        blocked = objects.copy()
        for x in room_scan.surfaces:
            if x.id != s.id and x.kind != "floor" and x.id not in framed_ids:
                blocked |= x.alpha >= 0.5
        plane, origin = frames[s.id]
        alpha[s.id] = skirt.foot(alpha[s.id], plane, origin[1], blocked, on_wall(s.id))
    hand_walls = {x.id for x in room_scan.surfaces if x.id in alpha and x.source == "hand"}
    if len(alpha) > 1 and hand_walls:
        blocked = _wall_blocked(photo, label_map)
        for x in room_scan.surfaces:
            if x.id not in alpha:
                blocked |= x.alpha >= 0.5
        alpha = level.join_walls(alpha, hand_walls, blocked)
    if len(alpha) > 1:
        alpha = level.corner_seams(alpha, wall_planes, geo, shape)
    out = {s.id: alpha[s.id] for s in walls if s.id in drawn_ids}
    floors = [s for s in surfaces if s.kind == "floor"]
    for surf in floors:
        out[surf.id] = straighten.straighten_alpha(surf.alpha, photo, lines, not_this_surface(label_map, surf.kind))
    feet = {s.id: alpha[s.id] for s in framed}
    bands: dict[str, np.ndarray] = {}
    covers: dict[str, np.ndarray] = {}
    zones: dict[str, np.ndarray] = {}
    after: dict[str, str] = {}
    if mode == "on" and floors:
        edge = out[floors[0].id] >= 0.5
        near = cv2.dilate(edge.astype(np.uint8), cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (2 * level.gap_px(shape) + 1,) * 2)).astype(bool)
        for s in framed:
            plane, origin = frames[s.id]
            b, zone, stand = skirt.band_parts(feet[s.id], plane, origin[1], skirt.HEIGHT_MM, skirt.FOOT_REACH_MM)
            b, zone = b * stand[None, :], zone & stand[None, :]  # under a wall only
            if s.id not in drawn_ids:  # a wall not laid: only where its foot meets the laid floor
                b = b * ((b > 0) & near).any(0)[None, :]
            # ... and only where it shows: at a corner the wall drawn first keeps the strip
            # around the planes' line and the next is laid over it (`level.corner_seams`), so
            # its foot runs on under the next wall, and a band cut from that foot and drawn
            # after every wall lay on the next wall, past the corner (the gate's eb42). A laid
            # wall's band is drawn right after its wall, so the next wall covers it (here it
            # only leaves where that one is whole); a band of a wall not laid is drawn after
            # every wall and leaves the later walls' share. Except where the depth says the
            # pixel is this wall's and not the later one's: a misfitted plane (a narrow return,
            # its points few) puts `corner_seams`' line off the corner, and the later wall,
            # laid over this one's foot there, has no band of its own on it (the gate's 2a43,
            # 37 columns): the band stays, drawn after that wall
            order = list(alpha)
            cover = None
            if s.id in drawn_ids and b.any():
                b, cover = skirt.over_wall(alpha[s.id], b, zone)
            rows = np.nonzero((b > 0).any(1))[0]
            y = slice(rows[0], rows[-1] + 1) if len(rows) else slice(0, 0)
            for k in order[order.index(s.id) + 1:]:
                a = np.clip(alpha[k][y], 0.0, 1.0)
                if not (a > 0).any():
                    continue
                mine_s, theirs = on_wall(s.id), on_wall(k)
                mine = (mine_s[y] & ~theirs[y]) if mine_s is not None and theirs is not None else np.zeros(a.shape, bool)
                if s.id in drawn_ids:
                    keep = (a < 0.99) | mine
                    if k in drawn_ids and (mine & (a >= 0.99) & (b[y] > 0)).any():
                        after[s.id] = k  # laid over by k where it stays: drawn after k
                else:
                    keep = np.where(mine, 1.0, 1.0 - a)
                b[y] *= keep
                if cover is not None:
                    cover[y] *= keep
            if b.any():
                bands[s.id] = b.astype(np.float32)
                if cover is not None:
                    covers[s.id], zones[s.id] = cover, zone
        # a band drawn after a later wall is drawn after that wall's own band too, and is the
        # depth's answer where the two meet: the later band leaves where it covers (else a
        # band no one sees costs a render: the gate's 2a43, 107 px under its neighbour's)
        for sid, k in after.items():
            if k in bands:
                keep = (covers.get(sid, bands[sid]) < 0.99)
                bands[k] = (bands[k] * keep).astype(np.float32)
                if k in covers:
                    covers[k] = covers[k] * keep
                if not bands[k].any():
                    bands.pop(k)
                    covers.pop(k, None)
                    zones.pop(k, None)
    for surf in floors:  # the floor closed up to what is drawn over its edge
        over = [out[s.id] for s in walls if s.id in drawn_ids] + list(bands.values())
        if not over:
            continue
        blocked = not_this_surface(label_map, "floor")
        blocked = np.zeros(shape, bool) if blocked is None else blocked.copy()
        for x in room_scan.surfaces:
            if x.kind != "floor" and (x.kind != "wall" or x.group):
                blocked |= x.alpha >= 0.5
        # ... and what the depth says is neither the floor nor a wall: a box the label model
        # called wall stands between the floor and a foot, and is not the floor's to close over
        # (the tolerance is the walls' at their distance: the floor's plane distance is the
        # camera's height, not how far its points at the walls' feet are)
        planes = [(floor.normal, floor.distance)] + [(p.normal, p.distance) for p in wall_planes.values()]
        tol = skirt.ON_WALL_TOL_FRAC * max(p.distance for p in wall_planes.values())
        blocked |= ~room_edges.on_any_plane(geo, planes, shape, tol)
        out[surf.id] = skirt.under(out[surf.id], np.maximum.reduce(over), blocked)
    return Drawn(out, feet, bands, covers, zones, after)


def _outlines_as_before(room_scan, surfaces, photo: np.ndarray, lines: np.ndarray | None,
                        wall_planes: dict, geo: depth.RoomGeometry | None) -> dict[str, np.ndarray]:
    """The alpha every plain wall and floor of `surfaces` is drawn with, by id, without
    the skirting.

    Each outline is straightened (`straighten.straighten_alpha`, never onto what
    `not_this_surface` forbids) and gets back what that took from a crack between two tiles
    (`_no_new_cracks`); then, before any wall is drawn, the crack of photo between
    a hand-made wall and its neighbour is closed (`level.join_walls`) and the seam of two
    walls that form a corner is put on the corner of their planes (`level.corner_seams`);
    last, every scanned wall is one wall as it is seen (`_walls_whole`).
    `surfaces` are the ones being drawn, in drawing order (the compose's layers);
    `wall_planes` the plain walls' planes (`geometry_cache.wall_frames`), `geo` the room's
    points. A worktop is drawn by `countertop.render_worktop` and a clad object's faces are
    stored straightened: neither is here.

    `POST /api/rooms/{id}/compose` draws with these and `scripts/benchmark.py` scores them,
    so the benchmark cannot score a room the app does not draw."""
    shape = photo.shape[:2]
    label_map = room_scan.labels
    wall_alpha = {surf.id: straighten.straighten_alpha(surf.alpha, photo, lines,
                                                       not_this_surface(label_map, surf.kind))
                  for surf in surfaces if surf.kind == "wall" and not surf.group}
    wall_alpha = _no_new_cracks(wall_alpha, {s.id: s.alpha for s in surfaces if s.id in wall_alpha})
    hand_walls = {x.id for x in room_scan.surfaces if x.id in wall_alpha and x.source == "hand"}
    if len(wall_alpha) > 1 and hand_walls:
        # not an object's (with the margin the scan keeps around it), nor another surface's
        blocked = (coverage.object_alpha(photo, label_map, {labels.OBJECT, labels.COUNTERTOP}) > 0
                   if label_map is not None else np.zeros(shape, bool))
        for x in room_scan.surfaces:
            if x.id not in wall_alpha:
                blocked |= x.alpha >= 0.5
        wall_alpha = level.join_walls(wall_alpha, hand_walls, blocked)
    if len(wall_alpha) > 1 and wall_planes:
        # ... and the seam of two walls that form a corner drawn on the corner of their
        # planes: only there do their joints coincide
        wall_alpha = level.corner_seams(wall_alpha, wall_planes, geo, shape)
    out = dict(wall_alpha)
    for surf in surfaces:  # the floor
        if surf.kind not in ("countertop", "counter_edge") and not surf.group and surf.id not in out:
            out[surf.id] = straighten.straighten_alpha(surf.alpha, photo, lines,
                                                       not_this_surface(label_map, surf.kind))
    # in drawing order (`surfaces`): the floor is under the walls
    out = _no_new_cracks({s.id: out[s.id] for s in surfaces if s.id in out},
                         {s.id: s.alpha for s in surfaces if s.id in out})
    out.update(_walls_whole(room_scan, out))
    return out


CRACK_PX = 3  # a crack between two tiles is at most twice this wide
CRACK_LOST = 0.1  # ... and shows this much more of the photo than the stored alphas did
_CRACK = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * CRACK_PX + 1, 2 * CRACK_PX + 1))


def _no_new_cracks(outlines: dict[str, np.ndarray], stored: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """`outlines` (in drawing order) with no crack between two tiles that their stored alphas did
    not have. Each outline is straightened on its own, a pixel or two inside the line it finds:
    where two surfaces met, that left a hairline of photo between their tiles (bare pixels, or
    two soft edges side by side: a half and three quarters, on a real corner). Where the
    outlines together cover a pixel less than the stored alphas did (by `CRACK_LOST`), in a
    crack (at most twice `CRACK_PX` wide) with whole tile on both sides, the surfaces have
    their stored edges again (within `CRACK_PX - 1` px of it), and the one drawn first reaches
    under the next one's edge (two soft edges that only meet show a quarter of the photo).
    Nothing is tiled that was not tiled as stored, and an edge with no tile beyond it stays
    where the straightening put it."""
    if len(outlines) < 2 or not config.clean_seams_enabled():  # MARBLE_CLEAN_SEAMS
        return outlines
    now = np.clip(sum(outlines.values()), 0.0, 1.0)
    was = np.clip(sum(stored[k] for k in outlines), 0.0, 1.0)
    whole = (now >= 0.99).astype(np.uint8)
    crack = (cv2.morphologyEx(whole, cv2.MORPH_CLOSE, _CRACK) > 0) & (was - now > CRACK_LOST)
    if not crack.any():
        return outlines
    near = cv2.dilate(crack.astype(np.uint8), np.ones((2 * CRACK_PX - 1,) * 2, np.uint8)) > 0
    out = {k: np.where(near, np.maximum(a, stored[k]), a).astype(a.dtype) for k, a in outlines.items()}
    total = np.clip(sum(out.values()), 0.0, 1.0)
    under = near.copy()
    for k in out:  # the first one drawn there: the whole of it, under the others' edges
        mine = under & (out[k] > 0)
        out[k][mine] = total[mine]
        under &= ~mine
    return out


def _walls_whole(room_scan, outlines: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """The scanned walls' outlines that change when every wall is one wall as the room is seen
    (`pieces.whole_as_seen`; `MARBLE_WALL_PIECES`): a straightened outline and a corner's seam
    leave slivers of a wall's tile apart from it. Judged with every surface of the room laid, the
    ones not being drawn by their stored alpha, so a wall's outline is the same whatever else is
    laid. A wall a person made is drawn as they made it."""
    if not config.wall_pieces_enabled():
        return {}
    order = sorted(room_scan.surfaces, key=render_key)
    plain = {s.id for s in order if s.kind == "wall" and not s.group}
    judged = {s.id for s in order if s.id in plain and s.id in outlines and s.source != "hand"}
    if not judged:
        return {}
    shell = plain | {s.id for s in order if s.kind == "floor"}
    return pieces.whole_as_seen([(s.id, outlines.get(s.id, s.alpha)) for s in order], judged, shell)


def corners(room_scan, shape, shift_mm: float = 0.0) -> dict[str, list[dict]]:
    """Where two arms of the same worktop meet, per worktop (`countertop.corners_of`)."""
    arms: dict[str, list] = {}
    for s in room_scan.surfaces:
        top_id = countertop.top_id_of(s.id) if s.kind == "counter_edge" else None
        if top_id and countertop.has_geometry(s):
            arms.setdefault(top_id, []).append(s)
    out: dict[str, list[dict]] = {}
    for top_id, group in arms.items():
        top = next((s for s in room_scan.surfaces if s.id == top_id), None)
        found = countertop.corners_of(top.alpha >= 0.5 if top is not None else None, group, shape, shift_mm)
        if found:
            out[top_id] = found
    return out


def covered(label_map: np.ndarray | None, shape) -> np.ndarray | None:
    """Pixels the scan calls objects: where a surface still covers them, the user tiled over
    the object ("add"), and its lighting must come from the surface around it."""
    if label_map is None or label_map.shape != tuple(shape):
        return None
    return label_map == labels.OBJECT


def band_alpha(surf: scan.ScanSurface, thickness_mm: float, photo: np.ndarray,
                label_map: np.ndarray | None, geo: depth.RoomGeometry | None = None,
                overhang_mm: float = DEFAULT_OVERHANG_MM,
                profile: str = DEFAULT_EDGE_PROFILE) -> np.ndarray | None:
    """A countertop's front face for a slab of this thickness (`countertop.build_slab`).

    The thickness is the product's, not the room's, so the band is computed when
    the room is composed: the scan keeps the geometry of the seam (the top's
    plane, the face's plane, the gravity and the arm's columns) and the band
    follows from it. With the room's points (`geo`) only what stands in front of
    the face cuts it.

    None for the scans made before the geometry was kept: they keep the band
    they were made with.
    """
    slab = countertop.build_slab(surf, countertop.SlabSpec(thickness_mm, overhang_mm, profile),
                                 photo, geo, label_map)
    return None if slab is None else slab["band"]


@dataclass
class HandFace:
    """A front face of a countertop drawn by hand: what the slab is built from
    (the same geometry a scanned face keeps), and the plane its texture lies on."""

    id: str
    edge: dict
    plane: geometry.Plane
    offset_mm: tuple[float, float]
    kind: str = "counter_edge"
    alpha: np.ndarray | None = None


def hand_faces(room: Room, img: np.ndarray, mask: np.ndarray, top_plane: geometry.Plane,
                thickness_mm: float, f: float) -> list[HandFace]:
    """The slab's faces below a countertop the customer drew by hand.

    The selection's front edge (its lowest row per column) is split into
    straight runs - one per arm of an L - and each run gives a vertical face
    plane: the boundary is back-projected onto the top's plane (which is well
    conditioned) and a vertical plane is fitted through it. The depth is no
    help here: a face seen edge-on scatters over centimetres.

    Each face carries the geometry a scanned face keeps (`ScanSurface.edge`), so
    the slab - its thickness, overhang and profile - is built the same way.
    """
    geo = geometry_cache.load_geometry(room.id)
    if geo is None:
        return []
    pts = geometry.sample_points(geo.points, geo.valid, geo.stride, mask, erode=False)
    if len(pts) < 30:
        return []
    fit = geometry.fit_plane(pts)
    if fit is None:
        return []
    top_normal, top_distance, _ = fit
    down = top_normal  # a worktop's plane is horizontal: its normal is the gravity
    cols, rows = slab_edge.front_boundary(mask)
    if not len(cols):
        return []
    rng = np.random.default_rng(0)
    runs = slab_edge.straight_runs(np.column_stack([cols, rows]).astype(np.float64), rng)
    h, w = img.shape[:2]
    cx, cy = w / 2, h / 2
    out = []
    for run in runs:
        run_cols = np.unique(run[:, 0].astype(int))
        if len(run_cols) < 30:
            continue
        face = slab_edge.face_from_boundary(run[:, 1].astype(np.float64), run_cols.astype(np.float64),
                                            top_normal, top_distance, f, cx, cy, down)
        if face is None:
            continue
        normal, distance = face
        band = slab_edge.band_alpha(top_normal, top_distance, normal, distance, run_cols,
                                    (h, w), f, cx, cy, down, thickness_mm)
        if not band.any():
            continue
        plane = geometry.plane_from_fit(img, band >= 0.5, "wall", f, normal, distance,
                                        down=down, min_edge_px=geometry.MIN_EDGE_QUAD_PX)
        if plane is None:
            continue
        edge = {"top_normal": [float(v) for v in top_normal], "top_distance": float(top_distance),
                "face_normal": [float(v) for v in normal], "face_distance": float(distance),
                "down": [float(v) for v in down], "focal_px": float(f),
                "col_ranges": slab_edge.column_ranges(run_cols)}
        # the face's grid starts on its own seam (the top's grid origin, a corner of
        # its quad, is not on this face: carried over, it landed kilometres away)
        A = np.array([top_normal, normal], np.float64)
        seam_point = np.linalg.lstsq(A, np.array([top_distance, distance]), rcond=None)[0]
        q = np.linalg.inv(plane.homography()) @ (geometry.intrinsics(f, w, h) @ seam_point)
        offset = (float(q[0] / q[2]), float(q[1] / q[2]))
        out.append(HandFace(f"hand-edge{len(out) + 1}", edge, plane, offset))
    return out


RENDER_ORDER = {"floor": 0, "wall": 1, "countertop": 2, "counter_edge": 2}


def parts(surf: scan.ScanSurface, alpha: np.ndarray, layer_marble: str) -> list[tuple[str, np.ndarray]]:
    """(marble id, alpha) to render for a surface: the whole surface with the layer's tile,
    or with split lines each part with its own tile (none: left out; not set, or a tile
    since deleted: the layer's)."""
    if not surf.splits:
        return [(layer_marble, alpha)]
    out = []
    for key, part in partition.part_alphas(alpha, surf.splits).items():
        marble_id = surf.parts.get(key, layer_marble)
        if marble_id is None:
            continue  # "no tile": the photo stays
        if marble_id != layer_marble:
            with session() as s:
                if s.get(Marble, marble_id) is None:
                    log.warning("compose: part %s of %s has a deleted tile; using the layer's", key, surf.id)
                    marble_id = layer_marble
        out.append((marble_id, part))
    return out


def render_key(surf) -> tuple[int, int]:
    """The order surfaces are drawn in: floor, walls, countertops; the faces of a clad
    object after the plain walls (the wall behind the object must not cover it)."""
    return RENDER_ORDER[surf.kind], 1 if getattr(surf, "group", None) else 0


# The surface map (`surface_map`): the long side it is made at, and a surface's value in it: its
# place in the scan's list + 1, times this (the values a step apart, so a reader a count or two
# off still reads the right surface). A surface past the last value (the 32nd) is not in it.
MAP_LONG_SIDE = 900
MAP_STEP = 8


def surface_map(room_scan, photo: np.ndarray, lines: np.ndarray | None, wall_planes: dict,
                geo: depth.RoomGeometry | None) -> np.ndarray:
    """Which of the scan's surfaces is seen at each pixel when every surface is laid, as the
    room view draws them: uint8, the photo shrunk to `MAP_LONG_SIDE`, 0 where there is none.
    The plain walls and the floor by `drawn_room`'s outlines (straightened, their corners'
    seams), every other surface by its stored alpha; a later surface in the drawing order
    covers an earlier one. The browser lights a surface up with this (`useSurfaceMap`): with
    the scan's raw masks the line around a wall was not the edge of its tile."""
    h, w = photo.shape[:2]
    return seen_places(room_scan, photo, lines, wall_planes, geo, min(1.0, MAP_LONG_SIDE / max(h, w)), MAP_STEP)


def seen_places(room_scan, photo: np.ndarray, lines: np.ndarray | None, wall_planes: dict,
                geo: depth.RoomGeometry | None, k: float = 1.0, step: int = 1) -> np.ndarray:
    """Per pixel the surface seen there with every surface laid, as the room view draws them:
    its place in the scan's list + 1, times `step` (uint8; 0 for none; a surface whose value
    would pass 255 is left out), on the photo scaled by `k` (at most 1). `surface_map` is this
    shrunk for the browser; `label_check` takes it at full size."""
    order = sorted(room_scan.surfaces, key=render_key)
    outlines = drawn_room(room_scan, order, photo, lines, wall_planes, geo).outlines
    h, w = photo.shape[:2]
    size = (max(1, round(w * k)), max(1, round(h * k)))
    place = {x.id: i + 1 for i, x in enumerate(room_scan.surfaces)}
    out = np.zeros((size[1], size[0]), np.uint8)
    for surf in order:
        value = place[surf.id] * step
        if value > 255:
            continue
        alpha = outlines.get(surf.id, surf.alpha)
        if k < 1:
            alpha = cv2.resize(alpha, size, interpolation=cv2.INTER_AREA)
        out[alpha >= 0.5] = value
    return out
