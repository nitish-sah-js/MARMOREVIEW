"""Switches and constants of the render and the slab edge.

Every switch is read when it is asked for, not when this module is imported: a
test can set it with `monkeypatch.setenv` and the next call sees it.

The switches:

- `MARBLE_SLAB_EDGE` - on/off: the slab-edge rendering (the band's tone, the
  corner highlight, the contact shadow). On by default; set it off only as an
  explicit rollback.
- `MARBLE_GLOSS` - on / off / a number: the soft reflection. "on" is today's
  behaviour (the finish's strength), "off" is none, a number is a multiplier of
  the finish's strength ("0.5" is half of it).
- `MARBLE_SHADING_MODE` - full / lowfreq / flat: how the room's light is applied
  to the tile. "full" is today (the decomposed shading, cleaned and blurred a
  little); "lowfreq" blurs it much harder, so the old pattern's residue cannot
  survive and the tile's own contrast does; "flat" lights the tile evenly (the
  diagnostic: no shading at all).
- `MARBLE_MIP` - tri / aniso: how the texture is sampled. "tri" is today's
  isotropic trilinear (the blur level from the longer axis of the pixel's
  footprint); "aniso" takes the blur level from the footprint's minor axis and
  samples along the major one, so a surface seen at a grazing angle keeps its
  detail across the surface.

The constants below the switches are the slab edge's starting values: they are
tuned against a reference island, not measured truths, and they all live here so
one edit changes the look in one place.
"""
from __future__ import annotations

import os

# ---------------------------------------------------------------- switches


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default).strip().lower()


def flag(name: str, default: bool = True) -> bool:
    """An on/off switch."""
    return _env(name, "on" if default else "off") not in ("off", "0", "false", "no")


def preload_enabled() -> bool:
    """`MARBLE_PRELOAD` (on by default): load the models when the server starts, in
    the background, not during the first room's upload. Off in the tests."""
    return flag("MARBLE_PRELOAD", True)


def gpu_on_workers() -> bool:
    """`MARBLE_GPU`: `here` (the default), the models run in the app's own process;
    `workers`, they run on the machines that ask the app for work (`app/worker.py`)."""
    return _env("MARBLE_GPU", "here") == "workers"


def slab_edge_enabled() -> bool:
    """The slab-edge rendering. Off only as an explicit rollback switch."""
    return flag("MARBLE_SLAB_EDGE", True)


def band_enabled() -> bool:
    """Re-toning the rim of old surface around objects to the new tile. Off by default: on real
    rooms it removes the rim around fixtures but paints up to the label map's ragged outline, which
    damages edges the scan had already drawn cleanly (docs/acceptance-edges.md). Only `on`, `1`,
    `true` or `yes` turns it on; a blank or unknown value is off."""
    return _env("MARBLE_BAND", "off") in ("on", "1", "true", "yes")


def floor_reclaim_enabled() -> bool:
    """Giving the floor back the pieces the label model called wall that are the floor
    (`layout.reclaim_floor_walls`: the bright floor of a window bay). Off by default; only
    `on`, `1`, `true` or `yes` turns it on, a blank or unknown value is off."""
    return _env("MARBLE_FLOOR_RECLAIM", "off") in ("on", "1", "true", "yes")


def wall_merge_guard_enabled() -> bool:
    """The walls' merge guard (`layout._fit_walls`): two near-parallel wall planes are joined
    only if the joined plane keeps the larger one's points, else the larger keeps its own plane
    (a box set in front of a near wall was joined to it as a plane that fitted neither). Off by
    default; only `on`, `1`, `true` or `yes` turns it on, a blank or unknown value is off."""
    return _env("MARBLE_WALL_MERGE_GUARD", "off") in ("on", "1", "true", "yes")


def bent_wall_merge_enabled() -> bool:
    """One wall the depth map bends (`layout._fit_walls`, `_one_bent_wall`): a second wall plane
    most of whose points the larger plane already holds in its own support band is that wall
    again, and is joined to it (found as two, a long wall had a torn edge down its middle).
    Off by default; only `on`, `1`, `true` or `yes` turns it on, a blank or unknown value is off."""
    return _env("MARBLE_BENT_WALL_MERGE", "off") in ("on", "1", "true", "yes")


def late_wall_cap_enabled() -> bool:
    """Where the walls are counted (`layout.MAX_WALLS`): among the walls the furniture rule
    left (`layout.drop_furniture_walls`), not in the plane search (`layout._fit_walls`).
    Counted in the search, a plane the furniture rule then dropped had taken a real wall's
    place (a bare room: five wall planes, the back wall the fifth by size, the fourth dropped
    as furniture, three walls offered). On by default; `off` (also `0`, `false`, `no`) counts
    them in the search as before."""
    return flag("MARBLE_LATE_WALL_CAP", True)


def wall_crossings_enabled() -> bool:
    """A wall ends where it ends (`layout._whole_walls`): a wall's plane is infinite, and where
    it crosses another wall that wall's pixels along the crossing line lie on both planes; given
    to the nearer plane, a strip of the second wall became the first wall's (a pier's face on
    the left, a strip of its tile, in its own grid, down the middle of the wall on the right,
    with a bare patch at its foot). Such a piece, apart from the wall's own body, inside the
    other wall and on its plane too, is the other wall's. On by default; `off` (also `0`,
    `false`, `no`) leaves every pixel with its nearest plane as before."""
    return flag("MARBLE_WALL_CROSSINGS", True)


def pilasters_enabled() -> bool:
    """A pilaster is its wall (`layout.join_pilasters`): what the label model calls a column or
    pillar, but is a flat face parallel to a wall, within reach of its plane and beside it, is
    that wall and is tiled with it (a bare room: the back wall tiled, the pillar at its end left
    in the photo's plaster). A free-standing or round column stays an object. On by default;
    `off` (also `0`, `false`, `no`) leaves every column an object as before."""
    return flag("MARBLE_PILASTERS", True)


def wall_min_band_enabled() -> bool:
    """A wall's band has a floor in millimetres (`layout._with_min_band`): the band is a share of
    the plane's distance, and a wall the camera stands beside has almost none (a real room: the
    camera 181 mm from a wall, a band of 7 mm, the wall's own points 14 mm off its fitted plane
    dropped, half the wall bare). With this on no wall's band is under 40 mm. Off by default;
    `on` (also `1`, `true`, `yes`) turns it on."""
    return flag("MARBLE_WALL_MIN_BAND", False)


def wall_leftovers_enabled() -> bool:
    """The scan tiles a pillar or a box the label model called wall as a clad object (its front
    and its side as faces of one group, `leftover.tile_leftovers`), instead of leaving it as the
    photo. The reasons a piece of wall stayed bare are recorded either way. On by default (the
    gate of 2026-12-21, `docs/acceptance-bare-walls.md`); `off` (also `0`, `false`, `no`) leaves
    such a piece as the photo, as before."""
    return flag("MARBLE_WALL_LEFTOVERS", True)


def wall_pieces_enabled() -> bool:
    """A wall is one wall (`pieces.py`; in the scan, `one_piece_walls`, and again when the room
    is drawn, `whole_as_seen`): a speck of a wall's tile apart from the wall, and a piece of it
    that the floor's or another wall's tile cuts off (seen through another wall's doorway, on
    its plane, a room away), are taken out of it and left as the photo. A wall a pillar, a
    shelf, a worktop or a loft's slab cuts in two stays one wall. On by default (the gate of
    2026-12-21, `docs/acceptance-wall-pieces.md`); `off` (also `0`, `false`, `no`) leaves every
    piece its plane was given."""
    return flag("MARBLE_WALL_PIECES", True)


def clean_seams_enabled() -> bool:
    """The seams between two tiles, when the room is drawn: the crack of photo that straightening
    each outline on its own opens between two surfaces is closed (`services.drawing`'s
    `_no_new_cracks`), and a corner's seam reaches across the planes' line only, so a wall takes
    nothing of its neighbour beside its own doorway (`level.corner_seams`). On by default (the
    gate of 2026-12-21, `docs/acceptance-wall-pieces.md`); `off` (also `0`, `false`, `no`) draws
    the seams as before."""
    return flag("MARBLE_CLEAN_SEAMS", True)


def seam_ends_enabled() -> bool:
    """A seam ends where the surface ends (`coverage._across_seams`): near a seam a plane takes
    a pixel labelled another surface only where its own pixels lie across that seam from it,
    not beside it (past a wall's end the floor seen through a doorway, just behind the wall's
    plane, went to the wall: a tab of wall tile on the floor). Off by default; only `on`, `1`,
    `true` or `yes` turns it on, a blank or unknown value is off."""
    return _env("MARBLE_SEAM_ENDS", "off") in ("on", "1", "true", "yes")


def wall_tops_enabled() -> bool:
    """The furniture rule by the walls' tops (`layout.drop_furniture_walls`): a wall in front of
    another is a cabinet only if the other rises above its top as well as its middle (a half
    wall under a beam on the same plane was dropped as furniture). Off by default; only `on`,
    `1`, `true` or `yes` turns it on, a blank or unknown value is off."""
    return _env("MARBLE_WALL_TOPS", "off") in ("on", "1", "true", "yes")


def skirting_enabled() -> bool:
    """The skirting in the room view (`pipeline/skirting.py`): a strip of the floor's tile
    along the foot of the walls, which the request (`ComposeIn.skirting`) turns on or off.
    While this is off the compose draws what it drew before the skirting, whatever the
    request says. Off by default; only `on`, `1`, `true` or `yes` turns it on, a blank or
    unknown value is off."""
    return _env("MARBLE_SKIRTING", "off") in ("on", "1", "true", "yes")


def gloss_multiplier() -> float:
    """The soft reflection's strength, as a multiplier of the finish's own.

    "on" (today) is 1.0, "off" is 0.0, a number in [0, 1] is that multiplier.
    """
    v = _env("MARBLE_GLOSS", "on")
    if v in ("off", "0", "false", "no"):
        return 0.0
    try:
        return max(0.0, min(1.0, float(v)))
    except ValueError:
        return 1.0


def shading_mode() -> str:
    """How the room's light is applied: "full" (today), "lowfreq" or "flat"."""
    v = _env("MARBLE_SHADING_MODE", "full")
    return v if v in ("full", "lowfreq", "flat") else "full"


def mip_mode() -> str:
    """How the texture is sampled: "tri" (today) or "aniso".

    "aniso" is the default: the isotropic sampler takes the blur level from the
    longer axis of a pixel's footprint, so a surface seen at a grazing angle (a
    worktop's far end) is blurred as much across it as along it - it kept only
    47-54 % of the detail the surface could show. The anisotropic one takes it
    from the minor axis and samples along the major one.
    """
    v = _env("MARBLE_MIP", "aniso")
    return v if v in ("tri", "aniso") else "aniso"


# The low-frequency shading (MARBLE_SHADING_MODE=lowfreq): the room's light is
# low-passed at this share of the photo's short side, so the old surface's
# pattern cannot survive in it.
SHADING_LOWFREQ_FRAC = 0.015


# ---------------------------------------------------------------- the slab edge

# The band's tone, as a share of the top's median light (a face is darker than
# the surface it belongs to).
EDGE_BAND_TONE = 0.8
EDGE_BAND_TONE_MIN = 0.5  # never darker than this share of the top
# The edge's profile when no product says (slab_edge.PROFILES: square, eased,
# bevel, half_bullnose, full_bullnose). A profile is a cross-section: its light
# is computed by `slab_edge.slab_face`, not painted on.
EDGE_PROFILE = "square"
# The overhang the photo's own worktop is taken to have: a product with this
# overhang keeps the photo's front edge; a bigger one moves the slab's front
# out by the difference (the photo cannot show what is under the old edge, so a
# smaller one keeps the edge and only shortens the shadow under it).
EDGE_REFERENCE_OVERHANG_MM = 20.0
# The hairline under the slab: the shadow its own thickness makes.
EDGE_HAIRLINE_GAIN = 0.55
# The contact shadow on the base below the slab: how far it reaches (a base
# plus the overhang: the further the slab reaches over its base, the deeper the
# shadow under it), how dark it is at the top, and the cap on its height.
EDGE_SHADOW_MM = 30.0
EDGE_SHADOW_PER_OVERHANG = 1.0
EDGE_SHADOW_MAX_MM = 100.0
EDGE_SHADOW_OPACITY = 0.35
# An object cuts the slab's face only when it stands in front of it - by more
# than this (mm, or this share of its distance): the cabinet behind the slab
# and the photo's own thicker edge are covered by the new slab.
EDGE_OCCLUDER_MM = 60.0
EDGE_OCCLUDER_FRAC = 0.03
# The corner where two arms meet: dark inside, bright outside.
EDGE_CREASE_GAIN = 0.7
EDGE_CORNER_GAIN = 0.25
# A band this thin is only a line (or nothing).
EDGE_MIN_BAND_PX = 3.0
EDGE_TINY_BAND_PX = 1.5
# The seam is snapped to the photo's own edge within this window (px), and the
# arm is given up when the seam does not fit one line this well.
SEAM_SNAP_WINDOW_PX = 3.0
SEAM_MAX_RESIDUAL_PX = 1.5
# The snapped seam's height must be this close to the top's own (mm): a sill or
# a shelf board is further away.
SEAM_MAX_HEIGHT_OFF_MM = 30.0
