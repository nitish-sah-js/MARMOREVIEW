"""A worktop rendered as a slab: its top, its front faces and the light on them.

The slab is the product's (its thickness, its overhang, its edge profile), so it
is built when the room is composed, from the geometry the scan kept for each
front face (`ScanSurface.edge`: the top's plane, the face's plane, the gravity,
the arm's columns, the focal they were fitted with). Every caller that draws a
worktop - the room's compose, the reference images, the diagnostics - goes
through `render_worktop`, so they cannot drift apart.

What the slab model decides (`slab_edge.slab_face`):
- the face is the product's thickness below the seam - not capped by the
  photo's own edge: the cabinet behind it is covered; only what stands **in
  front** of the face (a stool, a bucket: by its depth) cuts it;
- an overhang beyond `config.EDGE_REFERENCE_OVERHANG_MM` moves the front out,
  and the top's own surface fills the strip in front of the photo's edge;
- the profile (square, eased, bevel, half or full bullnose) is the light on the
  turning surface, and the full bullnose's curved underside.

The face is not straightened afterwards: it is a geometric line already, and
straightening snaps it back onto the photo's old edge (which is what capped a
thicker slab and hid a deeper overhang).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

import cv2
import numpy as np

from . import config, coverage, slab_edge, straighten
from .labels import OBJECT
from .render import apply_edge_lighting, edge_light_params

# a front face's id: its top's id and "-edge", "-edge2", ...
_EDGE_ID = re.compile(r"^(.*)-edge\d*$")
# what a face's geometry must hold for the slab to be built from it
EDGE_KEYS = ("top_normal", "top_distance", "face_normal", "face_distance", "down", "focal_px",
             "col_ranges")


def top_id_of(surface_id: str) -> str | None:
    """The worktop a front face belongs to (None for a surface that is no face)."""
    m = _EDGE_ID.match(surface_id)
    return m.group(1) if m else None


@dataclass
class SlabSpec:
    """The slab: the product's (or the room preview's) thickness, overhang and profile."""

    thickness_mm: float = 20.0
    overhang_mm: float = 20.0
    profile: str = "square"

    @property
    def shift_mm(self) -> float:
        """How far the front moves out beyond the photo's own edge."""
        return max(0.0, float(self.overhang_mm) - config.EDGE_REFERENCE_OVERHANG_MM)


def has_geometry(surf) -> bool:
    g = getattr(surf, "edge", None)
    return bool(g) and all(k in g for k in EDGE_KEYS) and bool(g.get("col_ranges"))


def occlusion(shape, geo, face_normal, face_distance: float,
              label_map: np.ndarray | None) -> np.ndarray:
    """The pixels standing in front of a face (0..1, with the object cut's margin).

    A point more than max(EDGE_OCCLUDER_MM, EDGE_OCCLUDER_FRAC x its distance)
    in front of the face's plane is in front of the slab: it keeps its pixels.
    The cabinet behind the slab, the photo's own (thicker) edge and the old
    front are behind it and are covered. An object pixel the depth knows
    nothing about errs towards the object.
    """
    h, w = shape
    n = np.asarray(face_normal, np.float64)
    pts = geo.points.astype(np.float64)
    with np.errstate(invalid="ignore", over="ignore"):
        sd = pts @ n - float(face_distance)  # < 0 in front of the face (n points into it)
        dist = np.linalg.norm(pts, axis=-1)
    ok = geo.valid & np.isfinite(sd) & np.isfinite(dist)
    margin = np.maximum(config.EDGE_OCCLUDER_MM, config.EDGE_OCCLUDER_FRAC * np.where(ok, dist, 0.0))
    score = np.where(ok, sd + margin, 0.0).astype(np.float32)
    sampler = coverage._GridSampler(geo, (h, w))
    num = sampler(score)
    den = sampler(ok.astype(np.float32))
    known = den > 0.5
    cut = known & (num / np.maximum(den, 1e-6) < 0)
    if label_map is not None and label_map.shape == (h, w):
        cut |= ~known & (label_map == OBJECT)
    cut = cut.astype(np.float32)
    if not cut.any():
        return cut
    k = 2 * coverage.SAFETY_PX + 1
    core = cv2.dilate(cut, np.ones((k, k), np.uint8))
    return np.maximum(core, cv2.GaussianBlur(core, (3, 3), coverage.EDGE_SIGMA))


def build_slab(face, spec: SlabSpec, photo: np.ndarray, geo=None,
               label_map: np.ndarray | None = None) -> dict | None:
    """One front face as the product's slab (`slab_edge.slab_face`), with what
    stands in front of it cut out. None for a face without its geometry (a scan
    from before it was kept): it keeps the band it was scanned with."""
    if not has_geometry(face):
        return None
    g = face.edge
    h, w = photo.shape[:2]
    cols = slab_edge.columns_from_ranges(g["col_ranges"])
    shift = spec.shift_mm
    res = slab_edge.slab_face(np.array(g["top_normal"], np.float64), float(g["top_distance"]),
                              np.array(g["face_normal"], np.float64), float(g["face_distance"]),
                              cols, (h, w), float(g["focal_px"]), w / 2, h / 2,
                              np.array(g["down"], np.float64), float(spec.thickness_mm),
                              shift, spec.profile, config.EDGE_BAND_TONE)
    if res is None or not res["band"].any():
        return None
    if geo is not None:
        cut = occlusion((h, w), geo, g["face_normal"], float(g["face_distance"]) - shift, label_map)
    elif label_map is not None:
        # without the room's points: the objects keep their pixels (the scan's own band)
        cut = coverage.object_alpha(photo, label_map, {OBJECT})
    else:
        cut = np.zeros((h, w), np.float32)
    keep = (1.0 - cut).astype(np.float32)
    res["band"] = (res["band"] * keep).astype(np.float32)
    res["ext"] = (res["ext"] * keep).astype(np.float32)
    return res


def _at_the_end(ranges, x: float, slack: float = 40.0) -> bool:
    """Whether an image column is at one of the ends of a run of columns.

    Two arms of a worktop meet where one of them ends: the corner is at the end
    of the first arm and at the start (or the end) of the second. The slack
    covers the faces' planes being fitted a few pixels off.
    """
    if not len(ranges):
        return False
    for lo, hi in ranges:
        if min(abs(x - lo), abs(x - hi)) <= slack:
            return True
    return False


def corners_of(top_alpha: np.ndarray | None, faces: list, shape, shift_mm: float = 0.0) -> list[dict]:
    """Where two arms of the same worktop meet.

    An inside corner (the material wraps around it) gets a dark crease, an
    outside corner a lit one. The two faces' planes and the top's meet in one
    point; it is only a corner if it falls on the arms themselves. With an
    overhang the faces are where the slab's front is, so the corner moves with them.
    """
    h, w = shape
    cx, cy = w / 2, h / 2
    faces = [f for f in faces if has_geometry(f)]
    out = []
    for i in range(len(faces)):
        for j in range(i + 1, len(faces)):
            a, b = faces[i].edge, faces[j].edge
            corner = slab_edge.corner_between(
                (a["face_normal"], float(a["face_distance"]) - shift_mm),
                (b["face_normal"], float(b["face_distance"]) - shift_mm),
                a["top_normal"], a["top_distance"], a["focal_px"], cx, cy, top_alpha)
            if corner is None:
                continue
            x = corner["point"][0]
            # it must fall at the end of both arms, or the faces do not meet
            if not all(_at_the_end(g.get("col_ranges") or [], x) for g in (a, b)):
                continue
            out.append(corner)
    return out


# draw(out, surface, alpha, shading gain, covered) -> out: the caller's own
# texture, finish and lighting for a surface.
Draw = Callable[[np.ndarray, object, np.ndarray, float, np.ndarray | None], np.ndarray]


def render_worktop(out: np.ndarray, photo: np.ndarray, top, faces: list, spec: SlabSpec,
                   draw: Draw, *, render_top: bool = True, label_map: np.ndarray | None = None,
                   geo=None, lines: np.ndarray | None = None, tiled: np.ndarray | None = None,
                   covered: np.ndarray | None = None,
                   not_this: Callable[[str], np.ndarray | None] | None = None,
                   straighten_top: bool = True) -> np.ndarray:
    """Draw a worktop: its top (when `render_top`) and its front faces, as a slab.

    `top` is the worktop's scanned top (None if the scan has none); `faces` its
    front faces. `tiled` (updated in place) is where surfaces are already laid:
    the slab's shadow never falls on them. `covered`: the pixels whose lighting
    comes from the surface around them (the scan's objects). `not_this(kind)`:
    the pixels a straightened outline may not grow into. `straighten_top`: False
    when the top's alpha is already the outline to draw (the manual editor's).
    """
    shape = photo.shape[:2]
    if tiled is None:
        tiled = np.zeros(shape, bool)
    slabs = [(face, build_slab(face, spec, photo, geo, label_map)) for face in faces]
    ext = None
    for _, s in slabs:
        if s is not None and s["ext"].any():
            ext = s["ext"] if ext is None else np.maximum(ext, s["ext"])

    if top is not None and render_top:
        alpha = top.alpha
        if straighten_top:
            alpha = straighten.straighten_alpha(alpha, photo, lines,
                                                not_this(top.kind) if not_this else None)
            # Where a face continues the top, the top reaches the seam: the
            # straightening keeps an edge a pixel inside the photo's line, and
            # that pixel of the photo would show as a dark line between the two.
            for _, s in slabs:
                if s is not None:
                    alpha = np.where(s["seam"], np.maximum(alpha, top.alpha), alpha)
        cov = covered
        if ext is not None:
            # the overhang's strip: the top's own surface in front of the photo's
            # edge, lit from the top around it (it shows the old face in the photo)
            alpha = np.maximum(alpha, ext)
            strip = ext >= 0.5
            cov = strip if covered is None else (covered | strip)
        out = draw(out, top, alpha, 1.0, cov)
        tiled |= alpha >= 0.5

    lit = config.slab_edge_enabled()
    corners = corners_of(top.alpha >= 0.5 if top is not None else None,
                         [f for f, s in slabs if s is not None], shape, spec.shift_mm) if lit else []
    _, gain = edge_light_params("counter_edge", top.alpha if top is not None else None)
    for face, s in slabs:
        if s is None:
            # a face without its geometry keeps the band it was scanned with
            alpha = straighten.straighten_alpha(face.alpha, photo, lines,
                                                not_this(face.kind) if not_this else None)
            scale = tone = None
        else:
            alpha, scale, tone = s["band"], s["scale"], s["tone"]
        if not alpha.any():
            continue
        out = draw(out, face, alpha, gain, covered)
        out = apply_edge_lighting(out, face, alpha, tiled, corners=corners,
                                  overhang_mm=spec.overhang_mm, profile=spec.profile,
                                  mm_per_px=scale, tone=tone)
        tiled |= alpha >= 0.5
    return out
