"""Switches and constants of the render and the slab edge.

Every switch is read when it is asked for, not when this module is imported: a
test can set it with `monkeypatch.setenv` and the next call sees it.

The switches:

- `MARBLE_SLAB_EDGE` - on/off: the new slab-edge rendering (the band's tone, the
  corner highlight, the contact shadow). Off until the acceptance passes, so the
  old output is untouched.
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


def slab_edge_enabled() -> bool:
    """The new slab-edge rendering (off until the acceptance passes)."""
    return flag("MARBLE_SLAB_EDGE", False)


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
# The corner's profile: "eased" (the top corner catches the light) or "square"
# (a crisp corner). The product's own field overrides it when it exists.
EDGE_PROFILE = "eased"
# The eased edge's highlight along the top corner: its width on the plane and
# how much brighter it is.
EDGE_HIGHLIGHT_MM = 1.5
EDGE_HIGHLIGHT_GAIN = 0.25
# The hairline under the slab: the shadow its own thickness makes.
EDGE_HAIRLINE_GAIN = 0.55
# The contact shadow on the base below the slab: how far it reaches, how dark it
# is at the top, and the cap on its height.
EDGE_SHADOW_MM = 40.0
EDGE_SHADOW_MAX_MM = 50.0
EDGE_SHADOW_OPACITY = 0.35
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
