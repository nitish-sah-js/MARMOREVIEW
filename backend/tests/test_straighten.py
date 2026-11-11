"""Straight surface edges (pipeline/straighten.py): wobbly outlines along straight things
(a cabinet base, a wall line) become clean straight anti-aliased edges; curves stay."""
import cv2
import numpy as np

from app.pipeline import straighten

H, W = 400, 600


def _edge_rows(alpha: np.ndarray, x0: int, x1: int) -> np.ndarray:
    """Per column, the sub-pixel row where alpha crosses 0.5 going down (top edge)."""
    out = []
    for x in range(x0, x1):
        col = alpha[:, x]
        y = int(np.argmax(col >= 0.5))
        a, b = col[y - 1], col[y]
        out.append(y - 1 + (0.5 - a) / max(b - a, 1e-6))
    return np.array(out)


def _wobbly_floor(amp=3.0, top=150.0, tilt=0.08):
    """A floor mask whose far edge (a line y = top + tilt * x) wobbles by `amp` px."""
    xs = np.arange(W)
    wob = amp * np.sin(xs / 9.0) + 0.6 * amp * np.sin(xs / 3.7 + 1)
    edge = top + tilt * xs + wob
    ys = np.arange(H)[:, None]
    return (ys >= edge[None, :]), top + tilt * xs


def test_wobbly_straight_edge_becomes_straight():
    mask, true = _wobbly_floor()
    image = np.full((H, W, 3), 128, np.uint8)  # no photo line to snap to: fitted
    before = _edge_rows(mask.astype(np.float32), 50, 550)
    out = straighten.straighten_alpha(mask.astype(np.float32), image)
    after = _edge_rows(out, 50, 550)
    resid_before = before - np.polyval(np.polyfit(np.arange(50, 550), before, 1), np.arange(50, 550))
    resid_after = after - np.polyval(np.polyfit(np.arange(50, 550), after, 1), np.arange(50, 550))
    assert resid_before.std() > 1.5
    assert resid_after.std() < 0.3, resid_after.std()
    assert np.abs(after - true[50:550]).mean() < 1.5  # through the middle of the wobble


def test_edge_snaps_to_the_line_in_the_photo():
    # The labels put the edge 4 px off; the photo shows the real edge (a cabinet base).
    true_top, tilt = 150.0, 0.08
    xs = np.arange(W)
    real = true_top + tilt * xs
    ys = np.arange(H)[:, None]
    image = np.where((ys >= real[None, :])[..., None], 170, 60).astype(np.uint8).repeat(3, -1)
    image = cv2.GaussianBlur(image, (0, 0), 0.8)
    wob = 2.5 * np.sin(xs / 9.0)
    mask = ys >= (real + 4 + wob)[None, :]
    out = straighten.straighten_alpha(mask.astype(np.float32), image)
    after = _edge_rows(out, 50, 550)
    assert np.abs(after - real[50:550]).mean() < 1.0, np.abs(after - real[50:550]).mean()


def test_curved_outline_is_left_alone():
    mask = np.zeros((H, W), np.uint8)
    cv2.circle(mask, (300, 200), 90, 1, -1)
    alpha = mask.astype(np.float32)
    out = straighten.straighten_alpha(alpha, np.full((H, W, 3), 128, np.uint8))
    assert np.abs(out - alpha).sum() < 0.01 * mask.sum()


def test_rectangle_keeps_sharp_corners():
    rng = np.random.default_rng(0)
    mask = np.zeros((H, W), bool)
    mask[100:300, 150:450] = True
    # wobble every side by up to 2 px
    for y in range(100, 300):
        mask[y, 150 - rng.integers(0, 3):150 + rng.integers(0, 3)] = rng.random() < 0.5
    truth = np.zeros((H, W), bool)
    truth[100:300, 150:450] = True
    out = straighten.straighten_alpha(mask.astype(np.float32), np.full((H, W, 3), 128, np.uint8)) >= 0.5
    assert (out ^ truth).sum() < 0.01 * truth.sum()
    assert out[101, 151] and out[298, 448]  # corners still filled


def test_edges_are_anti_aliased_and_soft_alpha_kept_elsewhere():
    mask, _ = _wobbly_floor(amp=2.0)
    alpha = mask.astype(np.float32)
    alpha[300:310, 200:210] = 0.3  # a soft patch away from the edge
    out = straighten.straighten_alpha(alpha, np.full((H, W, 3), 128, np.uint8))
    band = out[120:220, 100:500]
    assert ((band > 0.05) & (band < 0.95)).any()  # partial coverage along the tilted edge
    assert np.allclose(out[300:310, 200:210], 0.3)


def test_no_mask_or_off_switch_is_a_no_op(monkeypatch):
    image = np.full((H, W, 3), 128, np.uint8)
    empty = np.zeros((H, W), np.float32)
    assert (straighten.straighten_alpha(empty, image) == empty).all()
    mask, _ = _wobbly_floor()
    monkeypatch.setenv("MARBLE_STRAIGHTEN", "off")
    alpha = mask.astype(np.float32)
    assert (straighten.straighten_alpha(alpha, image) == alpha).all()


def test_short_piece_beyond_a_notch_joins_the_line():
    # A floor edge along a cabinet base, interrupted by a cup (a notch): the piece left of
    # the cup is shorter than a run on its own but lies on the same line, and is straightened
    # with it; the notch stays.
    xs = np.arange(W)
    wob = 2.5 * np.sin(xs / 7.0)
    edge = 150 + 0.05 * xs + wob
    ys = np.arange(H)[:, None]
    mask = ys >= edge[None, :]
    mask[:, 0:5] = False
    cup = (np.abs(xs - 75)[None, :] < 12) & (ys < edge[None, :] + 25)
    mask &= ~cup
    out = straighten.straighten_alpha(mask.astype(np.float32), np.full((H, W, 3), 128, np.uint8))
    left = _edge_rows(out, 15, 58)
    resid = left - (150 + 0.05 * np.arange(15, 58))
    assert np.abs(resid - resid.mean()).max() < 0.8, np.abs(resid - resid.mean()).max()
    assert (out[165:175, 70:80] < 0.5).all()  # the cup is still cut out
