"""The model check (`services/label_check.py`, `GET /api/admin/rooms/{id}/label-check`): what the
label model called floor, wall and countertop against what the scan tiles as each."""
import base64
import dataclasses

import cv2
import numpy as np
import pytest

from app.pipeline import scan
from app.pipeline.labels import COUNTERTOP, FLOOR, OBJECT, WALL
from app.services import drawing, label_check

from .people import admin, anonymous, seller
from .test_benchmark import api_app, kitchen  # noqa: F401  (fixtures)

URL = "/api/admin/rooms/room1/label-check"
NAMES = ["wall", "building", "sky", "floor", "cabinet", "counter"]  # 0 wall, 3 floor, 4 object, 5 countertop


def _png(data_url: str) -> np.ndarray:
    raw = base64.b64decode(data_url.split(",", 1)[1])
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)


def test_the_numbers_on_a_hand_made_room():
    codes = np.zeros((10, 10), np.uint8)
    codes[:5] = WALL  # the model: rows 0-4 wall, 5-9 floor
    codes[5:] = FLOOR
    ours = {k: np.zeros((10, 10), bool) for k in label_check.KINDS}
    ours["wall"][:4] = True  # we tile 4 of the 5 wall rows
    ours["floor"][4:] = True  # and the floor one row too high
    got = label_check.stats(codes, ours)
    wall, floor, top = got["wall"], got["floor"], got["countertop"]
    assert (wall["model_px"], wall["ours_px"], wall["both_px"]) == (50, 40, 40)
    assert (wall["model_only_px"], wall["ours_only_px"]) == (10, 0)
    assert wall["kept"] == 0.8 and wall["agreed"] == 1.0 and wall["iou"] == 0.8
    assert floor["ours_only_px"] == 10 and floor["model_pct"] == 50.0 and floor["ours_pct"] == 60.0
    assert top["model_px"] == 0 and top["kept"] is None and top["iou"] is None


def test_the_model_side_is_the_models_own_classes():
    classes = np.array([[0, 3], [4, 5]], np.uint8)
    room = scan.RoomScan("ok", [], np.full((2, 2), WALL, np.uint8), 5, classes)
    codes, got, source = label_check.model_codes(room, NAMES)
    assert source == "model" and got is classes
    assert codes.tolist() == [[WALL, FLOOR], [OBJECT, COUNTERTOP]]
    # no classes kept (a scan from before version 3), or no names: the scan's own labels, said so
    codes, got, source = label_check.model_codes(dataclasses.replace(room, classes=None), NAMES)
    assert source == "scan-labels" and got is None and (codes == WALL).all()
    assert label_check.model_codes(room, None)[2] == "scan-labels"


def test_ours_is_the_room_as_it_is_drawn(kitchen):
    s, geo, result = kitchen
    places = drawing.seen_places(result, s.image, None, {}, geo)
    ours = label_check.our_kinds(result, places)
    for kind in label_check.KINDS:
        assert ours[kind].any(), kind
    # no pixel is two kinds, and the hover's map is the same picture, shrunk
    assert not (ours["floor"] & ours["wall"]).any() and not (ours["wall"] & ours["countertop"]).any()
    small = drawing.surface_map(result, s.image, None, {}, geo)
    h, w = s.image.shape[:2]
    k = min(1.0, drawing.MAP_LONG_SIDE / max(h, w))
    assert small.shape == (round(h * k), round(w * k))


def test_the_admin_gets_the_check(api_app, kitchen, monkeypatch):  # noqa: F811
    s, _, result = kitchen
    monkeypatch.setattr(label_check, "class_names", lambda: None)  # the scan's labels, said so
    r = admin(api_app).get(URL)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "scan-labels" and body["classes_png"] is None
    h, w = s.image.shape[:2]
    assert body["photo_px"] == h * w
    codes, ours = _png(body["codes_png"]), _png(body["ours_png"])
    assert codes.shape == ours.shape == (body["height"], body["width"])
    assert set(np.unique(ours)) <= {0, 1, 2, 3}
    for kind in label_check.KINDS:
        k = body["kinds"][kind]
        assert k["model_px"] > 0 and k["ours_px"] > 0 and k["both_px"] > 0, kind
        assert k["model_px"] == k["both_px"] + k["model_only_px"]
        assert 0 < k["iou"] <= 1
    # the scan's own labels against its own surfaces: they agree closely on the floor
    assert body["kinds"]["floor"]["iou"] > 0.8


def test_the_check_with_the_models_classes(api_app, kitchen, monkeypatch):  # noqa: F811
    s, _, result = kitchen
    classes = np.where(result.labels == FLOOR, 3, np.where(result.labels == WALL, 0, 4)).astype(np.uint8)
    scan.save_scan("room1", dataclasses.replace(result, classes=classes))
    monkeypatch.setattr(label_check, "class_names", lambda: NAMES)
    body = admin(api_app).get(URL).json()
    assert body["source"] == "model" and body["class_names"] == NAMES
    got = _png(body["classes_png"])
    assert got.shape == (body["height"], body["width"]) and set(np.unique(got)) <= {0, 3, 4}
    assert body["kinds"]["countertop"]["model_px"] == 0  # this model said "cabinet" for the worktop


def test_only_the_admin(api_app):  # noqa: F811
    assert anonymous(api_app).get(URL).status_code == 401
    assert seller(api_app, "s@example.com").get(URL).status_code == 403


def test_without_a_scan_409(api_app, tmp_path):  # noqa: F811
    from app import storage

    scan.save_scan("room1", scan.RoomScan("unavailable", [], None))
    assert (storage.root() / "scans" / "room1").exists()
    r = admin(api_app).get(URL)
    assert r.status_code == 409 and r.json()["detail"] == "this room has no automatic scan"
    assert admin(api_app, "a2@example.com").get("/api/admin/rooms/0123456789abcdef/label-check").status_code == 404


@pytest.mark.parametrize("kind,counted", [("counter_edge", "countertop"), ("wall", "wall"), ("ceiling", None)])
def test_what_a_surface_counts_as(kind, counted):
    assert label_check.SURFACE_KIND.get(kind) == counted
