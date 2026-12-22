"""What the room endpoints take: the request bodies, as the browser sends them.

They are the API's contract with the browser (`frontend/src/api/types.ts` names the same
fields), so they live apart from the endpoints that read them.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .products import EdgeProfile, Finish, Surface
from .pipeline import partition


Layout = Literal["straight", "staggered", "continuous"]


class SegmentIn(BaseModel):
    points: list[tuple[float, float]] = Field(min_length=1, max_length=40)
    labels: list[int] = Field(min_length=1, max_length=40)  # 1 = include, 0 = exclude
    surface: Surface = "floor"


class LoopIn(BaseModel):
    polygon: list[tuple[float, float]] = Field(min_length=3, max_length=2000)
    mode: Literal["redraw", "add", "cut"]
    # The selection the loop edits (add / cut need one; redraw replaces it).
    base_mask_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{16}$")
    surface: Surface = "floor"
    # False: apply the shape exactly as drawn (manual correction, no model).
    snap: bool = True


class EdgeIn(BaseModel):
    line: tuple[float, float, float, float]  # x1, y1, x2, y2 (image px)
    base_mask_id: str = Field(pattern=r"^[0-9a-f]{16}$")  # the selection to straighten
    surface: Surface = "floor"


class RenderIn(BaseModel):
    room_id: str
    mask_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    marble_id: str
    quad: list[tuple[float, float]] = Field(min_length=4, max_length=4)
    quad_width_mm: float = Field(gt=10, le=100_000)
    # Omit to derive it from the quad's perspective (needed after the user drags corners).
    quad_height_mm: float | None = Field(default=None, gt=10, le=100_000)
    layout: Layout = "straight"
    grout_mm: float = Field(default=2.0, ge=0, le=20)
    grout_color: str = Field(default="#d8d4cc", pattern=r"^#[0-9a-fA-F]{6}$")
    rotation_deg: float = Field(default=0.0, ge=-180, le=180)
    finish: Finish | None = None  # defaults to the marble's finish
    # the surface that was drawn: a countertop gets its slab's face below the
    # front edge, as the automatic scan gives it
    surface: Surface = "floor"
    # The customer typed or measured the width (see `ScanSurfaceIn.width_set`): the
    # preview is then the room as a save would leave it.
    width_set: bool = False


class ComposeLayer(BaseModel):
    surface_ids: list[str] = Field(min_length=1, max_length=20)
    marble_id: str
    layout: Layout = "straight"
    grout_mm: float = Field(default=2.0, ge=0, le=20)
    grout_color: str = Field(default="#d8d4cc", pattern=r"^#[0-9a-fA-F]{6}$")
    rotation_deg: float = Field(default=0.0, ge=-180, le=180)
    finish: Finish | None = None  # defaults to the marble's finish
    # Optional room-preview overrides for a countertop slab. The product's own
    # values remain the default and are used when these are absent.
    thickness_mm: float | None = Field(default=None, ge=12, le=100)
    overhang_mm: float | None = Field(default=None, ge=0, le=40)
    edge_profile: EdgeProfile | None = None


class ComposeIn(BaseModel):
    # One per tile and its look: every wall may have its own. A surface is in one layer only.
    layers: list[ComposeLayer] = Field(min_length=1, max_length=20)
    # A strip of the floor's tile along the foot of the walls (`pipeline/skirting.py`);
    # off: a laid wall's tile runs down to the floor line. Only with `MARBLE_SKIRTING` on.
    skirting: bool = True


class SplitsIn(BaseModel):
    lines: list[tuple[float, float, float, float]] = Field(default_factory=list, max_length=partition.MAX_LINES)
    # part key ("+-..", one sign per line) -> marble id, or null for no tile
    parts: dict[str, str | None] = Field(default_factory=dict)


class ScanSurfaceIn(BaseModel):
    kind: Surface
    mask_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    quad: list[tuple[float, float]] = Field(min_length=4, max_length=4)
    quad_width_mm: float = Field(gt=10, le=100_000)
    quad_height_mm: float | None = Field(default=None, gt=10, le=100_000)
    replaces: str | None = None
    # "This is a box or pillar: tile every side": the selection is an object, saved as
    # one surface per face (`faces.py`), grouped as one "Box N". Walls only.
    clad: bool = False
    # The customer typed or measured `quad_width_mm` ("Width of yellow area"): it sets
    # the scale of the whole room (`scaling.in_room_scale`). False: it is the editor's own
    # estimate sent back, and says nothing.
    width_set: bool = False


class PresetIn(BaseModel):
    """A room kept as a preset: the name it is picked by (`app/api/presets.py`)."""

    name: str = Field(min_length=1, max_length=80)


class DemoRoomIn(PresetIn):
    """One of the admin's demo rooms."""

    category: str = Field(default="", max_length=40)  # the kind of room: its tab on the first screen
    everyone: bool = False  # every seller has it; else the sellers it is given to


class DemoRoomsOfIn(BaseModel):
    """The demo rooms a seller has, besides the ones every seller has."""

    room_ids: list[str] = Field(max_length=1000)
