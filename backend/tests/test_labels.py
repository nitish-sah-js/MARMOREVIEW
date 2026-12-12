import threading
import types

import numpy as np
import pytest

from app.pipeline import labels


def test_class_lut_maps_names():
    lut = labels.class_lut({
        0: "wall", 3: "floor", 5: "ceiling", 28: "rug", 70: "countertop",
        2: "sky", 73: "kitchen island", 14: "door;double;door",
    })
    assert lut.dtype == np.uint8 and len(lut) == 74
    assert lut[0] == labels.WALL
    assert lut[3] == labels.FLOOR
    assert lut[5] == labels.CEILING
    assert lut[28] == labels.OBJECT
    assert lut[70] == labels.COUNTERTOP
    assert lut[73] == labels.COUNTERTOP
    assert lut[2] == labels.OTHER
    assert lut[14] == labels.OBJECT


def test_labeler_off(monkeypatch):
    monkeypatch.setenv("MARBLE_LABELER", "off")
    monkeypatch.setattr(labels, "_labeler", None)
    monkeypatch.setattr(labels, "_failed", False)
    assert labels.get_labeler() is None


def test_upsampled_argmax_matches_full_interpolation():
    torch = pytest.importorskip("torch")
    g = torch.Generator().manual_seed(0)
    logits = torch.randn(1, 12, 20, 27, generator=g)
    h, w = 157, 211
    full = torch.nn.functional.interpolate(logits, size=(h, w), mode="bilinear", align_corners=False)
    expect = full.argmax(1)[0].numpy()
    got = labels.upsampled_argmax(logits, h, w, rows=16)
    assert got.shape == (h, w)
    assert (got != expect).mean() < 1e-3


class _PerPixelLabeler(labels._Labeler):
    """A labeller whose model gives per-pixel class logits (no queries)."""

    name = "per-pixel"

    def _scores(self, x):
        return self.model(pixel_values=x).logits.float().softmax(1)


class _OomModel:
    """A per-pixel model: raises CUDA OOM `fails` times while not on the CPU."""

    def __init__(self, torch, fails):
        self.torch, self.fails = torch, fails
        self.on, self.dtype, self.moves, self.calls = "gpu", torch.float16, [], []

    def to(self, device, dtype=None):
        self.moves.append(str(device))
        self.on = str(device)
        if dtype is not None:
            self.dtype = dtype
        return self

    def __call__(self, pixel_values):
        self.calls.append(self.on)
        if self.on != "cpu" and self.fails > 0:
            self.fails -= 1
            raise self.torch.cuda.OutOfMemoryError("CUDA out of memory (stub)")
        n, _, h, w = pixel_values.shape
        logits = self.torch.zeros(n, 3, h // 4, w // 4)
        logits[:, 2] = 1.0
        return types.SimpleNamespace(logits=logits)


def _stub_labeler(torch, fails):
    lab = _PerPixelLabeler.__new__(_PerPixelLabeler)
    # "meta" stands in for the GPU: tensors move there without a real device.
    lab.torch, lab.device, lab.dtype = torch, "meta", torch.float16
    lab.model, lab._on = _OomModel(torch, fails), "meta"
    lab.model.on = "meta"
    lab.lut = np.array([labels.OTHER, labels.FLOOR, labels.WALL], np.uint8)
    lab._lock = threading.Lock()
    return lab


def test_label_oom_retries_on_gpu():
    torch = pytest.importorskip("torch")
    lab = _stub_labeler(torch, fails=1)
    out = lab.label(np.zeros((64, 96, 3), np.uint8))
    assert out.shape == (64, 96) and (out == labels.WALL).all()
    assert lab.model.calls == ["meta", "meta"]  # retried once on the GPU
    assert "cpu" not in lab.model.moves


def test_label_oom_falls_back_to_cpu_for_one_call():
    torch = pytest.importorskip("torch")
    lab = _stub_labeler(torch, fails=2)
    out = lab.label(np.zeros((64, 96, 3), np.uint8))
    assert (out == labels.WALL).all()
    assert lab.model.calls == ["meta", "meta", "cpu"]
    assert lab.model.on == "meta" and lab.device == "meta"  # back on the GPU afterwards
    lab.label(np.zeros((64, 96, 3), np.uint8))
    assert lab.model.calls[-1] == "meta"  # the next photo runs on the GPU again


def test_semantic_scores_is_class_probability_times_mask_probability():
    torch = pytest.importorskip("torch")
    g = torch.Generator().manual_seed(1)
    cls = torch.randn(1, 5, 4 + 1, generator=g)  # 5 queries, 4 classes + "no object"
    masks = torch.randn(1, 5, 6, 7, generator=g)
    got = labels.semantic_scores(cls, masks)
    assert got.shape == (1, 4, 6, 7)
    p_cls = cls.softmax(-1)[..., :-1]
    p_mask = masks.sigmoid()
    expect = torch.zeros(1, 4, 6, 7)
    for q in range(5):
        expect += p_cls[:, q, :, None, None] * p_mask[:, q, None]
    assert torch.allclose(got, expect, atol=1e-6)


class _QueryModel:
    """Stands in for Mask2Former / OneFormer: per-query class logits and mask logits
    at a quarter of the input size."""

    def __init__(self, torch, class_logits, mask_fn):
        self.torch, self.class_logits, self.mask_fn = torch, class_logits, mask_fn
        self.inputs = []

    def to(self, device, dtype=None):
        return self

    def __call__(self, pixel_values, **kw):
        self.inputs.append((tuple(pixel_values.shape), sorted(kw)))
        n, _, h, w = pixel_values.shape
        return types.SimpleNamespace(class_queries_logits=self.class_logits,
                                     masks_queries_logits=self.mask_fn(h // 4, w // 4))


def _query_labeler(torch, model, id2label):
    lab = labels.Mask2FormerLabeler.__new__(labels.Mask2FormerLabeler)
    lab.torch, lab.device, lab.dtype = torch, "cpu", torch.float32
    lab.model, lab._on = model, "cpu"
    lab.lut = labels.class_lut(id2label)
    lab._lock = threading.Lock()
    return lab


def test_query_labeler_maps_classes_to_codes():
    torch = pytest.importorskip("torch")
    # Query 0 says "floor" on the bottom half, query 1 "wall" on the top, query 2 "sofa"
    # on a right-hand block; class ids 0 wall, 1 floor, 2 sofa (+ "no object").
    cls = torch.full((1, 3, 4), -10.0)
    cls[0, 0, 1] = cls[0, 1, 0] = cls[0, 2, 2] = 10.0

    def masks(h, w):
        m = torch.full((1, 3, h, w), -10.0)
        m[0, 0, h // 2:] = 10.0
        m[0, 1, :h // 2] = 10.0
        m[0, 2, h // 4:, 3 * w // 4:] = 20.0
        return m

    lab = _query_labeler(torch, _QueryModel(torch, cls, masks), {0: "wall", 1: "floor", 2: "sofa"})
    out = lab.label(np.zeros((480, 640, 3), np.uint8))
    assert out.shape == (480, 640) and out.dtype == np.uint8
    assert (out[300:, :400] == labels.FLOOR).all()
    assert (out[:100, :400] == labels.WALL).all()
    assert (out[200:, 520:] == labels.OBJECT).all()


def test_query_labeler_banded_matches_dense_reference():
    torch = pytest.importorskip("torch")
    g = torch.Generator().manual_seed(2)
    cls = torch.randn(1, 8, 6 + 1, generator=g) * 3
    low = {}

    def masks(h, w):
        low["m"] = torch.randn(1, 8, h, w, generator=g) * 4
        return low["m"]

    id2label = {i: n for i, n in enumerate(["wall", "floor", "ceiling", "countertop", "sofa", "sky"])}
    lab = _query_labeler(torch, _QueryModel(torch, cls, masks), id2label)
    h, w = 157, 211
    out = lab.label(np.zeros((h, w, 3), np.uint8))
    # Dense reference: the same code scores, interpolated to full size at once, argmax.
    lut = labels.class_lut(id2label)
    codes = labels.query_code_scores(cls, low["m"], lut, lab.rule)
    full = torch.nn.functional.interpolate(codes, size=(h, w), mode="bilinear", align_corners=False)
    expect = full.argmax(1)[0].numpy()
    assert out.shape == (h, w)
    assert (out != expect).mean() < 1e-3


def test_oneformer_passes_the_semantic_task():
    torch = pytest.importorskip("torch")
    cls = torch.zeros(1, 2, 3)
    model = _QueryModel(torch, cls, lambda h, w: torch.zeros(1, 2, h, w))
    lab = labels.OneFormerLabeler.__new__(labels.OneFormerLabeler)
    lab.torch, lab.device, lab.dtype = torch, "cpu", torch.float32
    lab.model, lab._on = model, "cpu"
    lab.lut = labels.class_lut({0: "wall", 1: "floor"})
    lab._lock = threading.Lock()
    lab.task_inputs = torch.zeros(1, 77, dtype=torch.long)
    lab.label(np.zeros((64, 96, 3), np.uint8))
    assert model.inputs[0][1] == ["task_inputs"]


def test_labeler_class_by_checkpoint_id():
    assert labels.labeler_class("facebook/mask2former-swin-large-ade-semantic") is labels.Mask2FormerLabeler
    assert labels.labeler_class("shi-labs/oneformer_ade20k_swin_large") is labels.OneFormerLabeler


@pytest.mark.parametrize("model_id", ["nvidia/segformer-b5-finetuned-ade-640-640",
                                      "somebody/some-ade20k-checkpoint"])
def test_a_checkpoint_of_another_family_is_refused(model_id):
    """SegFormer is non-commercial and was removed: neither its id nor an unknown one
    is taken as a model the app can run."""
    with pytest.raises(ValueError, match="OneFormer or Mask2Former"):
        labels.labeler_class(model_id)
    assert labels._load_labeler(model_id) is None


def test_segformer_is_gone():
    assert not hasattr(labels, "SegformerLabeler") and not hasattr(labels, "SEGFORMER_ID")


def test_semantic_scores_of_half_precision_logits_are_float32():
    torch = pytest.importorskip("torch")
    g = torch.Generator().manual_seed(3)
    cls = torch.randn(1, 5, 4 + 1, generator=g)
    masks = torch.randn(1, 5, 6, 7, generator=g)
    got = labels.semantic_scores(cls.half(), masks.half())
    assert got.dtype == torch.float32
    assert torch.allclose(got, labels.semantic_scores(cls, masks), atol=5e-3)


def test_code_scores_sum_classes_of_one_code():
    torch = pytest.importorskip("torch")
    # Pixel 0: wall 0.4 beats each object class (0.3, 0.3), but OBJECT as a whole (0.6)
    # wins; pixel 1: floor 0.7 wins.
    probs = torch.tensor([[0.4, 0.1], [0.0, 0.7], [0.3, 0.1], [0.3, 0.1]]).view(1, 4, 1, 2)
    lut = labels.class_lut({0: "wall", 1: "floor", 2: "sofa", 3: "box"})
    codes = labels.code_scores(probs, lut)
    assert codes.shape == (1, 6, 1, 2)
    assert torch.allclose(codes[0, labels.OBJECT, 0], torch.tensor([0.6, 0.2]))
    assert labels.upsampled_argmax(codes, 1, 2).tolist() == [[labels.OBJECT, labels.FLOOR]]


def _query_scores(torch, rows):
    """Class logits and mask logits for a few queries.

    `rows` is (query, {class id: probability}); what is left of each query goes to
    the "no object" class, so the probabilities are the ones the model would
    give (the app drops that class).
    """
    n_q = len(rows)
    n_c = 4
    cls = torch.full((1, n_q, n_c + 1), -20.0)
    for q, dist in rows:
        for c, p in dist.items():
            cls[0, q, c] = torch.log(torch.tensor(float(p)))
        cls[0, q, n_c] = torch.log(torch.tensor(max(1.0 - sum(dist.values()), 1e-12)))
    masks = torch.full((1, n_q, 1, 1), 20.0)  # every query covers every pixel
    return cls, masks


def test_top1_folding_lets_a_counter_win_over_a_cabinet():
    """A query that is 58% "counter" and 21% "cabinet" votes for the counter.

    With the summed folding the cabinet share would land in the object bucket,
    which sums a hundred class probabilities and always wins - that is why a
    kitchen counter was never recognised as one.
    """
    torch = pytest.importorskip("torch")
    lut = labels.class_lut({0: "wall", 1: "cabinet", 2: "counter", 3: "floor"})
    cls, masks = _query_scores(torch, [
        (0, {2: 0.58, 1: 0.21}),   # a counter query that also says cabinet
        (1, {1: 0.55, 2: 0.10}),   # a cabinet query that also says counter
    ])
    codes = labels.query_code_scores(cls, masks, lut, "top1")
    got = labels.upsampled_argmax(codes, 1, 1)[0, 0]
    assert got == labels.COUNTERTOP
    # with the summed folding the object bucket takes the cabinet share and wins
    summed = labels.query_code_scores(cls, masks, lut, "sum")
    assert labels.upsampled_argmax(summed, 1, 1)[0, 0] == labels.OBJECT


def test_top1_folding_keeps_an_object_beating_a_wall():
    """The property the app relies on: an object split between "box" and "cabinet"
    still beats a slightly stronger "wall"."""
    torch = pytest.importorskip("torch")
    lut = labels.class_lut({0: "wall", 1: "cabinet", 2: "box", 3: "floor"})
    cls, masks = _query_scores(torch, [
        (0, {0: 0.45}),   # a wall
        (1, {1: 0.30}),   # a cabinet
        (2, {2: 0.28}),   # a box
    ])
    codes = labels.query_code_scores(cls, masks, lut, "top1")
    got = labels.upsampled_argmax(codes, 1, 1)[0, 0]
    assert got == labels.OBJECT


def test_sum_folding_is_the_old_behaviour():
    """With queries that do not hedge, both rules agree - and the object bucket
    gets both object classes, as it always did."""
    torch = pytest.importorskip("torch")
    lut = labels.class_lut({0: "wall", 1: "cabinet", 2: "box", 3: "floor"})
    cls, masks = _query_scores(torch, [
        (0, {0: 0.45}),
        (1, {1: 0.30}),
        (2, {2: 0.28}),
    ])
    summed = labels.query_code_scores(cls, masks, lut, "sum")
    top1 = labels.query_code_scores(cls, masks, lut, "top1")
    # the summed folding gives the object bucket both object classes
    assert float(summed[0, labels.OBJECT].sum()) == pytest.approx(0.58, abs=1e-3)
    assert float(top1[0, labels.OBJECT].sum()) == pytest.approx(0.58, abs=1e-3)


def test_folding_rule_reads_the_environment(monkeypatch):
    monkeypatch.delenv("MARBLE_LABEL_FOLDING", raising=False)
    assert labels.folding_rule() == "top1"
    monkeypatch.setenv("MARBLE_LABEL_FOLDING", "sum")
    assert labels.folding_rule() == "sum"


def test_top1_folding_of_a_per_pixel_model():
    """A model without queries: its best class per pixel decides."""
    torch = pytest.importorskip("torch")
    # pixel 0: wall 0.4, cabinet 0.3, box 0.3 -> the wall (the object loses)
    # pixel 1: cabinet 0.6, counter 0.4 -> the cabinet
    probs = torch.tensor([[0.4, 0.0], [0.3, 0.6], [0.3, 0.0], [0.0, 0.4]]).view(1, 4, 1, 2)
    lut = labels.class_lut({0: "wall", 1: "cabinet", 2: "box", 3: "counter"})
    codes = labels.code_scores(probs, lut, "top1")
    assert codes.shape == (1, 6, 1, 2)
    assert labels.upsampled_argmax(codes, 1, 2).tolist() == [[labels.WALL, labels.OBJECT]]


def test_label_full_gives_the_same_codes_and_each_pixels_class():
    """`label_full` is `label` plus the class of every pixel: the class among its
    code's classes (a "sink" pixel is an object, and a fixture; a "shelf" pixel is
    an object a worktop may hide behind)."""
    torch = pytest.importorskip("torch")
    # query 0 "floor" on the bottom half, query 1 "wall" on top, query 2 "sink" and
    # query 3 "shelf" on two blocks; class ids 0 wall, 1 floor, 2 sink, 3 shelf
    cls = torch.full((1, 4, 5), -10.0)
    cls[0, 0, 1] = cls[0, 1, 0] = cls[0, 2, 2] = cls[0, 3, 3] = 10.0

    def masks(h, w):
        m = torch.full((1, 4, h, w), -10.0)
        m[0, 0, h // 2:] = 10.0
        m[0, 1, :h // 2] = 10.0
        m[0, 2, h // 4:, 3 * w // 4:] = 20.0
        m[0, 3, h // 4:, : w // 4] = 20.0
        return m

    id2label = {0: "wall", 1: "floor", 2: "sink", 3: "shelf"}
    lab = _query_labeler(torch, _QueryModel(torch, cls, masks), id2label)
    lab.model.config = types.SimpleNamespace(id2label={str(k): v for k, v in id2label.items()})
    plain = lab.label(np.zeros((480, 640, 3), np.uint8))
    codes, hints = lab.label_full(np.zeros((480, 640, 3), np.uint8))
    assert np.array_equal(codes, plain)
    assert hints.classes.shape == (480, 640)
    assert (hints.classes[200:, 520:] == 2).all() and hints.fixtures[200:, 520:].all()
    assert (hints.classes[200:, :120] == 3).all() and hints.worktop_like[200:, :120].all()
    assert not hints.fixtures[200:, :120].any() and not hints.worktop_like[:100].any()


def test_class_names_match_any_synonym():
    """ADE20K's trash can is "ashcan, trash can, ...": its first name alone misses it."""
    ids = labels.class_ids({7: "ashcan, trash can, garbage can", 8: "sofa, couch", 9: "sink"},
                           labels.FIXTURE_NAMES)
    assert list(ids) == [7, 9]


# ---------------------------------------------------------------- no fallback model
# A label model that fails to load or to run means no labeller (the scan says
# "unavailable"): nothing else is tried. The old fallback, SegFormer, was
# non-commercial and is gone, and with it the switch that locked it out.


class _Made:
    """Stub labellers that record what was built and what was run."""

    def __init__(self):
        self.built: list[tuple[str, str]] = []
        self.ran: list[str] = []

    def broken(self, tag):
        made = self

        class Broken:
            name = tag

            def __init__(self, model_id):
                made.built.append((tag, model_id))
                raise OSError("no weights")

        return Broken

    def fine(self, tag):
        made = self

        class Fine:
            name = tag

            def __init__(self, model_id):
                made.built.append((tag, model_id))

            def label(self, image_bgr):
                made.ran.append(tag)
                return np.zeros(image_bgr.shape[:2], np.uint8)

        return Fine

    def loads_but_breaks(self, tag):
        made = self

        class LoadsButBreaks:
            name = tag

            def __init__(self, model_id):
                made.built.append((tag, model_id))

            def label(self, image_bgr):
                raise TypeError("unexpected keyword argument (stub)")

        return LoadsButBreaks


def _fresh_singleton(monkeypatch, model_id):
    monkeypatch.setenv("MARBLE_LABELER", "auto")
    monkeypatch.setattr(labels, "_labeler", None)
    monkeypatch.setattr(labels, "_failed", False)
    monkeypatch.setattr(labels, "LABEL_MODEL_ID", model_id)


def _only(monkeypatch, made, broken_tag):
    """Every labeller class a stub: the one named `broken_tag` fails, the other works."""
    monkeypatch.setattr(labels, "Mask2FormerLabeler",
                        made.broken("mask2former") if broken_tag == "mask2former" else made.fine("mask2former"))
    monkeypatch.setattr(labels, "OneFormerLabeler",
                        made.broken("oneformer") if broken_tag == "oneformer" else made.fine("oneformer"))


@pytest.mark.parametrize("switch", [None, "on", "off"])
def test_a_failed_model_gives_no_labeler_and_nothing_else_is_tried(monkeypatch, switch):
    """The old `MARBLE_LABEL_FALLBACK` changes nothing, whatever it says."""
    made = _Made()
    if switch is None:
        monkeypatch.delenv("MARBLE_LABEL_FALLBACK", raising=False)
    else:
        monkeypatch.setenv("MARBLE_LABEL_FALLBACK", switch)
    _fresh_singleton(monkeypatch, labels.MASK2FORMER_ID)
    _only(monkeypatch, made, "mask2former")
    assert labels.get_labeler() is None
    assert made.built == [("mask2former", labels.MASK2FORMER_ID)] and made.ran == []


def test_a_model_failing_its_first_forward_gives_no_labeler(monkeypatch):
    made = _Made()
    monkeypatch.setattr(labels, "OneFormerLabeler", made.loads_but_breaks("oneformer"))
    monkeypatch.setattr(labels, "Mask2FormerLabeler", made.fine("mask2former"))
    assert labels._load_labeler(labels.ONEFORMER_ID) is None
    assert made.built == [("oneformer", labels.ONEFORMER_ID)]


def test_a_working_chosen_model_is_the_labeler(monkeypatch):
    made = _Made()
    _only(monkeypatch, made, "mask2former")
    lab = labels._load_labeler(labels.ONEFORMER_ID)
    assert lab is not None and lab.name == "oneformer"
    assert made.built == [("oneformer", labels.ONEFORMER_ID)]


def test_a_refused_checkpoint_through_get_labeler(monkeypatch):
    made = _Made()
    _fresh_singleton(monkeypatch, "nvidia/segformer-b5-finetuned-ade-640-640")
    _only(monkeypatch, made, "none")
    assert labels.get_labeler() is None
    assert made.built == []


# The scan through the API: a failing chosen model means "unavailable".
from .test_api import _jpg, client  # noqa: E402,F401  (the API tests' own client)


def test_a_failed_model_makes_the_scan_unavailable_through_the_api(client, monkeypatch):
    from app.pipeline import depth

    from . import synthetic as syn

    s = syn.Scene(pitch_deg=25, yaw_deg=10)

    class _StubEstimator:
        name = "stub"

        def estimate(self, image_bgr, focal_px=None):
            return s.geometry(stride=4)

    made = _Made()
    _fresh_singleton(monkeypatch, labels.MASK2FORMER_ID)
    _only(monkeypatch, made, "mask2former")
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator())
    r = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(s.image), "image/jpeg")})
    assert r.status_code == 200, r.text
    room = r.json()
    assert room["scan"] == {"status": "unavailable", "surfaces": []}
    assert client.get(f"/api/rooms/{room['id']}/scan").json() == {"status": "unavailable", "surfaces": []}
    assert made.built == [("mask2former", labels.MASK2FORMER_ID)] and made.ran == []
