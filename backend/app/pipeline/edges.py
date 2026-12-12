"""The photo's own edge under a mask's outline: which outline pixels lie on a real step.

A step is a change of colour across the outline: the mean colour of the mask just inside it
differs from the mean colour just outside it. An object's edge is a step (the object against what
is behind it). A joint between two tiles, a grain line or a shadow's seam is a line, not a step:
the same colour lies on both sides of it. So the contrast is taken between two *areas*, and the
mask's own outermost ring is left out of the inside and the ring around it out of the outside, so
a thin line exactly on the outline falls in neither and cannot make a step by itself.

`step_contrast` measures that at every pixel. `supported_outline` keeps the outline pixels whose
neighbourhood along the outline is mostly on a step: a stretch of outline the photo backs up.
Where the photo does not (an object that has the floor's own texture, a model mask cut short
through it) nothing is supported, and the caller keeps the rule that an unsure pixel is the
object's.

MARBLE_EDGE_TRUST=off turns the use of this measure off (`edge_trust_enabled`, read per call).
"""
from __future__ import annotations

import os

import cv2
import numpy as np

# How far from a pixel the two sides are averaged, in px. About the width of the soft edge a
# photo's own object boundary has; further away, other things start to count.
STEP_REACH_PX = 4
# The 8-bit Lab distance between the two sides that makes a step. A camouflaged cut measured a
# median of 0.8 and 3 % at 15 or more (the spec's trace); a plain object's edge is far above.
STEP_CONTRAST = 15.0
# The half-width, in px, of the stretch of outline a pixel's support is judged over.
SUPPORT_WINDOW_PX = 4
# The share of the outline pixels in that window that must be on a step for a pixel to be
# supported: a stretch, not a single speck.
SUPPORT_FRAC = 0.6


def outline(mask: np.ndarray) -> np.ndarray:
    """The mask's pixels with a 4-neighbour outside it. The photo's frame counts as outside."""
    m = mask.astype(np.uint8)
    cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    inner = cv2.erode(m, cross, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    return m.astype(bool) & ~inner.astype(bool)


def step_contrast(image_bgr: np.ndarray, mask: np.ndarray, reach: int = STEP_REACH_PX) -> np.ndarray:
    """float32 (h, w): the 8-bit Lab distance between the mean colour of the mask and of what is
    outside it, within `reach` px of each pixel. The mask's outermost ring is left out of the
    inside and the ring around it out of the outside. 0 where either side has fewer than 3 pixels
    in reach."""
    lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    k = (2 * reach + 1, 2 * reach + 1)
    k3 = np.ones((3, 3), np.uint8)
    inner = cv2.erode(mask.astype(np.uint8), k3).astype(np.float32)
    outer = 1.0 - cv2.dilate(mask.astype(np.uint8), k3).astype(np.float32)

    def mean(w):
        n = cv2.boxFilter(w, -1, k, normalize=False)
        return cv2.boxFilter(lab * w[..., None], -1, k, normalize=False) / np.maximum(n, 1e-6)[..., None], n

    (mi, ni), (mo, no) = mean(inner), mean(outer)
    c = np.linalg.norm(mi - mo, axis=-1)
    c[(ni < 3) | (no < 3)] = 0.0
    return c.astype(np.float32)


def supported_outline(image_bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """bool (h, w), a subset of `outline(mask)`: the outline pixels around which at least
    SUPPORT_FRAC of the outline pixels within SUPPORT_WINDOW_PX are on a step."""
    ol = outline(mask)
    on_step = (step_contrast(image_bgr, mask) >= STEP_CONTRAST) & ol
    k = (2 * SUPPORT_WINDOW_PX + 1, 2 * SUPPORT_WINDOW_PX + 1)
    n = cv2.boxFilter(ol.astype(np.float32), -1, k, normalize=False)
    s = cv2.boxFilter(on_step.astype(np.float32), -1, k, normalize=False)
    return ol & (s >= SUPPORT_FRAC * np.maximum(n, 1e-6))


def edge_trust_enabled() -> bool:
    """MARBLE_EDGE_TRUST: on unless set to "off"; read per call."""
    return os.environ.get("MARBLE_EDGE_TRUST", "on") != "off"
