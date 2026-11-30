"""The band of doubt around objects, re-toned from the old surface to the new tile (`pipeline/band.py`)."""
import cv2
import numpy as np

from app.pipeline import band, config
from app.pipeline.labels import COUNTERTOP, OBJECT, WALL


def world(old=180, tile=30, obj=60, ring=2, light=None):
    """A wall of `old` with a 40 x 30 object of `obj`; the wall is laid in `tile` up to `ring` px from the
    object, as the scan's safety ring leaves it. Returns photo, render, labels, tiled."""
    h, w = 120, 160
    labels = np.full((h, w), WALL, np.uint8)
    labels[40:70, 60:100] = OBJECT
    light = np.ones((h, w), np.float32) if light is None else light
    photo = np.clip(np.full((h, w, 3), old, np.float32) * light[..., None], 0, 255)
    photo[labels == OBJECT] = obj
    near = cv2.dilate((labels == OBJECT).astype(np.uint8), np.ones((2 * ring + 1,) * 2, np.uint8)).astype(bool)
    tiled = ~near
    render = photo.copy()
    render[tiled] = np.clip(tile * light[tiled], 0, 255)[..., None]
    return photo.astype(np.uint8), render.astype(np.uint8), labels, tiled


def _depth(labels):
    return cv2.distanceTransform((labels == OBJECT).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)


def test_the_rim_of_old_surface_becomes_the_tile():
    photo, render, labels, tiled = world()
    out = band.retone(render, photo, labels, tiled, {WALL})
    obj = labels == OBJECT
    rim = ~obj & ~tiled
    assert int(render[rim].mean()) == 180  # the old wall, before
    assert np.abs(out[rim].astype(int) - 30).max() <= 2
    d = _depth(labels)
    core = obj & (d > band.INSIDE_PX + 0.5)
    assert np.array_equal(out[core], render[core])  # the object itself is not touched
    far = cv2.erode(tiled.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    assert np.array_equal(out[far], render[far])  # nor the tile away from it
    assert 5 < out[obj & (d <= 1.0)].mean() < 25  # its outer pixel sits in the tile's tone (60 -> about 17)


def test_the_light_of_the_room_is_kept():
    xx = np.mgrid[0:120, 0:160][1]
    light = (0.6 + 0.4 * xx / 159).astype(np.float32)
    photo, render, labels, tiled = world(light=light)
    out = band.retone(render, photo, labels, tiled, {WALL})
    rim = (labels != OBJECT) & ~tiled
    assert np.abs(out[rim][:, 0] - 30 * light[rim]).max() <= 3


def test_nothing_to_do_returns_the_image_itself():
    photo, render, labels, tiled = world()
    assert band.retone(render, photo, None, tiled, {WALL}) is render
    assert band.retone(render, photo, labels, np.zeros_like(tiled), {WALL}) is render
    assert band.retone(render, photo, labels, tiled, set()) is render
    assert band.retone(render, photo, labels[:-1], tiled, {WALL}) is render  # a mismatched label map
    no_object = np.full_like(labels, WALL)
    assert band.retone(render, photo, no_object, np.ones_like(tiled), {WALL}) is render


def test_a_worktop_that_is_not_laid_keeps_its_photo():
    """An object stands on a worktop that is not laid; the wall around it is. Only the codes being
    tiled may be re-toned: the worktop's rim next to the object is left to its photo."""
    h, w = 120, 160
    labels = np.full((h, w), WALL, np.uint8)
    labels[90:] = COUNTERTOP
    labels[78:90, 60:100] = OBJECT
    photo = np.full((h, w, 3), 180, np.uint8)
    photo[labels == COUNTERTOP] = 120
    photo[labels == OBJECT] = 60
    k = np.ones((5, 5), np.uint8)
    near = cv2.dilate((labels == OBJECT).astype(np.uint8), k).astype(bool)
    near |= cv2.dilate((labels == COUNTERTOP).astype(np.uint8), k).astype(bool)
    tiled = (labels == WALL) & ~near  # the wall is laid, 2 px clear of the object and the worktop
    render = photo.copy()
    render[tiled] = 30
    top = labels == COUNTERTOP
    out = band.retone(render, photo, labels, tiled, {WALL})
    assert np.array_equal(out[top], render[top])  # the worktop is not laid: it keeps its photo
    d = cv2.distanceTransform((labels != OBJECT).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    rim = (labels == WALL) & ~tiled & (d <= band.RING_PX)  # the wall's rim next to the object
    assert rim.any() and np.abs(out[rim].astype(int) - 30).max() <= 2  # the wall's rim did become the tile
    both = band.retone(render, photo, labels, tiled, {WALL, COUNTERTOP})
    near_top = top & (d <= band.RING_PX)
    assert (both[near_top] != render[near_top]).any()  # with the worktop's code it would change: the filter did it


def test_a_thin_object_between_a_laid_wall_and_a_bare_one():
    h, w = 80, 120
    labels = np.full((h, w), WALL, np.uint8)
    labels[:, 58:63] = OBJECT
    photo = np.full((h, w, 3), 180, np.uint8)
    photo[:, 58:63] = 60
    tiled = np.zeros((h, w), bool)
    tiled[:, :56] = True  # only the wall on the left is laid
    render = photo.copy()
    render[tiled] = 30
    out = band.retone(render, photo, labels, tiled, {WALL})
    assert np.array_equal(out[:, 63:], render[:, 63:])  # the bare wall
    assert np.abs(out[5:-5, 56:58].astype(int) - 30).max() <= 2  # the rim on the laid side
    across = [int(v) for v in out[40, 58:63, 0]]
    assert across[0] < across[1] < across[2] < 60 and across[3:] == [60, 60]  # fades from the laid side only


def test_a_light_tile_on_a_dark_wall_and_on_a_black_one():
    photo, render, labels, tiled = world(old=40, tile=230, obj=200)
    out = band.retone(render, photo, labels, tiled, {WALL})
    rim = (labels != OBJECT) & ~tiled
    assert np.abs(out[rim].astype(int) - 230).max() <= 6
    photo, render, labels, tiled = world(old=0, tile=200, obj=90)
    out = band.retone(render, photo, labels, tiled, {WALL})
    assert out.dtype == np.uint8 and out.shape == render.shape
    assert np.abs(out[(labels != OBJECT) & ~tiled].astype(int) - 200).max() <= 6


def test_tile_laid_over_the_object_is_left_alone():
    """The customer drew the surface over the object: it is tiled on both sides of its outline, there is
    no rim, and the tile on it is not re-toned back towards the photo."""
    photo, render, labels, _ = world()
    render[:] = 30
    assert band.retone(render, photo, labels, np.ones(labels.shape, bool), {WALL}) is render


def test_tile_laid_on_part_of_an_object_is_left_alone():
    photo, render, labels, tiled = world()
    tiled[40:70, 80:100] = True
    render[40:70, 80:100] = 30
    out = band.retone(render, photo, labels, tiled, {WALL})
    obj = labels == OBJECT
    assert np.array_equal(out[obj & tiled], render[obj & tiled])
    assert out[40:70, 60, 0].mean() < 25  # the untiled left edge still takes the tone


def test_the_band_itself():
    photo, render, labels, tiled = world()
    ring, weight, sure = band.doubt_band(labels, tiled, {WALL})
    obj = labels == OBJECT
    assert ring.dtype == bool and weight.dtype == np.float32 and sure.dtype == bool
    assert not (ring & obj).any() and not (ring & sure).any() and not (sure & obj).any()
    assert ((~obj & ~tiled) <= ring).all()  # the whole rim is in the ring
    assert weight[~obj].max() == 0 and 0 < weight[obj].max() <= 1
    assert weight[obj & (_depth(labels) > band.INSIDE_PX + 0.5)].max() == 0


def test_the_switch(monkeypatch):
    monkeypatch.delenv("MARBLE_BAND", raising=False)
    assert not config.band_enabled()  # off by default
    for value in ("", "auto", "off"):
        monkeypatch.setenv("MARBLE_BAND", value)
        assert not config.band_enabled(), value
    for value in ("on", "1", "TRUE"):
        monkeypatch.setenv("MARBLE_BAND", value)
        assert config.band_enabled(), value
