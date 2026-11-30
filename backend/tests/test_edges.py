"""Which pixels of an outline lie on a step in the photo (`pipeline/edges.py`)."""
import cv2
import numpy as np

from app.pipeline import edges
from app.pipeline.labels import OBJECT

from .synthetic import Scene
from .test_objects import BOX, floor_textured


def _two_greys():
    img = np.full((80, 80, 3), 100, np.uint8)
    img[:, 40:] = 160
    return img


def test_the_side_on_a_step_is_supported_and_the_others_are_not():
    mask = np.zeros((80, 80), bool)
    mask[20:60, 40:70] = True  # its left side runs along the step, the rest lies in flat grey
    sup = edges.supported_outline(_two_greys(), mask)
    assert sup.dtype == bool and sup.shape == mask.shape
    assert sup[26:54, 40].all()
    assert not sup[26:54, 69].any()
    assert not (sup & ~edges.outline(mask)).any()


def test_a_thin_line_is_not_a_step():
    img = np.full((80, 80, 3), 130, np.uint8)
    img[:, 40] = 20  # a joint: the same grey either side of it
    mask = np.zeros((80, 80), bool)
    mask[20:60, 40:70] = True
    assert not edges.supported_outline(img, mask)[26:54, 40].any()


def test_an_outline_on_the_photos_border_has_no_support_and_no_error():
    mask = np.zeros((60, 60), bool)
    mask[0:30, 0:30] = True
    flat = np.full((60, 60, 3), 128, np.uint8)
    assert not edges.supported_outline(flat, mask).any()
    assert edges.step_contrast(_two_greys()[:60, :60], mask).shape == (60, 60)


def test_a_cut_through_a_camouflaged_object_has_no_support():
    """The spec's measurement: a model mask 4 px short on a box with the floor's own texture
    has a step contrast of 0.8 (median), 3 % of it at 15 or more."""
    s = Scene(obj=BOX)
    short = cv2.erode((s.labels == OBJECT).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    sup = edges.supported_outline(floor_textured(s, 0), short)
    assert sup.sum() <= 0.05 * edges.outline(short).sum()


def test_the_true_outline_of_a_plain_object_is_supported():
    s = Scene(obj=BOX)
    obj = s.labels == OBJECT
    assert edges.supported_outline(s.image, obj).sum() >= 0.8 * edges.outline(obj).sum()


def test_the_switch(monkeypatch):
    assert edges.edge_trust_enabled()
    monkeypatch.setenv("MARBLE_EDGE_TRUST", "off")
    assert not edges.edge_trust_enabled()
