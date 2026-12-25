"""The countertop training: the export of finished rooms, the test kitchens' draw, the loss
that follows the app's rule, and the gate that decides whether a new label model is used
(docs/superpowers/plans/2026-12-25-countertop-training.md)."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.pipeline import labels

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _script(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ex = _script("export_training")
sc = _script("split_countertop")
ft = _script("finetune_labeler")
bench = _script("benchmark")
KINDS = ("floor", "wall", "countertop")
H, W = 12, 16


def _png(p: Path, img: np.ndarray) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(cv2.imencode(".png", img)[1].tobytes())


def _truth(countertop=True) -> dict:
    t = {k: np.zeros((H, W), bool) for k in KINDS}
    t["wall"][:6] = True
    t["floor"][9:] = True
    if countertop:
        t["countertop"][6:9, 2:14] = True
    return t


def _finished(storage: Path, room: str, truth=None, auto="object", fingerprint=None, scan=None) -> dict:
    """A room as `app/benchmark.py`'s freeze leaves it, with the scan's first labels.
    `auto`: a label map, "object" (the countertop was missed), or None (no training log)."""
    truth = truth or _truth()
    d = storage / "benchmark" / "rooms" / room
    d.mkdir(parents=True)
    (d / "image.jpg").write_bytes(cv2.imencode(".jpg", np.full((H, W, 3), 127, np.uint8))[1].tobytes())
    (d / "geometry.npz").write_bytes(b"depth points")
    for k, m in truth.items():
        _png(d / f"gt_{k}.png", m.astype(np.uint8) * 255)
    if isinstance(auto, str):
        auto = np.full((H, W), 5, np.uint8)
        auto[truth["wall"]], auto[truth["floor"]] = 2, 1
    if auto is not None:
        _png(storage / "training" / room / "auto" / "labels.png", auto)
    if scan is not None:
        p = storage / "scans" / room / "scan.json"
        p.parent.mkdir(parents=True)
        p.write_text(scan, encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({
        "room_id": room, "scan_fingerprint": fingerprint,
        "truth_px": {k: int(m.sum()) for k, m in truth.items()}}), encoding="utf-8")
    return truth


def _labels(out: Path, room: str) -> np.ndarray:
    return cv2.imread(str(out / room / "labels_fixed.png"), cv2.IMREAD_GRAYSCALE)


# ------------------------------------------------------------------ the export

def test_a_finished_room_is_one_label_map():
    auto = np.array([[4, 2, 5, 5, 3, 0]], np.uint8)
    truth = {"floor": np.array([[0, 0, 0, 0, 0, 0]], bool), "wall": np.array([[0, 1, 1, 0, 0, 0]], bool),
             "countertop": np.array([[0, 0, 1, 0, 0, 0]], bool)}
    # a countertop the person left out is ignored; the countertop lies over the wall and over
    # what the scan called an object; the rest is as scanned
    assert ex.room_labels(auto, truth).tolist() == [[255, 2, 4, 5, 3, 0]]


def test_without_automatic_labels_only_the_persons_surfaces_are_taught():
    truth = {"floor": np.array([[1, 0, 0]], bool), "wall": np.array([[0, 1, 0]], bool),
             "countertop": np.array([[0, 0, 0]], bool)}
    assert ex.room_labels(None, truth).tolist() == [[1, 2, 255]]


def test_a_missed_countertop_is_never_taught_as_something_else(tmp_path):
    s = tmp_path / "storage"
    truth = _finished(s, "kitchen1")
    for i in range(2):  # the wall fixes that used to be samples of their own
        d = s / "training" / "kitchen1" / "fixes" / f"fix{i}"
        _png(d / "mask.png", truth["wall"].astype(np.uint8) * 255)
        (d / "meta.json").write_text(json.dumps({"room_id": "kitchen1", "kind": "wall"}), encoding="utf-8")
    out = tmp_path / "out"
    rows = ex.export_finished(s, out)
    assert [(r["room_id"], r["kind"], r["has_labels"]) for r in rows] == [("kitchen1", "room", True)]
    assert (_labels(out, "kitchen1")[truth["countertop"]] == 4).all()
    assert (out / "kitchen1" / "preview.jpg").exists()
    assert ft.load_samples(out)[0]["room_id"] == "kitchen1"  # the fine-tune reads it


def test_a_room_fixed_again_after_saving_is_left_out_and_named(tmp_path, capsys):
    s = tmp_path / "storage"
    _finished(s, "changed1", fingerprint="0" * 40, scan='{"v": 2}')
    _finished(s, "same1", fingerprint=hashlib.sha1(b'{"v": 1}').hexdigest(), scan='{"v": 1}')
    assert [r["room_id"] for r in ex.export_finished(s, tmp_path / "out")] == ["same1"]
    said = capsys.readouterr().out
    assert "changed1" in said and "Save again" in said and "same1" not in said


def test_an_excluded_room_fixed_again_is_named_too(tmp_path, capsys):
    s = tmp_path / "storage"
    _finished(s, "test1", fingerprint="0" * 40, scan='{"v": 2}')
    assert ex.export_finished(s, tmp_path / "out", {"test1"}) == []
    said = capsys.readouterr().out
    assert "test1" in said and "Save again" in said


def test_a_room_without_a_fingerprint_or_a_scan_is_still_exported(tmp_path):
    s = tmp_path / "storage"
    _finished(s, "byscript", fingerprint=None, scan="{}")
    _finished(s, "deleted", fingerprint="0" * 40, auto=None)
    rows = {r["room_id"]: r for r in ex.export_finished(s, tmp_path / "out")}
    assert set(rows) == {"byscript", "deleted"}
    assert rows["byscript"]["has_auto"] and not rows["deleted"]["has_auto"]


def test_an_unfinished_save_is_not_a_sample(tmp_path):
    s = tmp_path / "storage"
    _finished(s, "half")
    (s / "benchmark" / "rooms" / "half" / "meta.json").unlink()
    assert ex.export_finished(s, tmp_path / "out") == []


def test_no_depth_and_no_path_of_this_pc_leaves_with_the_dataset(tmp_path):
    s, out = tmp_path / "storage", tmp_path / "out"
    _finished(s, "kitchen1")
    ex.export_finished(s, out)
    assert not list(out.rglob("*.npz"))
    assert str(tmp_path.name) not in (out / "manifest.jsonl").read_text(encoding="utf-8")


def test_exclude_rooms_may_be_given_twice(tmp_path):
    s, out = tmp_path / "storage", tmp_path / "out"
    for r in ("a1", "b1", "c1"):
        _finished(s, r)
    (tmp_path / "a.json").write_text('["a1"]', encoding="utf-8")
    (tmp_path / "b.json").write_text('{"holdout": ["b1"]}', encoding="utf-8")
    ex.main(["--storage", str(s), "--out", str(out), "--finished",
             "--exclude-rooms", str(tmp_path / "a.json"), "--exclude-rooms", str(tmp_path / "b.json")])
    assert [r["room_id"] for r in ft.load_samples(out)] == ["c1"]


def test_finished_takes_whole_rooms_only(tmp_path):
    with pytest.raises(SystemExit):
        ex.main(["--storage", str(tmp_path), "--finished", "--kind", "countertop"])


# ------------------------------------------------------------------ the test kitchens

def test_missed_is_the_scans_countertop_against_the_persons():
    truth = np.zeros((10, 10), bool)
    truth[:, :6] = True
    auto = np.full((10, 10), 5, np.uint8)
    assert sc.missed(auto, truth) and sc.missed(None, truth)
    auto[:, :3] = 4  # half of it
    assert sc.missed(auto, truth)
    auto[:, :5] = 4
    assert not sc.missed(auto, truth)


def test_the_draw_is_repeatable_and_balanced():
    kitchens = {f"k{i:03}": i < 60 for i in range(100)}
    a = sc.choose(kitchens, [], 20, 20261225)
    assert a == sc.choose(kitchens, [], 20, 20261225) and len(set(a)) == 20
    assert sum(kitchens[r] for r in a) == 12
    assert a != sc.choose(kitchens, [], 20, 1)


def test_photos_of_one_kitchen_stay_on_one_side():
    kitchens = {f"k{i:03}": i < 60 for i in range(100)}
    group = ["k000", "k001", "k099"]
    seen = set()
    for seed in range(50):
        a = sc.choose(kitchens, [group], 20, seed)
        assert len(a) <= 20
        seen.add(sum(r in a for r in group))
    assert seen == {0, 3}


def _old_file(tmp_path, rooms=("old1", "old2"), holdout=("old1",)) -> Path:
    p = tmp_path / "benchmark_holdout.json"
    p.write_text(json.dumps({"rooms": list(rooms), "holdout": list(holdout)}), encoding="utf-8")
    return p


def _draw(tmp_path, *more):
    return ["--storage", str(tmp_path / "storage"), "--out", str(tmp_path / "countertop_holdout.json"),
            "--benchmark-holdout", str(tmp_path / "benchmark_holdout.json"), "--size", "2", *more]


def test_the_draw_takes_new_kitchens_only_and_is_never_drawn_twice(tmp_path):
    s = tmp_path / "storage"
    _old_file(tmp_path)
    for r in ("old1", "old2", *(f"new{i}" for i in range(8))):
        _finished(s, r)
    _finished(s, "bathroom", truth=_truth(countertop=False))
    sc.main(_draw(tmp_path))
    text = (tmp_path / "countertop_holdout.json").read_text(encoding="utf-8")
    h = json.loads(text)
    assert h["rooms"] == [f"new{i}" for i in range(8)]
    assert len(h["holdout"]) == 2 and set(h["holdout"]) <= set(h["rooms"])
    with pytest.raises(SystemExit, match="already drawn"):
        sc.main(_draw(tmp_path, "--seed", "7"))
    assert (tmp_path / "countertop_holdout.json").read_text(encoding="utf-8") == text


def test_the_draw_refuses_a_mistyped_kitchen_and_too_few_rooms(tmp_path):
    s = tmp_path / "storage"
    _old_file(tmp_path)
    for i in range(8):
        _finished(s, f"new{i}")
    (tmp_path / "groups.json").write_text('[["new1", "nwe2"]]', encoding="utf-8")
    with pytest.raises(SystemExit, match="nwe2"):
        sc.main(_draw(tmp_path, "--same-kitchen", str(tmp_path / "groups.json")))
    with pytest.raises(SystemExit, match="third"):
        sc.main([*_draw(tmp_path), "--size", "5"])
    assert not (tmp_path / "countertop_holdout.json").exists()


def test_the_draw_waits_for_a_kitchen_fixed_again_after_saving(tmp_path):
    s = tmp_path / "storage"
    _old_file(tmp_path)
    for i in range(7):
        _finished(s, f"new{i}")
    _finished(s, "changed1", fingerprint="0" * 40, scan='{"v": 2}')
    with pytest.raises(SystemExit, match="changed1"):
        sc.main(_draw(tmp_path))
    assert not (tmp_path / "countertop_holdout.json").exists()


@pytest.mark.parametrize("seed", range(6))
def test_a_new_photo_of_an_old_kitchen_goes_where_the_old_one_is(tmp_path, seed):
    s = tmp_path / "storage"
    _old_file(tmp_path)  # old1 is held out, old2 is trained on
    for r in ("old1", "old2", *(f"new{i}" for i in range(8))):
        _finished(s, r)
    (tmp_path / "groups.json").write_text('[["old1", "new1"], ["new2", "old2"]]', encoding="utf-8")
    sc.main(_draw(tmp_path, "--seed", str(seed), "--same-kitchen", str(tmp_path / "groups.json")))
    held = json.loads((tmp_path / "countertop_holdout.json").read_text(encoding="utf-8"))["holdout"]
    assert "new1" in held and "new2" not in held and len(held) == 2 and "old1" not in held


def test_the_validation_keeps_photos_of_one_kitchen_together(tmp_path):
    f = tmp_path / "countertop_holdout.json"
    f.write_text(json.dumps({"holdout": [], "rooms": [], "groups": [["r01", "r02", "r03"], ["r10", "old2"]]}),
                 encoding="utf-8")
    samples = [{"room_id": f"r{i:02}"} for i in range(40)] + [{"room_id": "old2"}]
    groups = ft.kitchen_groups([tmp_path / "missing.json", f])
    sides = set()
    for pct in range(5, 95, 5):
        train, val = ft.split(samples, pct, groups)
        t, v = ({x["room_id"] for x in side} for side in (train, val))
        assert train and val and len(t) + len(v) == 41
        for g in groups:
            assert set(g) <= t or set(g) <= v
        sides.add("r01" in v)
    assert sides == {True, False}
    assert ft.split(samples, 15) == ft.split(samples, 15, [])


def test_the_fine_tune_leaves_out_both_holdouts(tmp_path):
    old = _old_file(tmp_path)
    new = tmp_path / "countertop_holdout.json"
    new.write_text('{"holdout": ["new1"], "rooms": ["new1", "new2"]}', encoding="utf-8")
    samples = [{"room_id": r} for r in ("old1", "old2", "new1", "new2")]
    assert [s["room_id"] for s in ft.without_holdout(samples, [old, new])] == ["old2", "new2"]
    assert [s["room_id"] for s in ft.without_holdout(samples, old)] == ["old2", "new1", "new2"]
    assert ft.HOLDOUT_FILES == (SCRIPTS / "benchmark_holdout.json", SCRIPTS / "countertop_holdout.json")


def test_new_kitchens_cannot_be_trained_on_before_the_split(tmp_path):
    s, out = tmp_path / "storage", tmp_path / "out"
    old, new = _old_file(tmp_path), tmp_path / "countertop_holdout.json"
    _finished(s, "new1")
    ex.export_finished(s, out)
    args = [str(out), "--out", str(tmp_path / "oneformer-x"), "--holdout", str(old), "--holdout", str(new)]
    with pytest.raises(SystemExit, match="split_countertop.py"):
        ft.main(args)
    new.write_text('{"holdout": [], "rooms": ["new1"]}', encoding="utf-8")
    with pytest.raises(SystemExit, match="collect more"):  # past the check: only too few samples
        ft.main(args)


def test_the_benchmark_scores_the_test_kitchens(tmp_path, monkeypatch):
    p = tmp_path / "countertop_holdout.json"
    monkeypatch.setattr(bench, "COUNTERTOP_HOLDOUT_FILE", p)
    with pytest.raises(SystemExit, match="split_countertop.py"):
        bench.split_rooms("countertop")
    p.write_text('{"holdout": ["new1"], "rooms": ["new1", "new2"]}', encoding="utf-8")
    assert bench.split_rooms("countertop") == {"new1"}
    assert "countertop" in bench.SPLITS


# ------------------------------------------------------------------ the loss and the scores

LUT = labels.class_lut({0: "wall", 1: "cabinet", 2: "counter", 3: "floor"})


def _query(torch, dist: dict, h=2, w=2):
    """One query over every pixel with these class probabilities (the rest: no object)."""
    p = [dist.get(c, 1e-6) for c in range(4)]
    cls = torch.log(torch.tensor([[p + [max(1 - sum(p), 1e-6)]]]))
    return cls, torch.full((1, 1, h, w), 8.0)


def _target(torch, code, h=2, w=2):
    return torch.full((1, h, w), code, dtype=torch.uint8), torch.ones((1, h, w))


def test_the_smooth_rule_becomes_the_apps_rule():
    torch = pytest.importorskip("torch")
    g = torch.Generator().manual_seed(0)
    cls, masks = torch.randn(2, 5, 5, generator=g) * 3, torch.randn(2, 5, 4, 6, generator=g) * 3
    want = labels.query_code_scores(cls, masks, LUT, "top1")
    assert torch.allclose(ft.soft_top1_scores(cls, masks, LUT, beta=200.0), want, atol=1e-3)


def test_the_loss_turns_a_cabinet_into_a_countertop():
    torch = pytest.importorskip("torch")
    cls, masks = _query(torch, {1: 0.80, 2: 0.05})

    def app_code():
        with torch.no_grad():
            return int(labels.query_code_scores(cls, masks, LUT, "top1").argmax(1)[0, 0, 0])

    assert app_code() == labels.OBJECT
    cls.requires_grad_(True)
    t, w = _target(torch, labels.COUNTERTOP)
    opt = torch.optim.Adam([cls], lr=0.1)
    for _ in range(200):
        opt.zero_grad()
        ft.code_loss(cls, masks, LUT, t, w, "top1").backward()
        opt.step()
    assert app_code() == labels.COUNTERTOP


def test_ignored_pixels_do_not_move_the_loss():
    torch = pytest.importorskip("torch")
    cls, masks = torch.log(torch.tensor([[[.7, .1, .1, .05, .05], [.1, .1, .7, .05, .05]]])), torch.ones(1, 2, 2, 2)
    t, w = _target(torch, labels.COUNTERTOP)
    t[0, 0, 0], w[0, 0, 0] = 255, 0
    a = ft.code_loss(cls, masks, LUT, t, w, "top1")
    moved = masks.clone()
    moved[0, 0, 0, 0], moved[0, 1, 0, 0] = 9.0, -9.0
    assert torch.equal(a, ft.code_loss(cls, moved, LUT, t, w, "top1"))
    moved[0, 0, 1, 1] = 9.0  # a taught pixel does move it
    assert not torch.equal(a, ft.code_loss(cls, moved, LUT, t, w, "top1"))


def test_the_sum_folding_still_trains_as_before():
    torch = pytest.importorskip("torch")
    cls, masks = _query(torch, {1: 0.5, 2: 0.3})
    t, w = _target(torch, labels.COUNTERTOP)
    codes = labels.code_scores(labels.semantic_scores(cls, masks), LUT)
    want = -torch.log(codes[0, labels.COUNTERTOP, 0, 0] / codes[0, :, 0, 0].sum())
    assert float(ft.code_loss(cls, masks, LUT, t, w, "sum")) == pytest.approx(float(want), abs=1e-5)


def test_the_task_text_is_given_for_every_photo_of_a_batch():
    torch = pytest.importorskip("torch")
    seen = {}

    class Out:
        class_queries_logits, masks_queries_logits = "c", "m"

    class Lab:
        task_inputs = torch.ones(1, 7)

        def model(self, **kw):
            seen.update(kw)
            return Out()

    assert ft.query_logits(Lab(), torch.zeros(3, 3, 8, 8)) == ("c", "m")
    assert seen["task_inputs"].shape == (3, 7)


def test_a_room_sample_scores_every_kind_in_it(tmp_path):
    s, out = tmp_path / "storage", tmp_path / "out"
    _finished(s, "kitchen1")
    _finished(s, "bathroom", truth=_truth(countertop=False))
    ex.export_finished(s, out)
    samples = {x["room_id"]: x for x in ft.load_samples(out)}

    class Missing:  # right everywhere, but calls every countertop an object
        def label(self, img):
            t = _truth(countertop=False)
            return np.where(t["wall"], 2, np.where(t["floor"], 1, 5)).astype(np.uint8)

    got = ft.evaluate(Missing(), [samples["kitchen1"]])
    assert got["countertop_iou"] == 0 and got["surface_iou"] == pytest.approx(2 / 3)
    got = ft.evaluate(Missing(), [samples["bathroom"]])
    assert np.isnan(got["countertop_iou"]) and got["surface_iou"] == 1


def test_better_asks_for_the_countertop_without_losing_the_rest():
    base = {"pixel_acc": 0.90, "surface_iou": 0.8, "edge_acc": 0.7, "countertop_iou": 0.4}
    assert ft.better(base, {**base, "countertop_iou": 0.6, "edge_acc": 0.69})
    assert not ft.better(base, {**base, "countertop_iou": 0.4})
    assert not ft.better(base, {**base, "countertop_iou": 0.9, "pixel_acc": 0.89})
    none = {**base, "countertop_iou": float("nan")}
    assert ft.better(none, {**none, "edge_acc": 0.8}) and not ft.better(none, none)


# ------------------------------------------------------------------ the gate

NEW_MODEL = "storage/models/oneformer-new"


def _report(split="countertop", model=None, **rooms):
    """room=(floor, wall, countertop iou); countertop None: none there; ("false", iou): only drawn."""
    per = {}
    for r, (f, w, c) in rooms.items():
        kinds = {"floor": {"iou": f, "truth_px": 100}, "wall": {"iou": w, "truth_px": 100}}
        if c == "false":
            kinds["countertop"] = {"iou": 0.0, "truth_px": 0}
        elif c is not None:
            kinds["countertop"] = {"iou": c, "truth_px": 50}
        per[r] = {"kinds": kinds}
    switches = {"MARBLE_SEAM_ENDS": "on", **({"MARBLE_LABEL_MODEL": model} if model else {})}
    return {"rooms": per, "failed": {}, "changed": [], "switches": switches, "split": split,
            "scan_version": 5, "skirting": "none", "depth": "stored"}


OLD = dict(k1=(.92, .80, .10), k2=(.92, .80, .80), bath=(.92, .80, None))
GOOD = {**OLD, "k1": (.92, .80, .70)}


HOLDOUT = {f"h{i}": (.92, .80, None) for i in range(12)}


def _reports(old=OLD, new=GOOD, old_holdout=HOLDOUT, new_holdout=HOLDOUT):
    return ([_report(**old), _report("holdout", **old_holdout)],
            [_report(model=NEW_MODEL, **new), _report("holdout", NEW_MODEL, **new_holdout)])


def _gate(new, old=OLD, **holdout):
    ok, lines = bench.gate(*_reports(old, new, **holdout))
    return ok, "\n".join(lines)


def test_the_gate_passes_a_model_that_finds_more_kitchens():
    ok, said = _gate(GOOD)
    assert ok and "PASS" in said and "1 of 1" in said


def test_no_more_kitchens_found_fails():
    ok, said = _gate(OLD)
    assert not ok and "FAIL" in said and "found" in said


def test_a_kitchen_that_worked_and_dropped_below_0_6_fails():
    ok, said = _gate({**GOOD, "k2": (.92, .80, .55)})
    assert not ok and "k2" in said


def test_a_countertop_in_a_room_without_one_fails():
    ok, said = _gate({**GOOD, "bath": (.92, .80, "false")})
    assert not ok and "bath" in said
    assert _gate({**GOOD, "bath": (.92, .80, "false")}, {**OLD, "bath": (.92, .80, "false")})[0]  # not new


@pytest.mark.parametrize("floor, wall, ok", [(.909, .80, False), (.92, .789, False), (.911, .791, True)])
def test_a_floor_or_wall_may_fall_by_at_most_0_01(floor, wall, ok):
    assert _gate({k: (floor, wall, c) for k, (_, _, c) in GOOD.items()})[0] is ok


def test_a_fall_in_one_split_is_not_hidden_by_the_other():
    ok, said = _gate(GOOD, new_holdout={k: (.90, .80, None) for k in HOLDOUT})
    assert not ok and "holdout" in said and "floor" in said


def test_found_countertops_that_get_much_worse_fail():
    old = {"k0": (.92, .80, .10), **{f"k{i}": (.92, .80, .95) for i in range(1, 11)}}
    new = {"k0": (.92, .80, .61), **{f"k{i}": (.92, .80, .61) for i in range(1, 11)}}
    ok, said = _gate(new, old)
    assert not ok and "0.950 -> 0.610" in said
    assert _gate({**old, "k0": (.92, .80, .61), "k1": (.92, .80, .75)}, old)[0]  # one a little worse


def test_a_room_that_failed_or_is_missing_in_one_run_fails():
    ok, said = _gate({k: v for k, v in GOOD.items() if k != "bath"})
    assert not ok and "bath" in said
    old, new = _reports()
    new[0]["failed"], _ = {"bath": "scan status unavailable"}, new[0]["rooms"].pop("bath")
    ok, lines = bench.gate(old, new)
    assert not ok and "bath" in "\n".join(lines)


def test_a_test_room_fixed_again_after_saving_fails():
    old, new = _reports()
    new[0]["changed"] = ["k2"]
    ok, lines = bench.gate(old, new)
    assert not ok and any("k2" in x and "Save again" in x for x in lines)


def test_the_kitchens_are_counted_over_both_splits():
    ok, said = _gate(GOOD, old_holdout={"x": (.9, .9, .9)}, new_holdout={"x": (.9, .9, .2)})
    assert not ok and "x" in said


def test_the_gate_wants_the_test_kitchens_and_the_holdout():
    old, new = _reports()
    for i, j in ((0, 1), (1, 2)):
        with pytest.raises(SystemExit, match="countertop.*holdout"):
            bench.gate(old[i:j], new[i:j])
    for split in ("all", "tuning"):
        o, n = _reports()
        o[1]["split"] = n[1]["split"] = split
        with pytest.raises(SystemExit, match="countertop.*holdout"):
            bench.gate(o, n)
    assert bench.gate(old[::-1], new[::-1])[0]  # in any order


def test_the_gate_names_both_models_and_refuses_a_mix_up():
    old, new = _reports()
    said = "\n".join(bench.gate(old, new)[1])
    assert NEW_MODEL in said and "built-in" in said
    with pytest.raises(SystemExit, match="wrong way round"):
        bench.gate(new, old)
    two = copy.deepcopy(new)
    two[1]["switches"]["MARBLE_LABEL_MODEL"] = "storage/models/oneformer-b"
    with pytest.raises(SystemExit, match="oneformer-b"):
        bench.gate(old, two)
    with pytest.raises(SystemExit, match="same model"):
        bench.gate(new, new)


def test_reports_with_other_switches_are_refused():
    old, new = _reports()
    new[0]["switches"]["MARBLE_PUBLIC_URL"] = "https://elsewhere.example"  # says nothing about the scan
    assert bench.gate(old, new)[0]
    other = copy.deepcopy(new)
    other[0]["switches"]["MARBLE_SEAM_ENDS"] = "off"
    with pytest.raises(SystemExit, match="MARBLE_SEAM_ENDS"):
        bench.gate(old, other)
    with pytest.raises(SystemExit, match="split"):
        bench.gate(old, new[::-1])


def test_the_gates_exit_code_says_the_verdict(tmp_path):
    def files(name, reports):
        paths = [tmp_path / f"{name}{i}.json" for i in range(2)]
        for p, r in zip(paths, reports):
            p.write_text(json.dumps(r), encoding="utf-8")
        return map(str, paths)

    def args(old, new):
        return [x for o, n in zip(files("old", old), files("new", new)) for x in ("--gate", o, n)]

    bench.main(args(*_reports()))
    with pytest.raises(SystemExit) as e:
        bench.main(args(*_reports(new=OLD)))
    assert e.value.code == 1
