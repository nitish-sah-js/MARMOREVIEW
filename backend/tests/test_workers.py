"""The GPU workers: the app hands its photos to them (`MARBLE_GPU=workers`) and keeps
what they bring. The worker here is the real one (`app/worker.py`), in threads of this
process, with stand-ins for the models."""
from __future__ import annotations

import io
import json
import threading

import cv2
import numpy as np
import pytest

from . import synthetic as syn
from .people import anonymous, seller
from .test_api import _StubEstimator, _StubLabeler, client  # noqa: F401  (client: a signed-in seller)

KEY = "a-key-of-the-workers-0123456789"
AUTH = {"Authorization": f"Bearer {KEY}"}


@pytest.fixture()
def on_workers(client, monkeypatch):
    """The app with its models elsewhere, and an empty board."""
    from app.api import workers
    from app.services import gpu, job_board

    board = job_board.Board()
    monkeypatch.setenv("MARBLE_GPU", "workers")
    monkeypatch.setenv("MARBLE_WORKER_KEY", KEY)
    monkeypatch.setattr(gpu, "board", board)
    monkeypatch.setattr(workers, "board", board)
    monkeypatch.setattr(workers, "HOLD_S", 0.1)
    return board


@pytest.fixture()
def start_worker(on_workers):
    from fastapi.testclient import TestClient

    from app import worker
    from app.main import app

    stop, lanes = threading.Event(), []

    def start(name="pc1"):
        link = worker.Link(name, "RTX 4060")
        for lane in ("scan", "clicks"):
            lanes.append(worker.Lane(TestClient(app, headers=AUTH), lane, link, stop))
            lanes[-1].start()
        return link

    yield start
    stop.set()
    for lane in lanes:
        lane.join(10)


@pytest.fixture()
def scene(monkeypatch):
    from app.pipeline import depth, labels

    s = syn.Scene(yaw_deg=30, side_wall_x=-2000.0, counter=(-1500.0, 1500.0, 2600.0, 3200.0, 500.0))
    monkeypatch.setattr(labels, "get_labeler", lambda: _StubLabeler(s.labels))
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator(s.geometry(stride=4)))
    return s


def _upload(client, scene):
    return client.post("/api/rooms", files={"image": ("r.png", cv2.imencode(".png", scene.image)[1].tobytes(), "image/png")})


def _files(root) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


# ------------------------------------------------------------------ the work


def test_an_upload_is_scanned_by_a_worker_as_it_is_here(client, scene, start_worker, monkeypatch):
    from app import storage

    monkeypatch.setenv("MARBLE_GPU", "here")
    here = _upload(client, scene).json()
    monkeypatch.setenv("MARBLE_GPU", "workers")
    start_worker()
    r = _upload(client, scene)
    assert r.status_code == 200, r.text
    there = r.json()

    assert there["scan"]["status"] == "ok"
    assert [(s["id"], s["kind"], s["label"]) for s in there["scan"]["surfaces"]] == [
        (s["id"], s["kind"], s["label"]) for s in here["scan"]["surfaces"]]
    files = _files(storage.root())
    for room in (here, there):  # the same files stand here, the log of the scan too
        assert f"geometry/{room['id']}.npz" in files
    strip = lambda rid: {f.replace(rid, "ROOM") for f in files if rid in f}  # noqa: E731
    assert strip(here["id"]) == strip(there["id"])
    assert not [f for f in files if "worker-" in f]  # the worker kept nothing
    assert client.get(f"/api/rooms/{there['id']}").json()["scan"] == there["scan"]


def test_the_editor_asks_a_worker(client, scene, start_worker, monkeypatch):
    start_worker()
    rid = _upload(client, scene).json()["id"]
    click = {"points": [[scene.image.shape[1] / 2, scene.image.shape[0] - 10]], "labels": [1], "surface": "floor"}
    there = client.post(f"/api/rooms/{rid}/segment", json=click)
    assert there.status_code == 200, there.text
    monkeypatch.setenv("MARBLE_GPU", "here")
    here = client.post(f"/api/rooms/{rid}/segment", json=click).json()
    assert there.json()["quad"] == pytest.approx(np.array(here["quad"]), abs=3)  # (a JPEG went over the wire)


def test_sams_candidates_come_back_whole(start_worker, monkeypatch):
    from app.pipeline import segment
    from app.services import gpu

    masks = np.random.default_rng(0).random((2, 3, 40, 60)) > 0.5
    asked = []

    class Sam:
        def predict_boxes(self, key, img, boxes, points, point_labels=None):
            asked.append((key, img.shape, boxes.tolist(), points.tolist(), point_labels))
            return list(masks)

        def predict_points(self, key, img, points):
            return [(m, np.array([0.1, 0.2, 0.3], np.float32)) for m in masks]

    monkeypatch.setattr(segment, "get_segmenter", lambda: Sam())
    start_worker()
    img, seg = np.zeros((40, 60, 3), np.uint8), gpu.segmenter()
    boxes, points = np.array([[0, 0, 9, 9], [1, 1, 5, 5]], np.float32), np.array([[2, 2], [3, 3]], np.float32)
    assert (np.array(seg.predict_boxes("room1", img, boxes, points)) == masks).all()
    assert asked == [("worker-room1", (40, 60, 3), boxes.tolist(), points.tolist(), None)]
    found = seg.predict_points("room1", img, points)
    assert (np.array([m for m, _ in found]) == masks).all()
    assert found[1][1] == pytest.approx([0.1, 0.2, 0.3])


def test_a_room_left_by_a_worker_is_done_by_another(client, scene, on_workers, start_worker, monkeypatch):
    from app.main import app
    from app.services import job_board, wire

    monkeypatch.setattr(job_board, "LEASE_S", 0.5)
    on_workers.take("scan", "gone")
    answer = {}
    upload = threading.Thread(target=lambda: answer.update(r=_upload(client, scene)), daemon=True)
    upload.start()
    gone = anonymous(app)
    for _ in range(50):  # a worker takes the room and is never heard of again
        r = gone.post(f"/api/workers/next?lane=scan&worker=gone&version={wire.VERSION}", headers=AUTH)
        if r.status_code == 200:
            break
    assert r.status_code == 200
    start_worker("pc2")
    upload.join(30)
    assert answer["r"].status_code == 200, answer["r"].text
    assert answer["r"].json()["scan"]["status"] == "ok"


# ------------------------------------------------------------------ the log


def _lines(caplog, logger):
    return [r.getMessage() for r in caplog.records if r.name == logger]


def test_the_app_and_the_worker_tell_the_same_story(client, scene, on_workers, start_worker, caplog):
    from fastapi.testclient import TestClient

    from app import worker
    from app.main import app

    caplog.set_level("INFO")
    link = start_worker("office-pc")
    rid = _upload(client, scene).json()["id"][:4]
    worker.say_goodbye(TestClient(app, headers=AUTH), link)
    ours, its = _lines(caplog, "marble.workers"), _lines(caplog, "marble.worker")
    assert ours[0] == "+ office-pc (RTX 4060) joined (1 online)"
    assert ours[1].startswith(f"scan {rid}: office-pc (RTX 4060) took it, waited")
    assert any(line.startswith(f"scan {rid}: done by office-pc (RTX 4060) in") for line in ours)
    assert ours[-1].startswith("- office-pc (RTX 4060) left after") and "1 scan" in ours[-1]
    assert its.count("connected to the app as office-pc (RTX 4060)") == 1
    assert f"scan {rid}: started" in its and its[-1] == "stopped; the app was told"
    assert not on_workers._workers  # its open asks did not bring it back


def test_a_lost_connection_is_told_once_for_both_lanes(caplog):
    from app import worker

    caplog.set_level("INFO")
    link = worker.Link("pc", "CPU", "https://x")
    for lane in ("scan", "clicks"):
        link.up(lane)
    for lane in ("scan", "clicks"):
        link.lost(lane, "the app does not answer")
    link.up("clicks")
    link.up("scan")
    assert _lines(caplog, "marble.worker") == ["connected to https://x as pc (CPU)",
                                               "the app does not answer; asking again", "connected again"]


def test_a_refused_worker_is_told_now_and_then(client, on_workers, monkeypatch, caplog):
    from app.api import workers
    from app.main import app

    monkeypatch.setattr(workers, "_told", {})
    for _ in range(3):
        anonymous(app).post("/api/workers/next", headers={"Authorization": "Bearer wrong"})
        anonymous(app).post("/api/workers/next?version=0", headers=AUTH)
    lines = _lines(caplog, "marble.workers")
    assert len(lines) == 2 and "MARBLE_WORKER_KEY" in lines[0] and "version 0" in lines[1]


def test_a_scan_on_this_pc_is_told_too(client, scene, monkeypatch, caplog):
    monkeypatch.setenv("MARBLE_GPU", "here")
    caplog.set_level("INFO")
    rid = _upload(client, scene).json()["id"][:4]
    lines = _lines(caplog, "marble")
    assert any(line.startswith(f"scan {rid}: started on this PC") for line in lines)
    assert any(line.startswith(f"scan {rid}: done by this PC (") for line in lines)


# ------------------------------------------------------------------ no worker


@pytest.fixture()
def nobody(on_workers, monkeypatch):
    monkeypatch.setattr(on_workers, "_seen", {lane: -1e9 for lane in on_workers._seen})


def test_without_a_worker_an_upload_is_told_and_leaves_nothing(client, scene, nobody):
    from app import storage

    r = _upload(client, scene)
    assert r.status_code == 503 and "not connected" in r.json()["detail"]
    assert _files(storage.root()) == set()


def test_without_a_worker_the_rooms_still_open(client, scene, monkeypatch, request):
    from app import storage

    rid = _upload(client, scene).json()["id"]  # scanned here, before
    request.getfixturevalue("nobody")
    storage.path("geometry", f"{rid}.npz").unlink()
    from app import models

    with models.session() as s:
        room = s.get(models.Room, rid)
        room.files = "slim"
        s.add(room)
        s.commit()
    assert client.get(f"/api/rooms/{rid}").json()["scan"]["status"] == "ok"
    with models.session() as s:
        assert s.get(models.Room, rid).files == "slim"  # tried again the next time


def test_a_slim_room_is_made_whole_by_a_worker(client, scene, start_worker):
    from app import models, storage
    from app.services import room_files

    start_worker()
    rid = _upload(client, scene).json()["id"]
    scan = (storage.root() / "scans" / rid / "scan.json").read_bytes()
    with models.session() as s:
        room_files.slim(s.get(models.Room, rid))
    assert not storage.path("geometry", f"{rid}.npz").exists()
    assert client.get(f"/api/rooms/{rid}").status_code == 200
    assert storage.path("geometry", f"{rid}.npz").exists()
    assert (storage.root() / "scans" / rid / "scan.json").read_bytes() == scan  # the seller's fixes stay


def test_the_app_loads_no_model_of_its_own(on_workers, monkeypatch):
    from app import main

    monkeypatch.setenv("MARBLE_PRELOAD", "on")
    monkeypatch.setattr(main, "_load_models", lambda: pytest.fail("a model was loaded"))
    assert main._preload_models() is None


# ------------------------------------------------------------------ who is a worker


def test_only_the_key_makes_a_worker(client, on_workers, monkeypatch):
    from app.main import app
    from app.services import wire

    url = f"/api/workers/next?lane=scan&version={wire.VERSION}"
    stranger = anonymous(app)
    assert stranger.post(url, headers=AUTH).status_code == 204
    assert stranger.post(url, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert stranger.post(url).status_code == 401
    assert seller(app, "s@example.com").post(url).status_code == 401
    for key in ("", "short"):  # no key set, or one that can be guessed: nobody is a worker
        monkeypatch.setenv("MARBLE_WORKER_KEY", key)
        assert stranger.post(url, headers={"Authorization": f"Bearer {key}"}).status_code == 401


def test_a_worker_of_another_version_is_told_to_update(client, on_workers):
    from app.main import app

    r = anonymous(app).post("/api/workers/next?lane=scan&version=0", headers=AUTH)
    assert r.status_code == 409 and "update" in r.json()["detail"]


def _answer(**change) -> dict[str, bytes]:
    """A worker's answer for a 60 x 40 photo, with some of its files changed (None: left out)."""
    png = cv2.imencode(".png", np.zeros((40, 60), np.uint8))[1].tobytes()
    points = io.BytesIO()
    np.savez_compressed(points, points=np.zeros((4, 6, 3), np.float32), valid=np.ones((4, 6), bool), stride=10, focal_px=50.0)
    light = io.BytesIO()
    np.save(light, np.ones((40, 60), np.float16))
    files = {"points.npz": points.getvalue(), "light.npy": light.getvalue(), "light.json": b'{"model": "m"}',
             "scan/floor.png": png, "scan/labels.png": png,
             "scan/scan.json": json.dumps({"status": "ok", "surfaces": [{"id": "floor"}]}).encode()}
    files.update(change)
    return {k: v for k, v in files.items() if v is not None}


_small = cv2.imencode(".png", np.zeros((4, 6), np.uint8))[1].tobytes()


@pytest.mark.parametrize("change", [
    {"scan/../../evil.png": _small},
    {"scan/C:evil.png": _small},
    {"scan/run.exe": b"MZ"},
    {"scan/scan.json": b'{"status": "ok", "surfaces": [{"id": "../../evil"}]}'},
    {"scan/scan.json": b"no json"},
    {"scan/floor.png": _small},  # not the photo's size
    {"scan/floor.png": None},
    {"points.npz": b"no points"},
    {"light.npy": b"no map"},
    {"light.json": None},
])
def test_an_answer_that_is_no_scan_is_not_kept(on_workers, monkeypatch, change):
    """A rented machine is somebody else's: what it sends must be a scan, whole, or
    nothing of it becomes a file here."""
    from fastapi import HTTPException

    from app import storage
    from app.services import gpu

    photo = cv2.imencode(".jpg", np.zeros((40, 60, 3), np.uint8))[1].tobytes()
    steps = [gpu.POINTS, gpu.SURFACES, gpu.LIGHT]
    monkeypatch.setattr(on_workers, "wait", lambda job, timeout: ({}, _answer(**change)))
    with pytest.raises(HTTPException) as e:
        gpu.work_on_room("room1", photo, None, steps)
    assert e.value.status_code == 503
    assert _files(storage.root()) == set()

    monkeypatch.setattr(on_workers, "wait", lambda job, timeout: ({}, _answer(**{"else.txt": b"left out"})))
    gpu.work_on_room("room1", photo, None, steps)  # the same answer, unchanged, is kept
    assert _files(storage.root()) == {"geometry/room1.npz", "scans/room1/shading.npy", "scans/room1/shading.json",
                                      "scans/room1/floor.png", "scans/room1/labels.png", "scans/room1/scan.json"}


def test_a_worker_without_its_models_does_not_start(monkeypatch, capsys):
    """It would answer every upload with a room that has no surfaces."""
    from app import worker

    monkeypatch.setenv("MARBLE_WORKER_KEY", KEY)
    monkeypatch.setattr(worker, "missing_models", lambda: ["the depth model"])
    assert worker.main(["--server", "http://127.0.0.1:1"]) == 1
    assert "the depth model" in capsys.readouterr().err
    monkeypatch.delenv("MARBLE_WORKER_KEY")
    assert worker.main(["--server", "http://127.0.0.1:1"]) == 2


def test_an_answer_that_is_late_names_who_was_at_it(on_workers, monkeypatch, caplog):
    from fastapi import HTTPException

    from app.services import gpu

    on_workers.take("scan", "pc")
    monkeypatch.setattr(gpu, "SCAN_WAIT_S", 0.2)
    threading.Timer(0.05, lambda: on_workers.take("scan", "pc")).start()
    with pytest.raises(HTTPException):
        gpu.work_on_room("4f2a99", b"photo", None, ["scan"])
    assert "scan 4f2a: given up after 0s, pc was still at it" in caplog.text
