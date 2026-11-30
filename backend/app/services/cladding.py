"""An object the customer clads: a box or a pillar tiled on every side.

`clad_faces` gives each planar face of the selected object its plane and its grid
(`pipeline/faces.py` finds the faces), `save_clad` saves them as one group, and
`group_light` lights the group as one object against the wall it stands on.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from fastapi import HTTPException

from .. import schemas
from ..models import Room
from ..pipeline import depth, faces, geometry, layout, level, scan, straighten
from ..pipeline.render import SRGB_GAMMA
from . import drawing, geometry_cache


def group_light(room_scan: scan.RoomScan, covered: np.ndarray | None,
                 shading: np.ndarray | None) -> dict[str, tuple[np.ndarray, float]]:
    """Per clad object, how its faces are lit: (the pixels their light is measured
    against, a gain on it).

    The reference is the object's largest face (drawn at its own middle brightness,
    like any wall), so the other faces keep their light relative to it (a side in shade
    stays darker than the front; measured against all the faces together, a front
    between a dark side and a bright top was drawn 1.4 x too bright). The gain sets the object
    against the wall it stands on (the plain wall most of its outline borders): as much
    brighter or darker than that wall as the room's light makes it - but by
    `GROUP_GAIN` at most, because every wall is drawn at its own middle brightness, and
    an object in the window's light before a wall in the shade (2.5 x its light, seen
    on a real room) would be bleached. Without the room's light map, or a wall beside
    it: no gain."""
    union: dict[str, np.ndarray] = {}
    largest: dict[str, np.ndarray] = {}
    for x in room_scan.surfaces:
        if x.group:
            on = x.alpha >= 0.5
            union[x.group] = union[x.group] | on if x.group in union else on
            if x.group not in largest or on.sum() > largest[x.group].sum():
                largest[x.group] = on
    walls = [(x, x.alpha >= 0.5) for x in room_scan.surfaces if x.kind == "wall" and not x.group]
    out = {}
    k = np.ones((2 * GROUP_WALL_PX + 1,) * 2, np.uint8)
    for group, on in union.items():
        ref = largest[group] if largest[group].any() else on
        out[group] = (ref, 1.0)
        if shading is None or shading.shape != on.shape:
            continue
        rim = cv2.dilate(on.astype(np.uint8), k).astype(bool) & ~on
        best, best_n = None, 0
        for _, wall_on in walls:
            n = int((rim & wall_on).sum())
            if n > best_n:
                best, best_n = wall_on, n
        if best is None or best_n < GROUP_WALL_MIN_PX:
            continue
        wall = best & ~covered if covered is not None and (best & ~covered).any() else best  # as the wall's own light is read
        ratio = float(np.median(shading[ref])) / max(float(np.median(shading[wall])), 1e-4)
        lo, hi = GROUP_GAIN
        out[group] = (ref, float(np.clip(ratio, lo, hi) ** (1.0 / SRGB_GAMMA)))
    return out


GROUP_WALL_PX = 12  # how far around a clad object the wall behind it is looked for
GROUP_WALL_MIN_PX = 200  # ... and how much of that wall must be there
GROUP_GAIN = (0.7, 1.3)  # how much darker / brighter (linear light) than that wall an object is drawn
GAP_FRAC, MIN_GAP_PX = 0.008, 4  # the gap closed between an object and a wall: this far from each


@dataclass
class Clad:
    sel: np.ndarray  # the object's alpha, straightened once
    faces: list  # (faces.Face, its quad (geometry.Plane), its grid origin (u, v) mm)


def face_plane(img: np.ndarray, mask: np.ndarray, normal, distance: float, f: float,
                down: np.ndarray | None, grid_dir: np.ndarray | None) -> geometry.Plane | None:
    """The quad of one face of a clad object, or None if /api/render would not accept it."""
    top = faces.is_level(normal, down)
    if top and grid_dir is None:  # any horizontal direction on the top places a grid
        grid_dir = np.cross(np.asarray(normal, np.float64), [1.0, 0.0, 0.0])
    plane = geometry.plane_from_fit(img, mask, "countertop" if top else "wall", f, np.asarray(normal), distance,
                                    down=None if top else down, grid_dir=grid_dir if top else None,
                                    min_edge_px=geometry.MIN_EDGE_QUAD_PX, plausible=False)
    if plane is None:
        return None
    h, w = mask.shape
    q = plane.quad
    on_screen = (q >= 0).all() and (q[:, 0] <= w).all() and (q[:, 1] <= h).all()
    return plane if on_screen and geometry.quad_is_valid(q, geometry.MIN_EDGE_QUAD_PX) else None


def plane_point(plane: geometry.Plane, uv: tuple[float, float], normal: np.ndarray, distance: float,
                 K: np.ndarray) -> np.ndarray:
    """The point in space (camera frame, mm) at the plane coordinates `uv` of a face."""
    px = plane.homography() @ np.array([uv[0], uv[1], 1.0])
    ray = np.linalg.inv(K) @ (px / px[2])
    return ray * (distance / float(normal @ ray))


def clad_faces(room: Room, img: np.ndarray, mask: np.ndarray, geo: depth.RoomGeometry) -> Clad | None:
    """The faces of the object the customer selected, each with its quad and its grid
    origin; None when the selection is one plane (the caller saves it as one surface).

    The tile grid of a vertical face starts on its corner with another vertical face
    (else its own left edge) and on the floor line (else its seam with the top, else
    its own bottom), so the joints turn the corner and line up with the room's walls;
    a step (parallel to the front, set back) continues the front's grid; a top's starts
    on its corner with the faces below it."""
    f = geo.focal_px
    h, w = mask.shape
    K = geometry.intrinsics(f, w, h)
    sel = straighten.straighten_alpha(cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 0.8), img,
                                      drawing.photo_lines(room.image))
    down, floor = geometry_cache.room_down(room.id, geo)
    lines = drawing.photo_lines(room.image)
    found = faces.split_faces(sel, geo, down,
                              usable=lambda n, d, m: face_plane(img, m, n, d, f, down, None) is not None,
                              image_bgr=img, lines=lines)
    if not found:
        return None
    sp = [layout.ScanPlane(f"face-{k}", "wall", x.normal, x.distance, x.alpha >= 0.5) for k, x in enumerate(found)]
    front = next((k for k, x in enumerate(found) if x.role == "front"), None)
    planes = []
    for x in found:
        grid_dir = found[front].normal if (x.role == "top" and front is not None) else None
        plane = face_plane(img, x.alpha >= 0.5, x.normal, x.distance, f, down, grid_dir)
        if plane is None:
            return None  # usable a moment ago: never expected; save one surface instead
        planes.append(plane)
    out = [None] * len(found)
    origin: dict[int, np.ndarray] = {}  # a vertical face's grid origin as a point in space
    # the front first: a step (a face parallel to it, set back) continues its grid
    for k, x in sorted(enumerate(found), key=lambda kx: kx[1].role != "front"):
        plane = planes[k]
        uv = scan._mask_coords(plane, x.alpha >= 0.5)
        if x.role == "step" and front in origin:
            # the front's origin carried straight back (or forward) onto the step's plane:
            # the joints of the two run on, as on one wall
            X = origin[front] + (x.distance - float(x.normal @ origin[front])) * x.normal
            u, v = scan._plane_coords(plane, X, K)
        elif x.role == "top":
            sides = sorted((j for j in x.convex_with if found[j].role != "top"), key=lambda j: j != front)
            if len(sides) >= 2:
                u, v = scan._plane_coords(plane, scan._meet(sp[k], sp[sides[0]], sp[sides[1]]), K)
            elif sides:
                u, v = scan._plane_coords(plane, scan._meet(sp[k], sp[sides[0]]), K)
            else:
                u, v = uv[:, 0].min(), uv[:, 1].min()
        else:
            other = next((j for j in sorted(x.convex_with) if found[j].role != "top"), None)
            u = (scan._plane_coords(plane, scan._meet(sp[k], sp[other]), K)[0] if other is not None
                 else uv[:, 0].min())
            top = next((j for j in sorted(x.convex_with) if found[j].role == "top"), None)
            if floor is not None:
                v = scan._plane_coords(plane, scan._meet(sp[k], floor), K)[1]
            elif top is not None:
                v = scan._plane_coords(plane, scan._meet(sp[k], sp[top]), K)[1]
            else:
                v = uv[:, 1].max()
        if x.role != "top":
            origin[k] = plane_point(plane, (float(u), float(v)), x.normal, x.distance, K)
        out[k] = (x, plane, (float(u), float(v)))
    return Clad(sel, out)


def close_gaps(surfaces: list, sel: np.ndarray) -> None:
    """Give the walls and the floor the hairline left between them and a clad object.

    The object's selection and the wall's own outline are drawn separately, and a few
    pixels of the photo stay between them (the object's dark edge): tiled on both
    sides, that strip shows as a dirty line around the object. The wall goes on behind
    the object, so the strip is the wall's - up to `GAP_FRAC` of the photo from each,
    and only where no surface is."""
    h, w = sel.shape
    r = max(MIN_GAP_PX, round(GAP_FRAC * min(h, w)))
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    obj = sel >= 0.5
    near_obj = cv2.dilate(obj.astype(np.uint8), disk).astype(bool)
    claimed = obj.copy()
    for s in surfaces:
        claimed |= s.alpha >= 0.5
    for s in surfaces:
        if s.kind not in ("floor", "wall") or s.group:
            continue
        on = s.alpha >= 0.5
        if not (on & near_obj).any():
            continue
        closed = cv2.morphologyEx((on | obj).astype(np.uint8), cv2.MORPH_CLOSE, disk).astype(bool)
        gap = closed & ~claimed & near_obj & cv2.dilate(on.astype(np.uint8), disk).astype(bool)
        if not gap.any():
            continue
        edge = obj & ~cv2.erode(obj.astype(np.uint8), np.ones((2 * level.UNDERLAP_PX + 1,) * 2, np.uint8)).astype(bool)
        filled = cv2.GaussianBlur((on | gap | (edge & cv2.dilate(gap.astype(np.uint8), np.ones((5, 5), np.uint8))
                                               .astype(bool))).astype(np.float32), (0, 0), 0.8)
        s.alpha = np.where(cv2.dilate(gap.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool),
                           np.maximum(s.alpha, filled), s.alpha).astype(np.float32)
        claimed |= gap


def save_clad(room_scan: scan.RoomScan, body: schemas.ScanSurfaceIn, clad: Clad) -> tuple[str, str | None]:
    """Put a clad object's faces into the scan (under its lock): (group id, the replaced
    surface's id or None). Replacing a face of a box replaces the whole box."""
    surfaces = room_scan.surfaces
    group, replaced = None, None
    if body.replaces is not None:
        old = next((s for s in surfaces if s.id == body.replaces and s.kind == "wall"), None)
        if old is None:
            raise HTTPException(400, f"there is no wall {body.replaces} to replace")
        replaced = old.id
        group = old.group
        gone = {s.id for s in surfaces if s.id == old.id or (old.group and s.group == old.group)}
        surfaces[:] = [s for s in surfaces if s.id not in gone]
    if group is None:
        groups = {s.group for s in surfaces if s.group}
        n = 1
        while f"box-{n}" in groups:
            n += 1
        group = f"box-{n}"
    box_label = "Box " + group.split("-", 1)[1]
    # The object stands in front of them. They stop a little *under* its edge, not on
    # it: the faces are drawn over them, and where two soft edges only met, a quarter
    # of the photo showed through as a faint line around the object.
    inner = cv2.erode((clad.sel >= 0.5).astype(np.uint8), np.ones((2 * level.UNDERLAP_PX + 1,) * 2, np.uint8))
    behind = 1.0 - cv2.GaussianBlur(inner.astype(np.float32), (0, 0), 0.8)
    for s in surfaces:
        if s.kind in ("floor", "wall"):
            s.alpha = (s.alpha * behind).astype(np.float32)
    close_gaps(surfaces, clad.sel)
    taken = {s.id for s in surfaces}
    seen: dict[str, int] = {}
    n = 1
    for face, plane, offset in clad.faces:
        while f"wall-{n}" in taken:
            n += 1
        taken.add(f"wall-{n}")
        seen[face.role] = seen.get(face.role, 0) + 1
        label = f"{box_label} {face.role}" + ("" if seen[face.role] == 1 else f" {seen[face.role]}")
        surfaces.append(scan.ScanSurface(f"wall-{n}", "wall", label, plane, offset, face.alpha,
                                         source="hand", group=group))
    surfaces.sort(key=drawing.render_key)  # stable: keeps the scan's order per kind
    return group, replaced
