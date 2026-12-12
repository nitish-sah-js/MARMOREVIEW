"""A room has one scale, and the customer's measurement sets it.

The depth model gives a room in millimetres, but a photo's metric scale is an estimate
(off by 15-30 % as a rule, by more on a close-up). The customer knows the real size:
"Width of yellow area" in Fix a surface, or a measured line. That used to be a number
of its own per surface, while part of the room was drawn from the model's scale: a wall
ignored it (the room's frame, `level.py`), a countertop's slab face and thickness too,
the floor and a countertop's top took it. A wall the customer measured kept its tiles'
size, and a floor they measured got tiles of another size than the walls'.

Now: `Room.scale` = real millimetres per millimetre of the depth model, 1 until the
customer measures. A measurement on any surface sets it (`measure`: what the model
takes the yellow area's width for; the scale is what was typed over that), and the room
is drawn with it - every surface, in one place (`scaled_scan` and `scaled_frames` in
`api.compose.compose`; the editor's preview likewise).

What stays in the **model's** millimetres: the depth points, the scan's planes
(`scan.json`), a slab's seam geometry (`ScanSurface.edge`) and every fit made on them.
Their thresholds were tuned on the model's own output (a floor 0.5-3 m below the
camera, the noise band of a face), so nothing is fitted on scaled points. What is in
**real** millimetres: the product (tile size, slab thickness, overhang) and what the
customer reads and types. The two meet only here.

A room without depth points has nothing to measure against: its scale stays 1 and a
typed width is the surface's own, as before.
"""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from . import level
from .depth import RoomGeometry
from .geometry import Plane, fit_plane, intrinsics, sample_points

MIN_SCALE, MAX_SCALE = 0.2, 5.0  # farther from the photo than this, a typed width is a slip of the hand
SAME = 0.005  # a scale this close to the room's is the room's
OFF = 0.05  # a hand-made surface's stored width this far from the room's measure is not in the room's scale
MIN_POINTS = 50
MIN_INLIERS = 0.5  # of the surface's points on its fitted plane: else the room cannot measure it
MIN_INCIDENCE = 0.05  # sine of the angle (3 deg) a quad corner's ray must make with the plane


def surface_plane(kind: str, mask: np.ndarray, geo: RoomGeometry, down: np.ndarray | None = None,
                  floor=None) -> tuple[np.ndarray, float] | None:
    """The plane the room's points give a surface under `mask`: (normal, distance) in the
    model's millimetres, None when they do not lie on one plane.

    A wall's is the plane the room view draws it on (`level.wall_planes`: held upright
    by the room's gravity `down`), so what is measured is what is drawn. The floor's is
    the room's one floor (`floor`: the plane the walls stand on, fitted to the scan's
    floor): a floor drawn by hand takes in what stands on it (on a real room 49 % of
    its points were on one plane, and the room could not measure its own floor)."""
    if not mask.any():
        return None
    if kind == "floor" and floor is not None:
        return np.asarray(floor.normal, np.float64), float(floor.distance)
    if kind == "wall":
        probe = SimpleNamespace(id="probe", kind="wall", group=None, alpha=mask.astype(np.float32))
        fit = level.wall_planes([probe], geo, down).get("probe")
        return None if fit is None else (np.asarray(fit.normal, np.float64), float(fit.distance))
    pts = sample_points(geo.points, geo.valid, geo.stride, mask)
    fit = fit_plane(pts) if len(pts) >= MIN_POINTS else None
    if fit is None or fit[2] < MIN_INLIERS:
        return None
    return np.asarray(fit[0], np.float64), float(fit[1])


def quad_width(quad, normal: np.ndarray, distance: float, focal_px: float, shape) -> float | None:
    """The width (mm) of a quad's rectangle on a plane: the length of its top and its
    bottom edge there (tl-tr, bl-br; their mean - on the plane the quad was made for
    they are equal). None if a corner's ray does not meet the plane in front of the camera,
    or only grazes it."""
    h, w = shape[:2]
    rays = (np.linalg.inv(intrinsics(focal_px, w, h)) @ np.column_stack([np.asarray(quad, np.float64).reshape(4, 2),
                                                                         np.ones(4)]).T).T
    along = rays @ np.asarray(normal, np.float64)
    if (along <= MIN_INCIDENCE * np.linalg.norm(rays, axis=1)).any():
        return None  # a corner seen along the plane: its place on it is anybody's guess
    tl, tr, br, bl = rays * (float(distance) / along)[:, None]
    width = 0.5 * (float(np.linalg.norm(tr - tl)) + float(np.linalg.norm(br - bl)))
    return width if np.isfinite(width) and width > 1.0 else None


def measure(kind: str, mask: np.ndarray, quad, geo: RoomGeometry | None,
            down: np.ndarray | None = None, floor=None) -> float | None:
    """What the depth model takes the yellow area's width for (its own millimetres);
    None when the room cannot measure it (no points, or not one plane under the mask)."""
    if geo is None:
        return None
    fit = surface_plane(kind, mask, geo, down, floor)
    if fit is None:
        return None
    return quad_width(quad, fit[0], fit[1], geo.focal_px, mask.shape)


def resized(plane: Plane, width_mm: float) -> Plane:
    """The plane with another width, its height in proportion."""
    return replace(plane, width_mm=float(width_mm), height_mm=plane.height_mm * float(width_mm) / plane.width_mm)


def scaled_plane(plane: Plane, k: float) -> Plane:
    return plane if k == 1.0 else replace(plane, width_mm=plane.width_mm * k, height_mm=plane.height_mm * k)


def scaled_surface(surf, k: float):
    """A surface (a `ScanSurface`, or anything shaped like one) in the room's scale: its
    plane, its grid origin and its seam geometry in real millimetres. The alpha is shared."""
    if k == 1.0:
        return surf
    edge = getattr(surf, "edge", None)
    if edge:
        edge = {**edge, **{key: float(edge[key]) * k for key in ("top_distance", "face_distance") if key in edge}}
    return replace(surf, plane=scaled_plane(surf.plane, k),
                   offset_mm=(surf.offset_mm[0] * k, surf.offset_mm[1] * k), edge=edge)


def scaled_scan(room_scan, k: float):
    """The scan as the room is drawn: every surface in real millimetres (`k`: the room's
    scale). The scan itself for a room nobody measured."""
    if k == 1.0:
        return room_scan
    return replace(room_scan, surfaces=[scaled_surface(s, k) for s in room_scan.surfaces])


def scaled_frames(frames: dict, k: float) -> dict:
    """The walls' frames (`level.wall_frames`: {id: (plane, grid origin)}) in real millimetres."""
    if k == 1.0:
        return frames
    return {sid: (scaled_plane(plane, k), (origin[0] * k, origin[1] * k)) for sid, (plane, origin) in frames.items()}


def scaled_geometry(geo: RoomGeometry | None, k: float) -> RoomGeometry | None:
    """The room's points in real millimetres - for what is compared with a slab in real
    millimetres (what stands in front of its face), never for a fit."""
    if geo is None or k == 1.0:
        return geo
    return RoomGeometry((geo.points * np.float32(k)).astype(np.float32), geo.valid, geo.stride, geo.focal_px)
