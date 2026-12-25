"""scripts/finetune_labeler.py on a tiny randomly initialised Mask2Former (no downloads)."""
import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

pytest.importorskip("transformers")


def _module():
    p = Path(__file__).resolve().parents[1] / "scripts" / "finetune_labeler.py"
    spec = importlib.util.spec_from_file_location("finetune_labeler", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tiny_mask2former(path: Path) -> None:
    """A randomly initialised Mask2Former a few MB big: the architecture only, no weights."""
    from transformers import Mask2FormerConfig, Mask2FormerForUniversalSegmentation, SwinConfig

    names = ["wall", "floor", "ceiling", "countertop", "chair", "sky"]
    cfg = Mask2FormerConfig(
        backbone_config=SwinConfig(embed_dim=32, depths=[1, 1, 1, 1], num_heads=[1, 1, 1, 1], window_size=4,
                                   out_features=["stage1", "stage2", "stage3", "stage4"]),
        feature_size=32, mask_feature_size=32, hidden_dim=32, encoder_feedforward_dim=32, dim_feedforward=32,
        encoder_layers=1, decoder_layers=2, num_attention_heads=1, num_queries=4, common_stride=4,
        num_labels=len(names), id2label=dict(enumerate(names)), label2id={n: i for i, n in enumerate(names)})
    Mask2FormerForUniversalSegmentation(cfg).save_pretrained(path)


def _dataset(root: Path, rooms: int = 3) -> Path:
    """An export_training-style dataset: floor below, wall above, one fix per room."""
    rows = []
    for r in range(rooms):
        name = f"fix-{r}"
        d = root / name
        d.mkdir(parents=True)
        img = np.zeros((96, 128, 3), np.uint8)
        img[:50] = (200, 200, 200)
        img[50:] = (60, 90, 140)
        target = np.full((96, 128), 2, np.uint8)  # WALL
        target[50:] = 1  # FLOOR
        target[50:54, :20] = 255
        cv2.imwrite(str(d / "image.jpg"), img)
        cv2.imwrite(str(d / "labels_fixed.png"), target)
        rows.append({"sample": name, "room_id": f"room{r}", "kind": "floor", "has_labels": True})
    (root / "manifest.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows), encoding="utf-8")
    return root


def test_finetune_tiny_model_end_to_end(tmp_path):
    from app.pipeline import labels

    ft = _module()
    base = tmp_path / "tiny-mask2former"
    _tiny_mask2former(base)
    data = _dataset(tmp_path / "data")
    out = tmp_path / "mask2former-tuned"
    report = ft.main([str(data), "--base", str(base), "--out", str(out), "--epochs", "2", "--crop", "64",
                      "--min-samples", "1", "--accum", "1", "--lr", "1e-3", "--device", "cpu"])
    assert report["train"] == 2 and report["validation"] == 1
    assert len(report["losses"]) == 2 and all(np.isfinite(report["losses"]))
    assert set(report["base_scores"]) == {"pixel_acc", "surface_iou", "edge_acc", "countertop_iou"}
    assert (out / "report.json").exists() and (out / "train.log").exists()
    # The saved model loads and labels as the app would load it.
    lab = labels.labeler_class(str(out))(str(out))
    assert lab.label(np.zeros((64, 80, 3), np.uint8)).shape == (64, 80)


def test_finetune_refuses_too_few_samples(tmp_path):
    ft = _module()
    base = tmp_path / "tiny-mask2former"
    _tiny_mask2former(base)
    with pytest.raises(SystemExit, match="collect more fixes"):
        ft.main([str(_dataset(tmp_path / "data")), "--base", str(base), "--out", str(tmp_path / "mask2former-o")])


def test_finetune_refuses_a_base_the_app_cannot_run(tmp_path):
    ft = _module()
    with pytest.raises(SystemExit, match="OneFormer or Mask2Former"):
        ft.main([str(_dataset(tmp_path / "data")), "--base", "nvidia/segformer-b5-finetuned-ade-640-640",
                 "--out", str(tmp_path / "o")])


def test_split_by_room_and_metrics():
    ft = _module()
    samples = [{"room_id": f"r{i % 4}", "sample": str(i)} for i in range(8)]
    train, val = ft.split(samples, 15)
    assert {s["room_id"] for s in train}.isdisjoint({s["room_id"] for s in val})
    assert len({s["room_id"] for s in val}) == 1 and len(train) + len(val) == 8
    assert ft.split(samples[:1], 15) == (samples[:1], [])

    target = np.array([[2, 2, 1, 1], [2, 255, 1, 1]], np.uint8)
    pred = np.array([[2, 1, 1, 1], [2, 1, 1, 1]], np.uint8)
    m = ft.sample_metrics(pred, target, code=1, edge_px=0)
    assert m["pixel_acc"] == pytest.approx(6 / 7)
    assert m["surface_iou"] == pytest.approx(4 / 5)
    # The only edge is (0,1)|(0,2) (edges touching the 255 pixel don't count): one right.
    assert m["edge_acc"] == pytest.approx(1 / 2)
