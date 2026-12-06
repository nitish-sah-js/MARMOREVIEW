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


def label_fallback_enabled() -> bool:
    """`MARBLE_LABEL_FALLBACK` (on by default): when the chosen label model fails to
    load or to label a test image, SegFormer-B5 is tried instead. `off` (also `0`,
    `false`, `no`) is the licence lock for a commercial deploy: SegFormer is non-commercial,
    so with the lock off it is never loaded, neither as the fallback nor as the chosen
    model, and a failed label model means no labeller (the scan says "unavailable")."""
    return flag("MARBLE_LABEL_FALLBACK", True)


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
