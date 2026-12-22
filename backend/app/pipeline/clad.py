"""The pure core of cladding: an object tiled on every side (a box, a pillar).

`clad_faces` straightens the selected object and finds its planar faces
(`faces.split_faces`); `lay_faces` gives each face its quad and its tile grid;
`add_clad` puts the faces into a list of surfaces as one group and gives the walls and
the floor the hairline left around the object (`close_gaps`). Arrays in, arrays out:
no request, no room record. The save path of the editor (`services/cladding.py`) and
the scan itself both clad through here.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from . import depth, faces, geometry, layout, level, scan, straighten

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


def lay_faces(img: np.ndarray, sel: np.ndarray, found: list[faces.Face], focal_px: float,
              down: np.ndarray | None, floor: layout.ScanPlane | None) -> Clad | None:
    """The faces found on an object, each with its quad and its grid origin; None when a
    face has no quad that can be drawn. Works for one face too.

    The tile grid of a vertical face starts on its corner with another vertical face
    (else its own left edge) and on the floor line (else its seam with the top, else
    its own bottom), so the joints turn the corner and line up with the room's walls;
    a step (parallel to the front, set back) continues the front's grid; a top's starts
    on its corner with the faces below it."""
    f = focal_px
    h, w = sel.shape
    K = geometry.intrinsics(f, w, h)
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


def selection(img: np.ndarray, mask: np.ndarray, lines: np.ndarray) -> np.ndarray:
    """The object's alpha as it is laid: its mask blurred a little, its straight-ish edges
    redrawn straight (`straighten.straighten_alpha`). Once per object: the faces partition it."""
    return straighten.straighten_alpha(cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 0.8), img, lines)


def clad_faces(img: np.ndarray, mask: np.ndarray, geo: depth.RoomGeometry, down: np.ndarray | None,
               floor: layout.ScanPlane | None, lines: np.ndarray) -> Clad | None:
    """The faces of the object the customer selected, each with its quad and its grid
    origin; None when the selection is one plane (the caller saves it as one surface).
    `down` and `floor` are the room's gravity and its refitted floor, `lines` the photo's
    straight edges (`straighten.photo_lines`)."""
    f = geo.focal_px
    sel = selection(img, mask, lines)
    found = faces.split_faces(sel, geo, down,
                              usable=lambda n, d, m: face_plane(img, m, n, d, f, down, None) is not None,
                              image_bgr=img, lines=lines)
    if not found:
        return None
    return lay_faces(img, sel, found, f, down, floor)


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


def reach_under(surfaces: list, clad: Clad, forbid: np.ndarray) -> None:
    """The walls and the floor reach `level.UNDERLAP_PX` under the edge of a box the scan made.

    `add_clad` lets a hand-made box cut the wall behind it only under its inner selection, so
    the wall keeps its own alpha under the box's edge. A scan-made box stands where no wall had
    alpha at all (the piece was bare), and its soft edge then leaves a line of photo beside the
    wall: both are under-covered there. So each plain wall and the floor takes the box's edge
    ring (the pixels a face covers, outside the selection eroded by `UNDERLAP_PX`) where it is
    within `UNDERLAP_PX` of its own tile. Never on a `forbid` pixel (the scan's objects), never
    where no face is. Call it on the surfaces that were there before the box (`add_clad` has
    added the faces)."""
    k = np.ones((2 * level.UNDERLAP_PX + 1,) * 2, np.uint8)
    covered = np.maximum.reduce([face.alpha for face, _, _ in clad.faces]) > 0
    inner = cv2.erode((clad.sel >= 0.5).astype(np.uint8), k).astype(bool)
    ring = covered & ~inner & ~forbid
    if not ring.any():
        return
    for s in surfaces:
        if s.kind not in ("floor", "wall") or s.group:
            continue
        near = cv2.dilate((s.alpha >= 0.5).astype(np.uint8), k).astype(bool)
        s.alpha = np.where(ring & near, np.maximum(s.alpha, 1.0), s.alpha).astype(np.float32)


def next_group(surfaces: list) -> str:
    """The first `box-N` no surface of the list is in."""
    groups = {s.group for s in surfaces if s.group}
    n = 1
    while f"box-{n}" in groups:
        n += 1
    return f"box-{n}"


def add_clad(surfaces: list, clad: Clad, group: str, source: str) -> None:
    """Put a clad object's faces into `surfaces` as the group `group` ("hand" or "scan"
    in `source`): the walls and the floor go a little under the object's edge, the
    hairline between them is closed, and each face is added as a wall of its own. The
    list is not sorted: that is the caller's (`drawing.render_key`)."""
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
                                         source=source, group=group))
