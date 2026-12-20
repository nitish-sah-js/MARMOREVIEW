"""What a product is allowed to be: its finishes, the surfaces it can be offered for,
the limits and the defaults of a slab's edge, and its texture.

The catalogue's endpoints check a product against these, the room's endpoints draw
with them, and the request models name them, so they belong to none of the three.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal, get_args

from fastapi import HTTPException

from . import storage
from .models import Marble, session
from .pipeline.texture import build_texture

Finish = Literal["polished", "honed", "matte"]
Surface = Literal["floor", "wall", "countertop"]
# The colour a seller gives a product, to filter by ("" = not said). A fixed list so that a filter has few, clean choices.
COLOURS = ("white", "grey", "black", "beige", "brown", "blue", "green", "red", "yellow", "multi")
Colour = Literal["white", "grey", "black", "beige", "brown", "blue", "green", "red", "yellow", "multi"]
MAX_COLLECTION_CHARS = 60
EdgeProfile = Literal["square", "eased", "bevel", "half_bullnose", "full_bullnose"]
# (the same profiles as `slab_edge.PROFILES`, which draws them)
EDGE_PROFILES = get_args(EdgeProfile)
# The kind of product a scanned surface takes: a countertop's front face takes its top's.
PRODUCT_SURFACE = {"floor": "floor", "wall": "wall", "countertop": "countertop", "counter_edge": "countertop"}

# The slab's edge: how thick a slab is, how far it reaches over its base, and
# how its corner is finished. The thickness is what the render draws the front
# face with; the overhang moves the slab's front out beyond the photo's own edge
# (`config.EDGE_REFERENCE_OVERHANG_MM` is the photo's) and deepens the shadow under it.
THICKNESS_MM = (12.0, 100.0)
OVERHANG_MM = (0.0, 40.0)
DEFAULT_THICKNESS_MM = 20.0
DEFAULT_OVERHANG_MM = 20.0
DEFAULT_EDGE_PROFILE = "square"
# Below this the photo has fewer pixels than millimetres: the tile cannot show
# its pattern, and the seller is told so.
MIN_SOURCE_PX_PER_MM = 1.0


@lru_cache(maxsize=16)
def product_texture(marble_id: str, layout: str, grout_mm: float, grout_color: str):
    """The product's texture: the photo, tiled at its real size."""
    with session() as s:
        m = s.get(Marble, marble_id)
    if not m:
        raise HTTPException(404, "marble not found")
    img = storage.load_image("marbles", m.image)
    rgb = tuple(int(grout_color[i: i + 2], 16) for i in (1, 3, 5))
    return build_texture(img, m.width_mm, m.height_mm, layout, grout_mm, rgb[::-1]), m.finish


def clear_textures() -> None:
    """The texture cache is global (it is keyed by the product), so a change
    anywhere clears it."""
    product_texture.cache_clear()
