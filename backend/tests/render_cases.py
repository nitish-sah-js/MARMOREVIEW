"""The reference renders: the same scenes, through the real scan and render code.

The slab-edge work touches the render path (`render.py`) and the geometry that
feeds it (`layout.py`, `coverage.py`, `scan.py`). The only honest way to know
that a change did not alter the output is to compare it with the output from
before the change, pixel by pixel: a golden image compared by eye is not enough,
and a golden image compared by a hash breaks on every harmless difference
(an OpenCV version, a JPEG encoder).

So the cases here are rendered from the ray-cast scenes of `synthetic.py`, whose
geometry is known, with the ground-truth labels and points (no model, no GPU,
fully deterministic). Each case is written to `tests/reference/<name>.png` by
`scripts/freeze_reference.py` and compared with `tests/test_reference.py`.

The render mirrors what `main.compose` does: the scan, the render-time
straightening of each surface's outline, and the surfaces in the render order
(floor, walls, countertops), each with its own tile; a worktop is drawn with its
front faces as one slab (`countertop.render_worktop`, shared with the compose).
"""
from __future__ import annotations

import cv2
import numpy as np

from app.pipeline import countertop, labels, render, scan, straighten
from app.pipeline.texture import build_texture

from .synthetic import Scene, make_marble

# The render order of the surfaces (main._RENDER_ORDER).
RENDER_ORDER = {"floor": 0, "wall": 1, "countertop": 2, "counter_edge": 2}

# Each kind of surface gets its own tile: a floor tile, a wall tile and a
# continuous slab for the countertops (and their front edges).
TILES = {
    "floor": (600.0, 600.0, "straight", 3.0, "polished"),
    "wall": (400.0, 600.0, "straight", 2.0, "polished"),
    "countertop": (1200.0, 600.0, "continuous", 2.0, "polished"),
    "counter_edge": (1200.0, 600.0, "continuous", 2.0, "polished"),
}

# The scenes: the sample rooms of `scripts/make_scenes.py`, smaller so the
# reference images stay small. The geometry is the same kind of scene (a room
# with a side wall, a ceiling, furniture and a countertop).
CASES = {
    "bare": dict(),
    "living": dict(side_wall_x=-2200.0, ceiling_y=-1300.0,
                   obj=(-2100.0, -1300.0, 3200.0, 4400.0, 600.0),
                   rug=(-700.0, 700.0, 2200.0, 3200.0)),
    "kitchen": dict(yaw_deg=30, side_wall_x=-2000.0, ceiling_y=-1300.0,
                    counter=(-1500.0, 1500.0, 2600.0, 3200.0, 500.0),
                    obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0)),
    # an L-shaped worktop: a second arm coming towards the camera (each arm's top
    # tiled, a face per arm, the faces meeting at the corner)
    "l-kitchen": dict(yaw_deg=-20, side_wall_x=-2000.0,
                      counter=(-1500.0, 1500.0, 2600.0, 3200.0, 500.0),
                      counter2=(900.0, 1500.0, 1400.0, 2600.0, 500.0)),
    "portrait": dict(size=(600, 800), f=1250.0, pitch_deg=22, roll_deg=2, yaw_deg=-15,
                     side_wall_x=1800.0, wall_z=4200.0,
                     obj=(900.0, 1700.0, 3000.0, 3600.0, 500.0),
                     rug=(-600.0, 400.0, 1800.0, 2800.0)),
}

# The reference variants: variant -> (render_case's keyword arguments, whether the
# slab-edge lighting is on). "default" is the ordinary render (a new product's
# slab: square, 20 mm, the photo's own overhang); the others exist only for the
# scenes with a countertop's front face. Both `scripts/freeze_reference.py` and
# `tests/test_reference.py` read this, so they cannot disagree.
VARIANTS = {
    "default": ({}, True),
    "edge-eased": ({"edge_profile": "eased"}, True),
    "edge-off": ({}, False),
    "edge-half-bullnose": ({"edge_profile": "half_bullnose"}, True),
    "edge-thick-overhang": ({"thickness_mm": 40.0, "overhang_mm": 40.0}, True),
}


def has_front_face(surfaces: list[str]) -> bool:
    """Whether a scene's surfaces include a countertop's front face."""
    return any(countertop.top_id_of(s) for s in surfaces)


# Every scene but "portrait" is this size (the small default is the point: the
# reference images must stay small in the repository).
SIZE = (800, 600)


def scene_for(name: str) -> Scene:
    """The scene of a case, at the reference size."""
    kw = dict(CASES[name])
    kw.setdefault("size", SIZE)
    return Scene(**kw)


def _not_this_surface(label_map, kind: str):
    """The pixels a straightened edge without the photo's evidence may not tile
    more of (main._not_this_surface)."""
    if label_map is None:
        return None
    codes = [labels.OBJECT] if kind in ("countertop", "counter_edge") else [labels.OBJECT, labels.COUNTERTOP]
    k = 2 * 1 + 1  # coverage.SAFETY_PX
    return cv2.dilate(np.isin(label_map, codes).astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool)


def _covered(label_map, shape):
    """The pixels the scan calls objects (main._covered)."""
    if label_map is None or label_map.shape != tuple(shape):
        return None
    return label_map == labels.OBJECT


def render_case(name: str, edge_profile: str | None = None, thickness_mm: float = 20.0,
                overhang_mm: float = 20.0) -> tuple[np.ndarray, list[str]]:
    """Render one case; returns the image and the surfaces it found.

    `edge_profile`, `thickness_mm` and `overhang_mm` are the product's slab (the
    defaults are a new product's). The caller controls `MARBLE_SLAB_EDGE` when it
    needs the edge lighting enabled.
    """
    s = scene_for(name)
    geo = s.geometry(stride=4)
    result = scan.scan_room(s.image, s.labels, geo, s.f, refiner=None)
    photo = s.image.copy()
    lines = straighten.photo_lines(photo)
    covered = _covered(result.labels, photo.shape[:2])
    out = photo
    marble = make_marble(seed=1)
    textures = {}
    tiled = np.zeros(photo.shape[:2], bool)

    def draw(img, surf, alpha, gain, cov):
        if surf.kind not in textures:
            w_mm, h_mm, layout, grout, finish = TILES[surf.kind]
            textures[surf.kind] = (build_texture(marble, w_mm, h_mm, layout, grout, (200, 200, 200)), finish, grout)
        texture, finish, grout = textures[surf.kind]
        return render.render_surface(img, alpha, surf.plane, texture, finish, 0.0, surf.offset_mm,
                                     shading=None, grout_mm=grout, covered=cov, shading_gain=gain,
                                     object_is_surface=surf.kind != "counter_edge")

    spec = countertop.SlabSpec(thickness_mm, overhang_mm, edge_profile or "square")
    for surf in sorted(result.surfaces, key=lambda x: RENDER_ORDER[x.kind]):
        if surf.kind == "counter_edge":
            continue  # drawn with its top, as one slab (the same as the server's compose)
        if surf.kind == "countertop":
            faces = [x for x in result.surfaces if x.kind == "counter_edge"
                     and countertop.top_id_of(x.id) == surf.id]
            out = countertop.render_worktop(out, photo, surf, faces, spec, draw,
                                            label_map=result.labels, geo=geo, lines=lines,
                                            tiled=tiled, covered=covered,
                                            not_this=lambda kind: _not_this_surface(result.labels, kind))
            continue
        alpha = straighten.straighten_alpha(surf.alpha, photo, lines,
                                            _not_this_surface(result.labels, surf.kind))
        out = draw(out, surf, alpha, 1.0, covered)
        tiled |= alpha >= 0.5
    return out, [x.id for x in result.surfaces]
