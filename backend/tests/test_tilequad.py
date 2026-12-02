"""The tile cut out of a seller's photo and straightened."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.pipeline import tilequad

GREEN = (40, 200, 40)  # BGR; nothing on the tile is this colour


def tile_texture(w: int = 400, h: int = 200) -> np.ndarray:
    """A 2 : 1 tile with a mark at a known place: a black dot a quarter in from the top-left."""
    rng = np.random.default_rng(3)
    img = np.full((h, w, 3), 205, np.uint8) + rng.integers(0, 25, (h, w, 1), dtype=np.uint8)
    img[:, : w // 2, 2] = 150  # the left half is cooler, so a flip is seen
    cv2.circle(img, (w // 4, h // 4), 6, (0, 0, 0), -1)
    return img


def scene(quad_px, size=(900, 1200), background=GREEN, texture=None):
    """A photo (h, w) of the tile lying in `quad_px` (tl tr br bl) on a plain background."""
    tex = tile_texture() if texture is None else texture
    th, tw = tex.shape[:2]
    H = cv2.getPerspectiveTransform(np.float32([[0, 0], [tw, 0], [tw, th], [0, th]]), np.float32(quad_px))
    photo = np.empty((size[0], size[1], 3), np.uint8)
    photo[:] = background
    warped = cv2.warpPerspective(tex, H, (size[1], size[0]), flags=cv2.INTER_CUBIC)
    mask = cv2.warpPerspective(np.full((th, tw), 255, np.uint8), H, (size[1], size[0]))
    photo[mask > 127] = warped[mask > 127]
    return photo


QUAD = np.float32([[260, 210], [930, 170], [1010, 640], [200, 600]])  # an angled shot


def normalised(quad_px, size=(900, 1200)):
    return np.asarray(quad_px, np.float64) / [size[1], size[0]]


def test_the_tile_is_cut_out_straight_and_alone():
    flat = tilequad.rectify(scene(QUAD), normalised(QUAD), aspect=2.0, max_side=2048)
    h, w = flat.shape[:2]
    assert abs(w / h - 2.0) < 0.01
    # no background came with it
    green = (flat[..., 1] > 170) & (flat[..., 0] < 90) & (flat[..., 2] < 90)
    assert green.sum() == 0
    # the mark is where it is on the tile: a quarter in, a quarter down
    dark = np.argwhere(flat.sum(2) < 120)
    cy, cx = dark.mean(0)
    assert abs(cx / w - 0.25) < 0.02 and abs(cy / h - 0.25) < 0.03


def test_the_tile_keeps_the_photos_resolution():
    flat = tilequad.rectify(scene(QUAD), normalised(QUAD), aspect=2.0, max_side=2048)
    # the longest side of the quad in the photo is about 810 px: nothing is thrown away
    assert flat.shape[1] >= 800


def test_the_tile_is_no_larger_than_the_limit():
    flat = tilequad.rectify(scene(QUAD), normalised(QUAD), aspect=2.0, max_side=300)
    assert max(flat.shape[:2]) == 300


def test_the_typed_proportions_win_over_the_photos():
    flat = tilequad.rectify(scene(QUAD), normalised(QUAD), aspect=1.0, max_side=2048)
    assert abs(flat.shape[1] / flat.shape[0] - 1.0) < 0.01


def test_corners_come_back_in_order_whatever_order_they_were_sent_in():
    shuffled = normalised(QUAD)[[2, 0, 3, 1]]
    assert np.allclose(tilequad.check_corners(shuffled.tolist()), normalised(QUAD))


@pytest.mark.parametrize("bad", [
    "not a list", [[0, 0], [1, 0], [1, 1]], [[0, 0], [1, 0], [1, "x"], [0, 1]],
    [[0, 0], [1, 0], [1, float("nan")], [0, 1]], [[0, 0], [3, 0], [3, 3], [0, 3]],
])
def test_corners_that_are_not_four_points_in_the_photo_are_refused(bad):
    with pytest.raises(ValueError):
        tilequad.check_corners(bad)


def test_corners_that_enclose_no_tile_are_refused():
    # (four points in a crossed order are put in order, not refused: see the test above)
    with pytest.raises(ValueError):  # one point inside the other three: a dart, not a tile
        tilequad.check_corners([[0.2, 0.2], [0.8, 0.2], [0.5, 0.35], [0.5, 0.8]])
    with pytest.raises(ValueError):  # a needle: no area
        tilequad.check_corners([[0.2, 0.5], [0.8, 0.5], [0.8, 0.501], [0.2, 0.501]])
    with pytest.raises(ValueError):  # two corners on one spot
        tilequad.check_corners([[0.2, 0.2], [0.2, 0.2], [0.8, 0.8], [0.2, 0.8]])


def test_the_whole_photo_is_a_valid_set_of_corners():
    assert np.allclose(tilequad.check_corners(tilequad.whole_photo().tolist()), tilequad.whole_photo())


def true_mask(quad_px, size=(900, 1200)):
    m = np.zeros(size, np.uint8)
    cv2.fillConvexPoly(m, np.int32(quad_px), 1)
    return m.astype(bool)


class FakeSegmenter:
    """Answers with the masks it was given, like SAM's three candidates."""
    name = "fake"

    def __init__(self, *masks):
        self.masks, self.keys = masks, []

    def predict_points(self, key, image, points):
        self.keys.append(key)
        return [(np.stack(self.masks), np.linspace(0.9, 0.5, len(self.masks)))]


def test_the_corners_of_a_mask_are_where_its_sides_meet():
    mask = true_mask(QUAD)
    # a model's mask has round corners: the corner is still where the two sides' lines cross
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31))
    rounded = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, k).astype(bool)
    quad = tilequad.quad_from_mask(rounded)
    assert np.abs(quad - QUAD).max() < 2.5


def test_a_mask_that_is_not_a_quadrilateral_has_no_corners():
    blob = np.zeros((900, 1200), np.uint8)
    cv2.circle(blob, (600, 450), 250, 1, -1)
    assert tilequad.quad_from_mask(blob.astype(bool)) is None
    assert tilequad.quad_from_mask(np.zeros((900, 1200), bool)) is None


def test_the_tile_is_found_among_the_models_candidates():
    table = np.zeros((900, 1200), bool)
    table[100:800, 60:1150] = True          # the table the tile lies on: larger, also four-sided
    table[400:800, 60:400] = False          # ...but an L, so it does not fill its own quad
    vein = np.zeros((900, 1200), bool)
    vein[400:440, 500:700] = True           # a part of the tile: too small
    seg = FakeSegmenter(vein, true_mask(QUAD), table)
    found = tilequad.find_tile(scene(QUAD), seg)
    assert found.found is True
    assert np.abs(found.corners * [1200, 900] - QUAD).max() < 3
    assert 1.6 < found.aspect < 2.4          # the tile is 2 : 1; the focal is a guess
    assert found.sharp is True


def test_a_photo_that_is_all_tile_is_not_cropped():
    everything = np.ones((900, 1200), bool)
    found = tilequad.find_tile(scene(QUAD), FakeSegmenter(everything))
    assert found.found is False
    assert np.allclose(found.corners, tilequad.whole_photo())
    assert found.blur_px is None


def test_nothing_tile_like_means_the_whole_photo():
    found = tilequad.find_tile(scene(QUAD), FakeSegmenter(np.zeros((900, 1200), bool)))
    assert found.found is False and np.allclose(found.corners, tilequad.whole_photo())


def test_two_photos_never_share_the_segmenters_cache_key():
    seg = FakeSegmenter(true_mask(QUAD))
    tilequad.find_tile(scene(QUAD), seg)
    tilequad.find_tile(scene(QUAD), seg)
    assert len(set(seg.keys)) == 2 and all(k.startswith("tile-") for k in seg.keys)


def test_the_classic_segmenter_finds_a_plain_tile_on_a_dark_table():
    from app.pipeline.segment import ClassicSegmenter

    plain = np.full((200, 400, 3), 225, np.uint8)
    found = tilequad.find_tile(scene(QUAD, background=(35, 40, 45), texture=plain), ClassicSegmenter())
    assert found.found is True
    assert np.abs(found.corners * [1200, 900] - QUAD).max() < 0.03 * 1500   # 3 % of the diagonal


def test_blur_is_read_from_the_tiles_own_edge():
    photo = scene(QUAD, background=(35, 40, 45))
    sharp = tilequad.edge_blur(photo, QUAD)
    soft = tilequad.edge_blur(cv2.GaussianBlur(photo, (0, 0), 2.0), QUAD)
    blurred = tilequad.edge_blur(cv2.GaussianBlur(photo, (0, 0), 4.0), QUAD)
    assert sharp < 3.0 < tilequad.BLUR_WARN_PX < blurred
    assert sharp < soft < blurred


def test_a_tile_the_colour_of_its_background_gives_no_reading():
    grey = np.full((200, 400, 3), 128, np.uint8)
    assert tilequad.edge_blur(scene(QUAD, background=(128, 128, 128), texture=grey), QUAD) is None


def test_a_patterned_tile_is_found_whole_not_its_centre_motif():
    """Found on real photos: a tile's centre motif (a diamond) is a quadrilateral too, and a
    cleaner one than the model's mask of the whole tile, which is never quite straight.
    The tile is the larger quadrilateral, never a pattern on it."""
    motif = true_mask(np.float32([[600, 240], [830, 420], [600, 600], [370, 420]]))   # 8 % of the photo
    tile = true_mask(QUAD)
    for x, y in [(400, 200), (980, 400), (600, 625), (240, 420)]:    # the bites of a real mask
        cv2.circle(tile.view(np.uint8), (x, y), 28, 0, -1)
    seg = FakeSegmenter(motif, tile)
    found = tilequad.find_tile(scene(QUAD), seg)
    assert found.found is True
    assert np.abs(found.corners * [1200, 900] - QUAD).max() < 4


def cloudy(h, w, mean, amp, scale, seed):
    rng = np.random.default_rng(seed)
    n = cv2.resize(rng.normal(0, 1, (h // scale + 1, w // scale + 1)).astype(np.float32), (w, h),
                   interpolation=cv2.INTER_CUBIC)
    return np.dstack([np.clip(mean + amp * n, 0, 255).astype(np.uint8)] * 3)


def test_a_sharp_edge_between_two_textures_reads_sharp():
    """Found on real photos: veins on the tile and a busy table beside it made every sharp
    photo read as blurred. The edge is the steepest part of the step, not its spread."""
    photo = scene(QUAD, background=(0, 0, 0), texture=cloudy(200, 400, 200, 30, 6, 5))
    ground = cloudy(900, 1200, 70, 30, 10, 6)
    outside = ~true_mask(QUAD)
    photo[outside] = ground[outside]
    assert tilequad.edge_blur(photo, QUAD) < 3.0
    assert tilequad.edge_blur(cv2.GaussianBlur(photo, (0, 0), 3.0), QUAD) > tilequad.BLUR_WARN_PX
