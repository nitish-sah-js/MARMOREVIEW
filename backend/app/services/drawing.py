"""What the room view and the editor's preview draw with.

The order surfaces are drawn in, the parts of a split surface, the pixels a surface
may not tile, a worktop's corners and band, and the front faces of a countertop drawn
by hand. `POST /api/rooms/{id}/compose` and `POST /api/render` both use them, so the
two cannot drift apart.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from .. import storage
from ..models import Marble, Room, session
from ..pipeline import (band, countertop, coverage, depth, geometry, labels, partition, scan, slab_edge,
                        straighten)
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
