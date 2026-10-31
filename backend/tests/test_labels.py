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


class _OomModel:
    """Stands in for SegFormer: raises CUDA OOM `fails` times while not on the CPU."""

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
    lab = labels.SegformerLabeler.__new__(labels.SegformerLabeler)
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
    # Dense reference: class scores summed per code, interpolated to full size at once, argmax.
    scores = labels.semantic_scores(cls, low["m"])
    lut = labels.class_lut(id2label)
    codes = torch.stack([scores[:, lut == c].sum(1) for c in range(6)], 1)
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
    assert labels.labeler_class("nvidia/segformer-b5-finetuned-ade-640-640") is labels.SegformerLabeler


def test_failed_model_falls_back_to_segformer(monkeypatch):
    made = []

    class Broken:
        def __init__(self, model_id):
            raise OSError("no weights")

    class Fine:
        name = "segformer"

        def __init__(self, model_id):
            made.append(model_id)

        def label(self, image_bgr):
            return np.zeros(image_bgr.shape[:2], np.uint8)

    monkeypatch.setenv("MARBLE_LABELER", "auto")
    monkeypatch.setattr(labels, "_labeler", None)
    monkeypatch.setattr(labels, "_failed", False)
    monkeypatch.setattr(labels, "LABEL_MODEL_ID", labels.MASK2FORMER_ID)
    monkeypatch.setattr(labels, "Mask2FormerLabeler", Broken)
    monkeypatch.setattr(labels, "SegformerLabeler", Fine)
    lab = labels.get_labeler()
    assert isinstance(lab, Fine) and made == [labels.SEGFORMER_ID]


def test_model_failing_its_first_forward_falls_back_to_segformer(monkeypatch):
    made = []

    class LoadsButBreaks:
        def __init__(self, model_id):
            made.append(model_id)

        def label(self, image_bgr):
            raise TypeError("unexpected keyword argument (stub)")

    class Fine(LoadsButBreaks):
        def label(self, image_bgr):
            return np.zeros(image_bgr.shape[:2], np.uint8)

    monkeypatch.setattr(labels, "OneFormerLabeler", LoadsButBreaks)
    monkeypatch.setattr(labels, "SegformerLabeler", Fine)
    lab = labels._load_labeler(labels.ONEFORMER_ID)
    assert isinstance(lab, Fine) and made == [labels.ONEFORMER_ID, labels.SEGFORMER_ID]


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
