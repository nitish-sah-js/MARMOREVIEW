"""The real-room benchmark (scripts/benchmark.py): its numbers and its stage attribution,
and the admin's "This room is correct" button (`/api/admin/benchmark/{room_id}`)."""
import dataclasses
import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from app import benchmark, storage
from app.pipeline import labels, objects, scan
from app.pipeline.labels import FLOOR, OBJECT, WALL

from .people import admin, anonymous, seller
from .synthetic import Scene

_spec = importlib.util.spec_from_file_location(
    "benchmark", Path(__file__).resolve().parents[1] / "scripts" / "benchmark.py")
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)

COUNTER = (-1500.0, 1500.0, 2600.0, 3200.0, 500.0)


@pytest.fixture(scope="module")
def kitchen():
    s = Scene(yaw_deg=30, side_wall_x=-2000.0, counter=COUNTER, size=(800, 600))
    geo = s.geometry(stride=4)
    return s, geo, scan.scan_room(s.image, s.labels, geo, s.f, refiner=None)


def _frozen(tmp_path, kitchen):
    s, geo, result = kitchen
    npz = tmp_path / "geo.npz"
    geo.save(npz)
    root = tmp_path / "benchmark"
    bench.freeze("room1", result, s.image, npz, root)
    return root


def test_fresh_depth_scans_with_the_depth_models_points_not_the_frozen_ones(tmp_path, kitchen, monkeypatch):
    """`--fresh-depth`: the room's depth is estimated again by today's depth model (a model
    swap is judged on its own points), without a focal, as an upload without EXIF."""
    from app.pipeline import depth

    s, geo, result = kitchen
    root = _frozen(tmp_path, kitchen)
    asked, seen = [], []

    class Est:
        name = "fake"

        def estimate(self, photo, focal_px=None):
            asked.append(focal_px)
            return dataclasses.replace(geo, focal_px=123.0)

    monkeypatch.setattr(depth, "get_estimator", lambda: Est())

    def scan_fn(rid, photo, g):
        seen.append(g.focal_px)
        return result, s.labels

    report = bench.run(root, scan_fn=scan_fn, log=lambda m: None, fresh_depth=True)
    assert asked == [None] and seen == [123.0]
    assert report["depth"] == "fake" and not report["failed"]
    stored = bench.run(root, scan_fn=scan_fn, log=lambda m: None)
    assert stored["depth"] == "stored" and seen[-1] == geo.focal_px


def _masks(h=100, w=80):
    return {k: np.zeros((h, w), bool) for k in bench.KINDS}


def test_a_scan_scored_against_itself_is_perfect(tmp_path, kitchen):
    s, _, result = kitchen
    root = _frozen(tmp_path, kitchen)
    report = bench.run(root, scan_fn=lambda rid, photo, geo: (result, s.labels), log=lambda m: None)
    summary = report["summary"]
    assert summary["rooms"] == 1 and not report["failed"]
    assert {"floor", "wall", "countertop"} <= set(summary["kinds"])
    for k, m in summary["kinds"].items():
        assert m["iou"] == 1.0 and m["missed"] == 0.0 and m["extra"] == 0.0, k
        assert m["boundary_f"] == 1.0, k
    assert summary["tile_on_object"] == 0.0
    saved = json.loads(Path(report["path"]).read_text(encoding="utf-8"))
    assert saved["summary"] == summary and saved["scan_version"] == scan.SCAN_VERSION


def test_a_front_face_counts_as_the_countertop(tmp_path, kitchen):
    _, _, result = kitchen
    root = _frozen(tmp_path, kitchen)
    gt = bench.load_truth(root / "rooms" / "room1")
    face = next(x for x in result.surfaces if x.kind == "counter_edge")
    assert gt["countertop"][face.alpha >= 0.5].all()


def test_pixels_the_labels_had_right_are_charged_after_the_label_model():
    truth, pred = _masks(), _masks()
    codes = np.full((100, 80), WALL, np.uint8)
    codes[50:] = FLOOR
    truth["floor"][50:] = True
    pred["floor"][60:] = True  # the scan lost a strip the label model called floor
    m = bench.score_room(truth, pred, codes)["kinds"]["floor"]
    assert m["missed_after_label_px"] == 10 * 80 and m["missed_label_px"] == 0
    assert m["missed"] == pytest.approx(0.2) and m["iou"] == pytest.approx(0.8)


def test_pixels_the_labels_had_wrong_are_charged_to_the_label_model():
    truth, pred = _masks(), _masks()
    codes = np.full((100, 80), WALL, np.uint8)
    codes[60:] = FLOOR
    codes[50:60] = OBJECT  # the label model called the strip an object
    truth["floor"][50:] = True
    pred["floor"][60:] = True
    pred["wall"][:40] = True
    pred["floor"][30:40] = False
    m = bench.score_room(truth, pred, codes)
    assert m["kinds"]["floor"]["missed_label_px"] == 10 * 80
    assert m["kinds"]["floor"]["missed_after_label_px"] == 0
    summary = bench.summarise({"r": m})
    assert summary["kinds"]["floor"]["wrong_px_label_share"] == 1.0


def test_tile_on_an_object_is_counted():
    truth, pred = _masks(), _masks()
    codes = np.full((100, 80), OBJECT, np.uint8)
    truth["floor"][50:] = True
    pred["floor"][40:] = True  # 10 rows of tile on the object above the floor
    m = bench.score_room(truth, pred, codes)
    assert m["tile_on_object"] == pytest.approx(0.2)
    assert m["kinds"]["floor"]["extra_after_label_px"] == 10 * 80


def test_boundary_f_follows_the_outline():
    a = np.zeros((100, 100), bool)
    a[20:80, 20:80] = True
    assert bench.boundary_f(a, a) == 1.0
    assert bench.boundary_f(np.roll(a, 2, axis=1), a) > 0.9  # within 3 px
    assert bench.boundary_f(np.roll(a, 10, axis=1), a) < 0.6


def test_a_run_writes_nothing_of_the_room(tmp_path, kitchen, monkeypatch):
    """The app's own scan path, in memory: the room's scan and training files stay as they were."""
    s, geo, result = kitchen
    monkeypatch.setattr(storage, "ROOT", tmp_path / "storage")
    scan.save_scan("room1", result)
    storage.root()
    root = _frozen(tmp_path, kitchen)

    class Stub:
        name = "stub"

        def label(self, img):
            return s.labels.copy()

    monkeypatch.setattr(labels, "get_labeler", lambda: Stub())
    monkeypatch.setattr(objects, "get_refiner", lambda rid: None)

    def snapshot():
        return {p: p.read_bytes() for p in (tmp_path / "storage").rglob("*") if p.is_file()}

    before = snapshot()
    report = bench.run(root, log=lambda m: None)
    assert snapshot() == before
    assert not report["failed"]
    assert report["summary"]["kinds"]["floor"]["iou"] > 0.99  # the same scan as the frozen one


def test_compare_names_the_changed_switch():
    def rep(iou, model):
        k = {"iou": iou, "missed": 0.1, "extra": 0.01, "boundary_f": 0.5, "rooms": 1,
             "wrong_px_label_share": 0.2, "wrong_px": 10}
        return {"time": "t", "switches": {"MARBLE_LABEL_MODEL": model}, "rooms": {"r": {}},
                "summary": {"rooms": 1, "kinds": {"floor": k}, "tile_on_object": 0.01}}

    text = bench.compare(rep(0.8, "base"), rep(0.85, "tuned"))
    assert "MARBLE_LABEL_MODEL: base -> tuned" in text and "+0.050" in text


def test_switches_never_hold_a_secret(monkeypatch):
    monkeypatch.setenv("MARBLE_ADMIN_PASSWORD", "hunter2")
    monkeypatch.setenv("MARBLE_LABEL_FOLDING", "top1")
    sw = bench.switches()
    assert "MARBLE_ADMIN_PASSWORD" not in sw and sw["MARBLE_LABEL_FOLDING"] == "top1"


# ------------------------------------------------------------------ the admin's button

@pytest.fixture()
def api_app(tmp_path, monkeypatch, kitchen, database):
    """The app on an empty storage holding one scanned room, "room1"."""
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    from app import models

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    from app.main import app

    s, geo, result = kitchen
    h, w = s.image.shape[:2]
    storage.save_image("rooms", "room1.jpg", s.image, quality=95)
    geo.save(storage.path("geometry", "room1.npz"))
    scan.save_scan("room1", result)
    with models.session() as db:
        db.add(models.User(id="owner1", email="owner@example.com", password_hash="x"))
        db.commit()
        db.add(models.Room(id="room1", owner_id="owner1", image="room1.jpg", width=w, height=h,
                           focal_px=s.f, focal_source="moge"))
        db.commit()
    return app


URL = "/api/admin/benchmark/room1"


def test_only_the_admin_may_use_the_benchmark(api_app):
    for client, code in ((anonymous(api_app), 401), (seller(api_app), 403)):
        assert client.get(URL).status_code == code
        assert client.post(URL).status_code == code
        assert client.delete(URL).status_code == code
    assert not benchmark.root().exists()


def test_this_room_is_correct_saves_it_as_ground_truth(api_app, kitchen):
    _, _, result = kitchen
    a = admin(api_app)
    assert a.get(URL).json() == {"in_benchmark": False, "frozen_at": None, "hand_surfaces": None,
                                 "rooms": 0, "changed_since": False}
    r = a.post(URL)
    assert r.status_code == 200, r.text
    assert r.json()["in_benchmark"] and r.json()["rooms"] == 1 and not r.json()["changed_since"]

    d = benchmark.room_dir("room1")
    truth = bench.load_truth(d)
    want = benchmark.kind_masks(result, truth["floor"].shape)
    for k in benchmark.KINDS:
        assert (truth[k] == want[k]).all(), k
    assert truth["countertop"].any() and (d / "geometry.npz").exists() and (d / "image.jpg").exists()


def test_a_fix_after_saving_shows_and_save_again_catches_up(api_app, kitchen):
    _, _, result = kitchen
    a = admin(api_app)
    a.post(URL)
    fixed = dataclasses.replace(result, surfaces=result.surfaces[:-1])
    scan.save_scan("room1", fixed)  # what "Fix a surface" does to the room
    assert a.get(URL).json()["changed_since"]
    assert not a.post(URL).json()["changed_since"]


def test_remove_takes_the_room_out(api_app):
    a = admin(api_app)
    a.post(URL)
    r = a.delete(URL)
    assert r.status_code == 200 and not r.json()["in_benchmark"] and r.json()["rooms"] == 0
    assert not benchmark.room_dir("room1").exists()


def test_an_unknown_room_is_404(api_app):
    a = admin(api_app)
    assert a.get("/api/admin/benchmark/nope").status_code == 404
    assert a.post("/api/admin/benchmark/nope").status_code == 404


def test_the_admin_lists_the_rooms_with_their_fixes_and_benchmark(api_app, kitchen):
    _, _, result = kitchen
    for client, code in ((anonymous(api_app), 401), (seller(api_app), 403)):
        assert client.get("/api/admin/rooms").status_code == code
    a = admin(api_app)
    body = a.get("/api/admin/rooms").json()
    assert body["total"] == 1 and body["benchmark_rooms"] == 0
    room = body["rooms"][0]
    assert room["id"] == "room1" and room["image_url"].endswith("room1.jpg")
    assert room["scan_status"] == "ok" and room["surfaces"] == len(result.surfaces)
    assert room["hand_surfaces"] == 0 and room["fixes"] == 0 and not room["in_benchmark"]

    hand = dataclasses.replace(result.surfaces[0], source="hand")
    scan.save_scan("room1", dataclasses.replace(result, surfaces=[hand, *result.surfaces[1:]]))
    fix = storage.root() / "training" / "room1" / "fixes" / "f1"
    fix.mkdir(parents=True)
    (fix / "meta.json").write_text("{}", encoding="utf-8")
    a.post(URL)
    room = a.get("/api/admin/rooms").json()["rooms"][0]
    assert room["hand_surfaces"] == 1 and room["fixes"] == 1
    assert room["in_benchmark"] and not room["changed_since"]


def test_a_room_id_is_never_a_path():
    for bad in ("..", "../x", "a/b", "a\\b", ""):
        with pytest.raises(ValueError):
            benchmark.room_dir(bad)


# ------------------------------------------------------------------ deleting a room

def test_only_the_admin_may_delete_a_room(api_app):
    for client, code in ((anonymous(api_app), 401), (seller(api_app), 403)):
        assert client.delete("/api/admin/rooms/room1").status_code == code
    assert storage.path("rooms", "room1.jpg").exists()
    assert admin(api_app).delete("/api/admin/rooms/nope").status_code == 404


def test_deleting_a_room_removes_everything_made_from_it(api_app):
    """The photo, the depth points, the scan, the selections drawn on it and its
    fine-tuning log go; another room's selections stay; the benchmark keeps its copy."""
    import cv2

    a = admin(api_app)
    a.post(URL)  # in the benchmark
    for mask_id, room in (("aaaaaaaaaaaaaaaa", "room1"), ("bbbbbbbbbbbbbbbb", "room2")):
        storage.save_image("masks", f"{mask_id}.png", np.zeros((8, 8), np.uint8))
        storage.path("masks", f"{mask_id}.json").write_text(json.dumps({"room_id": room}), encoding="utf-8")
    fix = storage.root() / "training" / "room1" / "fixes" / "f1"
    fix.mkdir(parents=True)
    (fix / "meta.json").write_text("{}", encoding="utf-8")
    assert cv2.imread(str(storage.path("rooms", "room1.jpg"))) is not None

    r = a.delete("/api/admin/rooms/room1")
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "in_benchmark": True}
    assert not storage.path("rooms", "room1.jpg").exists()
    assert not storage.path("geometry", "room1.npz").exists()
    assert not (storage.root() / "scans" / "room1").exists()
    assert not (storage.root() / "training" / "room1").exists()
    assert not storage.path("masks", "aaaaaaaaaaaaaaaa.png").exists()
    assert not storage.path("masks", "aaaaaaaaaaaaaaaa.json").exists()
    assert storage.path("masks", "bbbbbbbbbbbbbbbb.png").exists()  # another room's selection
    assert benchmark.room_dir("room1").exists()  # frozen ground truth: its own copy
    assert a.get("/api/admin/rooms").json()["total"] == 0
    assert a.get("/api/rooms/room1").status_code == 404
    assert a.delete("/api/admin/rooms/room1").status_code == 404


# ------------------------------------------------------------------ the edge measures (A1)

H, W = 120, 160
SEAM = 60  # the truth's floor starts on this row; the wall is above it
OBJ = np.s_[85:100, 60:100]  # an object standing on the floor


def _edge_room():
    """Wall above row SEAM, floor below, an object on the floor that the truth leaves
    bare with a 1 px ring (as the scan's safety ring does)."""
    truth = _masks(H, W)
    truth["wall"][:SEAM] = True
    truth["floor"][SEAM:] = True
    codes = np.full((H, W), WALL, np.uint8)
    codes[SEAM:] = FLOOR
    codes[OBJ] = OBJECT
    truth["floor"][84:101, 59:101] = False
    return truth, codes


def _alphas(masks):
    return [(k, m.astype(np.float32)) for k, m in masks.items()]


def _nobody():
    return {k: np.zeros((H, W), bool) for k in bench.KINDS}


def _measure(truth, pred, codes, final=None, drawn=None):
    return bench.measure(truth, _alphas(pred), codes, codes if final is None else final,
                         _nobody() if drawn is None else drawn)


def test_identical_masks_score_perfectly():
    truth, codes = _edge_room()
    m = _measure(truth, truth, codes)
    for k in ("floor", "wall"):
        o = m["kinds"][k]["outline"]["all"]
        assert o["2px"] == 1.0 and o["3px"] == 1.0, k
    s = m["seam"]["all"]
    assert s["px"] == W and s["median"] == 0.0 and s["gap"] == 0.0 and s["climb"] == 0.0
    assert m["objects"]["object_eroded_px"] == 0


@pytest.mark.parametrize("k", [1, 3, 6])
def test_a_seam_shifted_by_k_pixels_reads_k(k):
    truth, codes = _edge_room()
    pred = _masks(H, W)
    pred["wall"][:SEAM + k] = True
    pred["floor"][SEAM + k:] = True
    pred["floor"][84:101, 59:101] = False
    s = _measure(truth, pred, codes)["seam"]["all"]
    assert s["median"] == pytest.approx(k, abs=0.01)
    assert s["gap"] == 0.0 and s["climb"] == 0.0  # the wall reaches down to the floor: no bare strip


def test_a_bare_strip_along_the_seam_is_a_gap_not_a_climb():
    truth, codes = _edge_room()
    pred = {k: m.copy() for k, m in truth.items()}
    pred["floor"][SEAM:SEAM + 4] = False  # 4 px of photo between the wall and the floor
    s = _measure(truth, pred, codes)["seam"]["all"]
    assert s["gap"] == 1.0 and s["gap_width"] == pytest.approx(4.0)
    assert s["climb"] == 0.0


def test_floor_tile_up_the_wall_is_a_climb_not_a_gap():
    truth, codes = _edge_room()
    pred = {k: m.copy() for k, m in truth.items()}
    pred["floor"][SEAM - 5:SEAM] = True  # the floor's tile 5 px up the wall
    pred["wall"][SEAM - 5:SEAM] = False
    s = _measure(truth, pred, codes)["seam"]["all"]
    assert s["climb"] == pytest.approx(5.0)
    assert s["gap"] == 0.0 and s["gap_width"] == 0.0


def test_floor_under_the_wall_is_no_climb():
    """The wall is drawn over the floor: floor tile it covers does not show."""
    truth, codes = _edge_room()
    pred = {k: m.copy() for k, m in truth.items()}
    pred["floor"][SEAM - 5:SEAM] = True
    assert _measure(truth, pred, codes)["seam"]["all"]["climb"] == 0.0


def test_growing_an_object_lowers_the_rim_and_leaves_the_halo():
    truth, codes = _edge_room()
    base = _measure(truth, truth, codes)["objects"]
    grown = codes.copy()
    obj = cv2.dilate((codes == OBJECT).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    grown[obj.astype(bool)] = OBJECT  # the scan's object 2 px bigger, the tile as it was
    m = _measure(truth, truth, codes, final=grown)["objects"]
    assert base["rim_px"] > 0 and m["rim_px"] < base["rim_px"]
    assert m["halo_px"] == base["halo_px"] > 0
    assert m["object_eroded_px"] == 0


def test_shrinking_an_object_under_the_tile_raises_object_eroded():
    truth, codes = _edge_room()
    obj = codes == OBJECT
    shrunk = cv2.erode(obj.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))).astype(bool)
    final = codes.copy()
    final[obj & ~shrunk] = FLOOR
    pred = {k: m.copy() for k, m in truth.items()}
    pred["floor"][SEAM:] |= ~shrunk[SEAM:]  # the tile follows the shrunk object, 2 px onto it
    base = _measure(truth, truth, codes)["objects"]
    m = _measure(truth, pred, codes, final=final)["objects"]
    assert base["object_eroded_px"] == 0 and m["object_eroded_px"] > 0
    assert m["halo_px"] < base["halo_px"]  # the halo alone would call this better


def _write(p, mask):
    p.write_bytes(cv2.imencode(".png", mask.astype(np.uint8) * 255)[1].tobytes())


def _fix(training, room, name, kind, start, mask, time="2026-12-01T10:00:00+0530", **edits):
    d = training / room / "fixes" / name
    d.mkdir(parents=True)
    _write(d / "start.png", start)
    _write(d / "mask.png", mask)
    for n, m in edits.items():
        _write(d / f"{n}.png", m)
    (d / "edits.json").write_text(json.dumps([{"mode": "cut", "polygon": [], "snap": False}]), encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({"room_id": room, "kind": kind, "time": time}), encoding="utf-8")


def test_an_edge_with_a_loop_record_was_drawn_by_a_person(tmp_path):
    truth, codes = _edge_room()
    start = truth["floor"].copy()
    cut = np.zeros((H, W), bool)
    cut[SEAM:SEAM + 10, 100:] = True  # a cut loop took a corner of the floor out
    final = start & ~cut
    truth = {**truth, "floor": final}
    _fix(tmp_path, "room1", "f1", "floor", start, final, cut=cut)
    drawn, n = benchmark.person_drawn("room1", (H, W), until="2026-12-02T00:00:00+0530", training=tmp_path)
    assert n == 1
    edge = bench._boundary(truth["floor"])
    assert (edge & drawn["floor"])[SEAM + 10, 100:].all()  # the line the cut drew
    assert not (edge & drawn["floor"])[SEAM, :95].any()  # the scan's own outline, kept
    assert not drawn["wall"].any()

    o = _measure(truth, truth, codes, drawn=drawn)["kinds"]["floor"]["outline"]
    assert o["drawn_px"] == int((edge & drawn["floor"]).sum()) < int(edge.sum())

    # the same edge with no record (or one made after the room was frozen) is nobody's
    nobody, _ = benchmark.person_drawn("room2", (H, W), training=tmp_path)
    late, n_late = benchmark.person_drawn("room1", (H, W), until="2026-11-30T00:00:00+0530", training=tmp_path)
    assert not nobody["floor"].any() and not late["floor"].any() and n_late == 0


def test_too_few_drawn_pixels_are_not_judged():
    truth, codes = _edge_room()
    drawn = _nobody()
    drawn["floor"][SEAM, :10] = True  # 10 px of the edge
    m = _measure(truth, truth, codes, drawn=drawn)
    o = m["kinds"]["floor"]["outline"]
    assert o["drawn_px"] == 10 and not o["judged"] and o["drawn"]["2px"] is None
    assert not m["seam"]["drawn"]["judged"] and m["seam"]["drawn"]["px"] == 10
    drawn["floor"][SEAM, :] = True
    o = _measure(truth, truth, codes, drawn=drawn)["kinds"]["floor"]["outline"]
    assert o["judged"] and o["drawn"]["2px"] == 1.0


def test_the_holdout_is_twelve_benchmark_rooms_and_no_edge_room():
    h = bench.load_holdout()
    held = set(h["holdout"])
    assert len(h["holdout"]) == len(held) == 12
    assert held <= set(h["rooms"]) and len(set(h["rooms"])) == 36
    assert not held & set(h["edge_rooms"])
    missed = set(h["missed_kitchens"])
    assert missed & held and missed - held  # split across both halves
    assert set(h["kitchens"]) >= missed
    # the rule written in the file chooses the same rooms again
    assert bench.choose_holdout(h["rooms"], h["kitchens"], h["missed_kitchens"], h["edge_rooms"],
                                h["seed"], 12) == sorted(held)
    assert bench.split_rooms("holdout") == held
    assert bench.split_rooms("tuning") == set(h["rooms"]) - held and bench.split_rooms("all") is None
    rooms = Path(__file__).resolve().parents[1] / "storage" / "benchmark" / "rooms"
    if rooms.exists():  # this machine's benchmark: every holdout room is in it
        assert held <= {p.name for p in rooms.iterdir()}


def test_the_export_leaves_the_holdout_rooms_out(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "export_training", Path(__file__).resolve().parents[1] / "scripts" / "export_training.py")
    export = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(export)
    held = sorted(bench.load_holdout()["holdout"])[0]
    storage_dir = tmp_path / "storage"
    (storage_dir / "rooms").mkdir(parents=True)
    for room in (held, "tuningroom000001"):
        cv2.imwrite(str(storage_dir / "rooms" / f"{room}.jpg"), np.zeros((8, 8, 3), np.uint8))
        d = storage_dir / "training" / room / "fixes" / f"fix-{room}"
        d.mkdir(parents=True)
        _write(d / "mask.png", np.ones((8, 8), bool))
        (d / "meta.json").write_text(json.dumps({
            "room_id": room, "room_image": f"{room}.jpg", "kind": "floor", "replaced": None,
            "action": "added", "time": "2026-12-01T10:00:00+0530"}), encoding="utf-8")
    out = tmp_path / "dataset"
    export.main(["--storage", str(storage_dir), "--out", str(out), "--exclude-rooms", str(bench.HOLDOUT_FILE)])
    rows = [json.loads(x) for x in (out / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["room_id"] for r in rows] == ["tuningroom000001"]
    assert not (out / f"fix-{held}").exists()


def test_the_fine_tune_never_trains_on_a_holdout_room():
    spec = importlib.util.spec_from_file_location(
        "finetune_labeler", Path(__file__).resolve().parents[1] / "scripts" / "finetune_labeler.py")
    ft = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ft)
    held = sorted(bench.load_holdout()["holdout"])
    samples = [{"room_id": r} for r in held[:3] + ["a" * 16, "b" * 16, "c" * 16]]
    kept = ft.without_holdout(samples, bench.HOLDOUT_FILE)
    assert {s["room_id"] for s in kept} == {"a" * 16, "b" * 16, "c" * 16}


def _wobble(alpha: np.ndarray, rows: int = 3) -> np.ndarray:
    """The surface's outline made ragged: every other 4-column block of its top edge
    pulled down by `rows` px."""
    out = alpha.copy()
    on = out >= 0.5
    cols = np.nonzero(on.any(axis=0))[0]
    for x in cols[::8]:
        top = np.nonzero(on[:, x])[0].min()
        out[top:top + rows, x:x + 4] = 0.0
    return out


def test_the_drawn_numbers_are_the_compose_s_and_reported_apart(tmp_path, kitchen):
    """The room view straightens a ragged outline: scored on the scan's alphas and on the
    alphas the compose draws, the numbers differ, each under its own name."""
    s, geo, result = kitchen
    root = _frozen(tmp_path, kitchen)
    floor = next(x for x in result.surfaces if x.kind == "floor")
    ragged = dataclasses.replace(result, surfaces=[
        dataclasses.replace(x, alpha=_wobble(x.alpha)) if x.id == floor.id else x for x in result.surfaces])
    report = bench.run(root, scan_fn=lambda rid, photo, g: (ragged, s.labels), log=lambda m: None,
                       training=tmp_path / "no-training")
    m = report["rooms"]["room1"]["measures"]
    assert set(m) == {"scan", "drawn"} and "error" not in m["drawn"]
    a, b = m["scan"]["kinds"]["floor"]["outline"]["all"], m["drawn"]["kinds"]["floor"]["outline"]["all"]
    assert a["1px"] != b["1px"]
    assert set(report["summary"]["measures"]) == {"scan", "drawn"}
    assert "scan floor outline 1px all" in bench.room_values(report["rooms"]["room1"])
    assert "drawn floor outline 1px all" in bench.room_values(report["rooms"]["room1"])


def test_the_benchmark_draws_through_the_compose_s_function(monkeypatch, kitchen):
    """The benchmark's drawn alphas come from `drawing.drawn_outlines`, the function the
    compose draws its walls and floor with (whose pixels `test_compose_reference.py` holds)."""
    from app.services import drawing

    s, geo, result = kitchen
    calls = []
    real = drawing.drawn_outlines

    def spy(*args, **kwargs):
        out = real(*args, **kwargs)
        calls.append(out)
        return out

    monkeypatch.setattr(drawing, "drawn_outlines", spy)
    alphas = bench.drawn_alphas(result, s.image, geo)
    assert calls and set(calls[0]) <= {x.id for x in result.surfaces}
    by_kind = {}
    for k, a in alphas:
        by_kind.setdefault(k, []).append(a)
    assert {"floor", "wall", "countertop"} <= set(by_kind)


def test_the_in_memory_wall_planes_are_the_compose_s(tmp_path, monkeypatch, kitchen):
    """The benchmark seams the walls' corners with the planes the compose gets from
    `geometry_cache.wall_frames`, without a saved scan."""
    from app.services import geometry_cache

    s, geo, result = kitchen
    monkeypatch.setattr(storage, "ROOT", tmp_path)
    scan.save_scan("room1", result)
    geo.save(storage.path("geometry", "room1.npz"))
    _, fits = geometry_cache.wall_frames("room1", result, geo, s.image)
    mine = bench.wall_planes_in_memory(result, geo)
    assert fits and set(mine) == set(fits)
    for k in fits:
        assert np.allclose(mine[k].normal, fits[k].normal) and mine[k].distance == pytest.approx(fits[k].distance)


def test_compare_counts_the_rooms_that_moved():
    def rep(halos):
        rooms = {r: {"kinds": {}, "measures": {"drawn": {"kinds": {}, "seam": None, "objects": {
            "halo": h, "rim": h, "object_eroded": 0.0}}}} for r, h in halos.items()}
        return {"time": "t", "switches": {}, "rooms": rooms,
                "summary": {"rooms": len(rooms), "kinds": {}, "tile_on_object": 0.0}}

    rows = bench.moved(rep({"a": 1000, "b": 1000, "c": 1000}), rep({"a": 500, "b": 1001, "c": 2000}))
    assert rows["drawn halo"] == {"a": 1000.0, "b": 1001.0, "rooms": 3, "better": 1, "worse": 1, "same": 1}
