"""The slab's edge as a property of the product: its thickness, its overhang and
how its corner is finished.

The thickness is what the render draws the countertop's front face with, so it
is the product's and not the room's: the scan keeps the geometry of the seam and
the band follows from the product in hand (a room can be seen with a 20 mm slab
and with a 40 mm one, without being scanned again).
"""
from __future__ import annotations

import cv2
import numpy as np
import pytest
from sqlmodel import select

from . import synthetic as syn


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    monkeypatch.setenv("MARBLE_PBKDF2_ROUNDS", "10000")
    from app import models, storage
    from app.pipeline import depth, intrinsic, labels, segment

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    monkeypatch.setattr(segment, "_segmenter", None)
    monkeypatch.setattr(depth, "_estimator", None)
    monkeypatch.setattr(depth, "_failed", False)
    monkeypatch.setattr(labels, "_labeler", None)
    monkeypatch.setattr(labels, "_failed", False)
    monkeypatch.setattr(intrinsic, "_decomposer", None)
    monkeypatch.setattr(intrinsic, "_failed", False)
    from fastapi.testclient import TestClient

    from app.main import app
    from app.products import product_texture

    product_texture.cache_clear()
    return TestClient(app)


@pytest.fixture()
def seller_client(client):
    """A signed-in seller: a client of its own, on the same database."""
    from app.main import app
    from tests.people import seller

    return seller(app, "seller@example.com")


def _png(size=(40, 60)):
    img = np.full((*size, 3), 200, np.uint8)
    return cv2.imencode(".png", img)[1].tobytes()


def test_the_defaults(client):
    r = client.post("/api/marbles", files={"image": ("m.png", _png(), "image/png")},
                    data={"name": "Slab", "width_mm": "600", "height_mm": "300"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["thickness_mm"] == 20
    assert body["overhang_mm"] == 20
    assert body["edge_profile"] == "square"
    # the photo is 60 px wide and the slab 600 mm: the crop keeps the width
    assert body["source_px_per_mm"] == pytest.approx(60 / 600, rel=0.05)


def test_a_new_saved_tile_defaults_to_a_square_edge(seller_client):
    r = seller_client.post("/api/seller/tiles", files={"image": ("m.png", _png(), "image/png")},
                           data={"name": "Slab", "width_mm": "600", "height_mm": "300",
                                 "surfaces": "countertop"})
    assert r.status_code == 200, r.text
    assert r.json()["thickness_mm"] == 20
    assert r.json()["edge_profile"] == "square"


def test_the_values_are_taken_and_checked(client):
    data = {"name": "Slab", "width_mm": "600", "height_mm": "300",
            "thickness_mm": "20.5", "overhang_mm": "12.5", "edge_profile": "square"}
    r = client.post("/api/marbles", files={"image": ("m.png", _png(), "image/png")}, data=data)
    assert r.status_code == 200, r.text
    assert r.json()["thickness_mm"] == 20.5
    assert r.json()["overhang_mm"] == 12.5
    assert r.json()["edge_profile"] == "square"
    # out of range and a bad value are refused
    for bad in ({"thickness_mm": "5"}, {"thickness_mm": "500"}, {"overhang_mm": "-1"},
                {"overhang_mm": "80"}, {"edge_profile": "round"}):
        r = client.post("/api/marbles",
                        files={"image": ("m.png", _png(), "image/png")},
                        data={**data, **bad})
        assert r.status_code == 422, (bad, r.status_code, r.text)


def test_a_product_can_be_changed(seller_client):
    r = seller_client.post("/api/marbles", files={"image": ("m.png", _png(), "image/png")},
                           data={"name": "Slab", "width_mm": "600", "height_mm": "300"})
    mid = r.json()["id"]
    r = seller_client.put(f"/api/marbles/{mid}", json={"thickness_mm": 60, "edge_profile": "square"})
    assert r.status_code == 200, r.text
    assert r.json()["thickness_mm"] == 60
    assert r.json()["edge_profile"] == "square"
    r = seller_client.put(f"/api/marbles/{mid}", json={"thickness_mm": 500})
    assert r.status_code == 422


def test_publishing_copies_the_edge(seller_client):
    r = seller_client.post("/api/seller/tiles", files={"image": ("m.png", _png(), "image/png")},
                           data={"name": "Slab", "width_mm": "600", "height_mm": "300",
                                 "surfaces": "countertop", "thickness_mm": "30",
                                 "overhang_mm": "10", "edge_profile": "square"})
    assert r.status_code == 200, r.text
    tile = r.json()
    assert tile["thickness_mm"] == 30 and tile["edge_profile"] == "square"
    r = seller_client.post(f"/api/seller/tiles/{tile['id']}/publish", json={})
    assert r.status_code == 200, r.text
    marble = r.json()
    assert marble["thickness_mm"] == 30
    assert marble["overhang_mm"] == 10
    assert marble["edge_profile"] == "square"


def test_the_migration_gives_the_old_products_the_defaults(tmp_path, monkeypatch):
    """A database made before the edge fields opens, with the defaults."""
    import sqlite3

    from app import models

    db = tmp_path / "marble.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE marble (id VARCHAR PRIMARY KEY, name VARCHAR, width_mm FLOAT, "
                "height_mm FLOAT, finish VARCHAR, image VARCHAR, created_at DATETIME)")
    con.execute("INSERT INTO marble VALUES ('a', 'Old', 600, 300, 'polished', 'a.jpg', '2026-01-01')")
    con.commit()
    con.close()

    monkeypatch.setattr(models, "_engine", None)
    monkeypatch.setattr(models.storage, "ROOT", tmp_path)
    eng = models.engine()
    with eng.connect() as c:
        cols = {r[1] for r in c.exec_driver_sql("PRAGMA table_info(marble)")}
    assert {"thickness_mm", "overhang_mm", "edge_profile"} <= cols
    with models.session() as s:
        m = s.get(models.Marble, "a")
    assert m.thickness_mm == 20 and m.overhang_mm == 20 and m.edge_profile == "eased"
    monkeypatch.setattr(models, "_engine", None)


# ------------------------------------------------------------------ the thickness


def _scene_room(client, monkeypatch):
    from app.pipeline import depth, labels

    class _StubLabeler:
        name = "stub"

        def __init__(self, labels):
            self.labels = labels

        def label(self, image_bgr):
            return self.labels

    class _StubEstimator:
        name = "stub"

        def __init__(self, geo):
            self.geo = geo

        def estimate(self, image_bgr, focal_px=None):
            return self.geo

    s = syn.Scene(yaw_deg=30, side_wall_x=-2000.0,
                  counter=(-1500.0, 1500.0, 2600.0, 3200.0, 500.0))
    monkeypatch.setattr(labels, "get_labeler", lambda: _StubLabeler(s.labels))
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator(s.geometry(stride=4)))
    png = cv2.imencode(".png", s.image)[1].tobytes()
    r = client.post("/api/rooms", files={"image": ("r.png", png, "image/png")})
    assert r.status_code == 200, r.text
    return s, r.json()


def test_the_band_follows_the_products_thickness(client, monkeypatch):
    """The same room, two slabs: the front face is as thick as the slab."""
    from app import storage
    from app.pipeline import scan

    s, room = _scene_room(client, monkeypatch)
    room_scan = scan.load_scan(room["id"])
    edge = next(x for x in room_scan.surfaces if x.kind == "counter_edge")
    assert edge.edge, "the scan keeps the geometry of the band"
    photo = storage.load_image("rooms", f"{room['id']}.jpg")

    def height(thickness):
        """The band's height in rows (the thickness in millimetres on the plane).

        Measured before the object cut: the cabinet is right below the slab, and
        the cut would take a row or two off the bottom.
        """
        from app.pipeline import slab_edge

        g = edge.edge
        cols = slab_edge.columns_from_ranges(g["col_ranges"])
        band = slab_edge.band_mask(np.array(g["top_normal"]), g["top_distance"],
                                   np.array(g["face_normal"]), g["face_distance"],
                                   cols, photo.shape[:2], g["focal_px"],
                                   photo.shape[1] / 2, photo.shape[0] / 2,
                                   np.array(g["down"]), thickness)
        rows = []
        for c in cols:
            r = np.nonzero(band[:, c])[0]
            if len(r):
                rows.append(len(r))
        return float(np.median(rows))

    thin, thick = height(20.0), height(60.0)
    assert thin < thick
    # the same plane, so the same scale: 20 mm is about a third of 60 mm
    assert 0.2 < thin / thick < 0.5, (thin, thick)


def test_the_products_edge_profile_reaches_the_render(seller_client, monkeypatch):
    """Square and eased are product choices, not one global rendering switch."""
    from app import storage

    monkeypatch.setenv("MARBLE_SLAB_EDGE", "on")
    _scene, room = _scene_room(seller_client, monkeypatch)
    top = next(s for s in room["scan"]["surfaces"] if s["kind"] == "countertop")

    r = seller_client.post("/api/marbles", files={"image": ("m.png", _png(), "image/png")},
                           data={"name": "Slab", "width_mm": "600", "height_mm": "300",
                                 "surfaces": "countertop", "thickness_mm": "20",
                                 "edge_profile": "square"})
    assert r.status_code == 200, r.text
    marble = r.json()

    def compose(**edge):
        layer = {"surface_ids": [top["id"]], "marble_id": marble["id"],
                 "layout": "continuous", "grout_mm": 2.0,
                 "grout_color": "#d8d4cc", "rotation_deg": 0.0, **edge}
        r = seller_client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [layer]})
        assert r.status_code == 200, r.text
        name = r.json()["image_url"].rsplit("/", 1)[1]
        return cv2.imdecode(np.fromfile(str(storage.root() / "renders" / name), np.uint8),
                            cv2.IMREAD_COLOR)

    square = compose()
    thick = compose(thickness_mm=60, overhang_mm=30)
    assert not np.array_equal(square, thick), "the room edge override did not change the render"
    r = seller_client.put(f"/api/marbles/{marble['id']}", json={"edge_profile": "eased"})
    assert r.status_code == 200, r.text
    eased = compose()
    assert not np.array_equal(square, eased), "the product's edge profile did not change the render"
    # the rounded and chamfered profiles are products' choices too, and each one shows
    seen = {"square": square, "eased": eased}
    for profile in ("bevel", "half_bullnose", "full_bullnose"):
        r = seller_client.put(f"/api/marbles/{marble['id']}", json={"edge_profile": profile})
        assert r.status_code == 200, r.text
        assert r.json()["edge_profile"] == profile
        img = compose()
        for other, earlier in seen.items():
            assert not np.array_equal(img, earlier), f"{profile} renders like {other}"
        seen[profile] = img
    # and the room preview may override the product's profile
    preview = compose(edge_profile="square")
    assert np.array_equal(preview, square)


def test_an_old_scan_keeps_its_band(client, monkeypatch):
    """A scan made before the geometry was kept keeps the band it was made with."""
    from app import models, storage
    from app.pipeline import scan

    s, room = _scene_room(client, monkeypatch)
    room_scan = scan.load_scan(room["id"])
    edge = next(x for x in room_scan.surfaces if x.kind == "counter_edge")
    assert edge.edge
    # an old scan: no geometry
    edge.edge = None
    scan.save_scan(room["id"], room_scan)
    again = scan.load_scan(room["id"])
    edge2 = next(x for x in again.surfaces if x.kind == "counter_edge")
    assert edge2.edge is None
    assert (edge2.alpha >= 0.5).sum() > 0, "the band is still there"
