"""The real-room benchmark (scripts/benchmark.py): its numbers and its stage attribution,
and the admin's "This room is correct" button (`/api/admin/benchmark/{room_id}`)."""
import dataclasses
import importlib.util
import json
from pathlib import Path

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
def api_app(tmp_path, monkeypatch, kitchen):
    """The app on an empty storage holding one scanned room, "room1"."""
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    from app import models

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    from app.main import app

    s, geo, result = kitchen
    h, w = s.image.shape[:2]
    storage.save_image("rooms", "room1.jpg", s.image, quality=95)
    geo.save(storage.path("geometry", "room1.npz"))
    scan.save_scan("room1", result)
    with models.session() as db:
        db.add(models.Room(id="room1", image="room1.jpg", width=w, height=h, focal_px=s.f,
                           focal_source="moge"))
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
