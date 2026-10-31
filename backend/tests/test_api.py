import cv2
import numpy as np
import pytest

from . import synthetic as syn


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    monkeypatch.delenv("MARBLE_SHOP_KEY", raising=False)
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

    from app.main import _texture, app

    _texture.cache_clear()
    return TestClient(app)


def _jpg(img):
    return cv2.imencode(".jpg", img)[1].tobytes()


def test_full_flow(client):
    r = client.post(
        "/api/marbles",
        files={"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")},
        data={"name": "Statuario", "width_mm": "1200", "height_mm": "600", "finish": "polished"},
    )
    assert r.status_code == 200, r.text
    marble = r.json()
    assert client.get("/api/marbles").json()[0]["id"] == marble["id"]

    img, _ = syn.make_room()
    r = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")})
    assert r.status_code == 200, r.text
    room = r.json()

    r = client.post(
        f"/api/rooms/{room['id']}/segment",
        json={"points": [[700, 650]], "labels": [1], "surface": "floor"},
    )
    assert r.status_code == 200, r.text
    seg = r.json()
    assert seg["overlay"].startswith("data:image/png;base64,")
    assert len(seg["quad"]) == 4
    assert seg["geometry_source"] in ("vanishing", "fallback")
    assert seg["focal_px"] > 0

    r = client.post(
        "/api/render",
        json={
            "room_id": room["id"], "mask_id": seg["mask_id"], "marble_id": marble["id"],
            "quad": seg["quad"], "quad_width_mm": seg["quad_width_mm"], "layout": "staggered",
        },
    )
    assert r.status_code == 200, r.text
    out = client.get(r.json()["image_url"])
    assert out.status_code == 200 and out.content[:2] == b"\xff\xd8"


def test_rejects_non_image(client):
    r = client.post("/api/rooms", files={"image": ("x.jpg", b"nope", "image/jpeg")})
    assert r.status_code == 400


def test_render_rejects_crossed_quad(client):
    marble = client.post(
        "/api/marbles",
        files={"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")},
        data={"name": "M", "width_mm": "600", "height_mm": "600"},
    ).json()
    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    seg = client.post(
        f"/api/rooms/{room['id']}/segment", json={"points": [[700, 650]], "labels": [1]}
    ).json()
    q = seg["quad"]
    r = client.post(
        "/api/render",
        json={"room_id": room["id"], "mask_id": seg["mask_id"], "marble_id": marble["id"],
              "quad": [q[0], q[2], q[1], q[3]], "quad_width_mm": 2000},
    )
    assert r.status_code == 400


def _post_marble(client, **extra):
    data = {"name": "M", "width_mm": "600", "height_mm": "600", **extra}
    return client.post(
        "/api/marbles", files={"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")}, data=data
    )


def test_marble_surfaces_and_sources(client):
    shop = _post_marble(client, surfaces="floor").json()
    c1 = _post_marble(client, source="customer", session_id="s1").json()
    _post_marble(client, source="customer", session_id="s2")

    assert shop["surfaces"] == ["floor"] and shop["source"] == "shop"
    assert c1["surfaces"] == ["floor", "wall", "countertop"] and c1["source"] == "customer"

    ids = {m["id"] for m in client.get("/api/marbles?session_id=s1").json()}
    assert ids == {shop["id"], c1["id"]}
    assert {m["id"] for m in client.get("/api/marbles").json()} == {shop["id"]}
    assert len(client.get("/api/marbles?all=true").json()) == 3

    assert _post_marble(client, surfaces="roof").status_code == 400
    assert _post_marble(client, surfaces=",").status_code == 400
    assert _post_marble(client, source="customer").status_code == 400
    assert _post_marble(client, source="bogus").status_code == 400
    # normalised: deduplicated, canonical order
    assert _post_marble(client, surfaces="countertop, floor,floor").json()["surfaces"] == [
        "floor", "countertop"]


def test_migrate_adds_marble_columns(tmp_path, monkeypatch):
    import sqlite3

    from sqlmodel import select

    from app import models, storage

    db = tmp_path / "marble.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE marble (id VARCHAR NOT NULL PRIMARY KEY, name VARCHAR NOT NULL, "
        "width_mm FLOAT NOT NULL, height_mm FLOAT NOT NULL, finish VARCHAR NOT NULL, "
        "image VARCHAR NOT NULL, created_at DATETIME NOT NULL)"
    )
    con.execute("INSERT INTO marble VALUES ('a','Old',600,600,'polished','a.jpg','2024-01-01 00:00:00')")
    con.commit()
    con.close()
    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    eng = models.engine()
    with eng.connect() as c:
        cols = {r[1] for r in c.exec_driver_sql("PRAGMA table_info(marble)")}
    assert {"surfaces", "source", "session_id"} <= cols
    with models.session() as s:
        m = s.exec(select(models.Marble)).one()
    assert m.surfaces == "floor,wall,countertop" and m.source == "shop" and m.session_id is None
    monkeypatch.setattr(models, "_engine", None)


# ------------------------------------------------------------------ room scan


class _StubLabeler:
    name = "stub"

    def __init__(self, labels):
        self.labels = labels

    def label(self, image_bgr):
        assert image_bgr.shape[:2] == self.labels.shape
        return self.labels


class _StubEstimator:
    name = "stub"

    def __init__(self, geo):
        self.geo = geo

    def estimate(self, image_bgr, focal_px=None):
        return self.geo


def _scene_room(client, monkeypatch, **scene_kw):
    from app.pipeline import depth, labels

    s = syn.Scene(yaw_deg=30, side_wall_x=-2000.0, counter=(-1500.0, 1500.0, 2600.0, 3200.0, 500.0),
                  **scene_kw)
    monkeypatch.setattr(labels, "get_labeler", lambda: _StubLabeler(s.labels))
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator(s.geometry(stride=4)))
    png = cv2.imencode(".png", s.image)[1].tobytes()
    r = client.post("/api/rooms", files={"image": ("r.png", png, "image/png")})
    assert r.status_code == 200, r.text
    return s, r.json()


def test_scan_on_upload(client, monkeypatch):
    s, room = _scene_room(client, monkeypatch)
    block = room["scan"]
    assert block["status"] == "ok"
    ids = {x["id"] for x in block["surfaces"]}
    assert {"floor", "wall-1", "wall-2", "counter-1"} <= ids
    for x in block["surfaces"]:
        assert set(x) == {"id", "kind", "label", "quad", "width_mm", "height_mm", "offset_mm"}
        assert len(x["quad"]) == 4 and len(x["offset_mm"]) == 2
        assert x["kind"] in ("floor", "wall", "countertop", "counter_edge")
    r = client.get(f"/api/rooms/{room['id']}/scan")
    assert r.status_code == 200
    assert r.json() == block
    assert client.get("/api/rooms/0123456789abcdef/scan").status_code == 404


def test_scan_unavailable_without_labeler(client):
    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    assert room["scan"] == {"status": "unavailable", "surfaces": []}
    assert client.get(f"/api/rooms/{room['id']}/scan").json() == {"status": "unavailable", "surfaces": []}

    # The manual flow still works.
    marble = _post_marble(client).json()
    seg = client.post(f"/api/rooms/{room['id']}/segment", json={"points": [[700, 650]], "labels": [1]}).json()
    r = client.post(
        "/api/render",
        json={"room_id": room["id"], "mask_id": seg["mask_id"], "marble_id": marble["id"],
              "quad": seg["quad"], "quad_width_mm": seg["quad_width_mm"]},
    )
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ compose


def _capture_renders(monkeypatch):
    """The composited images (before JPEG encoding) saved to "renders"."""
    from app import storage

    saved = []
    original = storage.save_image

    def save(kind, name, img, *a, **kw):
        if kind == "renders":
            saved.append(img.copy())
        return original(kind, name, img, *a, **kw)

    monkeypatch.setattr(storage, "save_image", save)
    return saved


def _layer(marble_id, surface_ids, **kw):
    return {"surface_ids": surface_ids, "marble_id": marble_id, "layout": "straight",
            "grout_mm": 2, "grout_color": "#d8d4cc", "rotation_deg": 0, **kw}


def test_compose_two_layers(client, monkeypatch):
    import numpy as np

    from app import storage
    from app.pipeline import scan
    from app.pipeline.labels import OBJECT

    s, room = _scene_room(client, monkeypatch, obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0))
    walls = [x["id"] for x in room["scan"]["surfaces"] if x["kind"] == "wall"]
    assert len(walls) >= 2
    floor_marble = _post_marble(client, surfaces="floor").json()
    wall_marble = _post_marble(client, surfaces="wall").json()
    saved = _capture_renders(monkeypatch)

    # Layer order does not matter: the floor is always rendered first.
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [
        _layer(wall_marble["id"], walls), _layer(floor_marble["id"], ["floor"], layout="staggered")]})
    assert r.status_code == 200, r.text
    assert r.json()["image_url"].startswith("/files/renders/")
    assert len(saved) == 1
    out = saved[0].astype(int)
    photo = storage.load_image("rooms", f"{room['id']}.jpg").astype(int)
    diff = np.abs(out - photo).max(-1)

    by_id = {x.id: x for x in scan.load_scan(room["id"]).surfaces}
    assert diff[by_id["floor"].alpha > 0.99].mean() > 10
    for w in walls:
        assert diff[by_id[w].alpha > 0.99].mean() > 10, w
    objects = s.labels == OBJECT
    assert objects.sum() > 100
    assert (diff[objects] == 0).all()


def test_compose_unknown_surface_400(client, monkeypatch):
    _, room = _scene_room(client, monkeypatch)
    marble = _post_marble(client).json()
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(marble["id"], ["wall-9"])]})
    assert r.status_code == 400
    assert "wall-9" in r.json()["detail"]


def test_compose_wrong_kind_400(client, monkeypatch):
    _, room = _scene_room(client, monkeypatch)
    marble = _post_marble(client, surfaces="floor").json()
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(marble["id"], ["wall-1"])]})
    assert r.status_code == 400
    # A countertop product also covers the countertop's front edge.
    counter = _post_marble(client, surfaces="countertop").json()
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(counter["id"], ["counter-1"])]})
    assert r.status_code == 200, r.text


def test_compose_without_scan_409(client):
    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    marble = _post_marble(client).json()
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(marble["id"], ["floor"])]})
    assert r.status_code == 409
    assert r.json()["detail"] == "this room has no automatic scan"


# ------------------------------------------------------------------ intrinsic shading


class _StubDecomposer:
    name = "stub"

    def __init__(self, band=None):
        self.band, self.calls = band, 0  # band: rows (y0, y1) in shadow

    def shading(self, image_bgr):
        self.calls += 1
        s = np.ones(image_bgr.shape[:2], np.float32)
        if self.band:
            s[self.band[0]:self.band[1]] = 0.3
        return s


def test_upload_caches_shading(client, monkeypatch):
    from app.pipeline import intrinsic

    dec = _StubDecomposer()
    monkeypatch.setattr(intrinsic, "get_decomposer", lambda: dec)
    s, room = _scene_room(client, monkeypatch)
    assert dec.calls == 1
    cached = intrinsic.load_shading(room["id"])
    assert cached is not None and cached.shape == (room["height"], room["width"])
    assert np.allclose(cached, 1.0)


def test_upload_without_decomposer_caches_nothing(client):
    from app.pipeline import intrinsic

    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    assert not intrinsic.shading_path(room["id"]).exists()


def test_compose_uses_cached_shading(client, monkeypatch):
    from app.pipeline import intrinsic, scan

    s, room = _scene_room(client, monkeypatch)  # no decomposer: no cached shading
    floor = scan.load_scan(room["id"]).surfaces[0]
    assert floor.id == "floor"
    ys = np.nonzero((floor.alpha > 0.99).any(1))[0]
    y0 = int(ys[0] + 0.6 * (ys[-1] - ys[0]))
    band = (y0, y0 + 30)
    marble = _post_marble(client).json()
    saved = _capture_renders(monkeypatch)
    body = {"layers": [_layer(marble["id"], ["floor"])]}

    assert client.post(f"/api/rooms/{room['id']}/compose", json=body).status_code == 200
    intrinsic.save_shading(room["id"], _StubDecomposer(band).shading(s.image))
    assert client.post(f"/api/rooms/{room['id']}/compose", json=body).status_code == 200
    old, new = (x.astype(float).mean(-1) for x in saved)

    on = floor.alpha > 0.99
    in_band = on.copy()
    in_band[: band[0] + 5] = in_band[band[1] - 5:] = False
    ratio = new[in_band].mean() / old[in_band].mean()
    assert ratio < 0.75  # the cached shadow is on the new tile


def test_render_uses_cached_shading(client, monkeypatch):
    from app.pipeline import intrinsic

    img, mask = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    marble = _post_marble(client).json()
    seg = client.post(f"/api/rooms/{room['id']}/segment", json={"points": [[700, 650]], "labels": [1]}).json()
    body = {"room_id": room["id"], "mask_id": seg["mask_id"], "marble_id": marble["id"],
            "quad": seg["quad"], "quad_width_mm": seg["quad_width_mm"], "finish": "matte"}
    saved = _capture_renders(monkeypatch)

    assert client.post("/api/render", json=body).status_code == 200  # no cached shading
    intrinsic.save_shading(room["id"], _StubDecomposer((620, 660)).shading(img))
    assert client.post("/api/render", json=body).status_code == 200
    old, new = (x.astype(float).mean(-1) for x in saved)
    sel = np.zeros_like(mask)
    sel[630:650, 450:900] = True
    sel &= mask
    assert new[sel].mean() / old[sel].mean() < 0.75


def _wall_click(s, alpha):
    """A click in the middle of the surface `alpha` (on a wall label)."""
    import numpy as np

    from app.pipeline.labels import WALL

    inside = (alpha > 0.99) & (s.labels == WALL)
    ys, xs = np.nonzero(inside)
    x, y = int(np.median(xs)), int(np.median(ys))
    assert inside[y, x]
    return [float(x), float(y)]


def test_manual_surface_joins_scan(client, monkeypatch):
    from app.pipeline import scan

    s, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    before = room["scan"]["surfaces"]
    n_walls = sum(x["kind"] == "wall" for x in before)
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == f"wall-{n_walls}")
    seg = client.post(f"/api/rooms/{rid}/segment",
                      json={"points": [_wall_click(s, wall.alpha)], "labels": [1], "surface": "wall"})
    assert seg.status_code == 200, seg.text
    seg = seg.json()
    body = {"kind": "wall", "mask_id": seg["mask_id"], "quad": seg["quad"],
            "quad_width_mm": seg["quad_width_mm"], "quad_height_mm": seg["quad_height_mm"]}

    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json=body)
    assert r.status_code == 200, r.text
    block = r.json()
    new_id = f"wall-{n_walls + 1}"
    added = next(x for x in block["surfaces"] if x["id"] == new_id)
    assert added["kind"] == "wall" and added["label"] == f"Wall {n_walls + 1}"
    assert len(block["surfaces"]) == len(before) + 1
    assert client.get(f"/api/rooms/{rid}/scan").json() == block

    marble = _post_marble(client).json()
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(marble["id"], [new_id])]})
    assert r.status_code == 200, r.text

    # Replacing keeps the id; the height may be derived from the quad.
    del body["quad_height_mm"]
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={**body, "replaces": "wall-1"})
    assert r.status_code == 200, r.text
    assert [x["id"] for x in r.json()["surfaces"]] == [x["id"] for x in block["surfaces"]]
    assert r.json()["surfaces"] != block["surfaces"]
    # replaces must name a surface of the same kind; quads must be valid.
    assert client.post(f"/api/rooms/{rid}/scan/surfaces", json={**body, "replaces": "floor"}).status_code == 400
    assert client.post(f"/api/rooms/{rid}/scan/surfaces", json={**body, "replaces": "wall-9"}).status_code == 400
    q = body["quad"]
    twisted = {**body, "quad": [q[0], q[2], q[1], q[3]]}
    assert client.post(f"/api/rooms/{rid}/scan/surfaces", json=twisted).status_code == 400


def test_manual_surface_without_scan(client):
    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    seg = client.post(f"/api/rooms/{room['id']}/segment", json={"points": [[700, 650]], "labels": [1]}).json()
    r = client.post(f"/api/rooms/{room['id']}/scan/surfaces",
                    json={"kind": "floor", "mask_id": seg["mask_id"], "quad": seg["quad"],
                          "quad_width_mm": seg["quad_width_mm"]})
    assert r.status_code == 200, r.text
    block = r.json()
    assert block["status"] == "ok" and [x["id"] for x in block["surfaces"]] == ["floor"]
    marble = _post_marble(client).json()
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(marble["id"], ["floor"])]})
    assert r.status_code == 200, r.text


def test_compose_unavailable_scan_409(client):
    from app.pipeline import scan

    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    scan.save_scan(room["id"], scan.RoomScan("unavailable"))
    assert client.get(f"/api/rooms/{room['id']}/scan").json()["status"] == "unavailable"
    marble = _post_marble(client).json()
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(marble["id"], ["floor"])]})
    assert r.status_code == 409
    assert r.json()["detail"] == "this room has no automatic scan"


def test_manual_countertop_replace_drops_edge(client, monkeypatch):
    import numpy as np

    from app import storage
    from app.pipeline import scan

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    ids = [x["id"] for x in room["scan"]["surfaces"]]
    assert {"counter-1", "counter-1-edge"} <= set(ids)
    top = next(x for x in scan.load_scan(rid).surfaces if x.id == "counter-1")
    # The customer's selection of the countertop (here: the scanned one, by hand).
    mask_id = storage.new_id()
    storage.save_image("masks", f"{mask_id}.png", (top.alpha >= 0.5).astype(np.uint8) * 255)

    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "countertop", "mask_id": mask_id, "quad": top.plane.quad.tolist(),
        "quad_width_mm": top.plane.width_mm, "replaces": "counter-1"})
    assert r.status_code == 200, r.text
    after = [x["id"] for x in r.json()["surfaces"]]
    assert after == [i for i in ids if i != "counter-1-edge"]
    assert client.get(f"/api/rooms/{rid}/scan").json() == r.json()
    assert not (storage.root() / "scans" / rid / "counter-1-edge.png").exists()

    marble = _post_marble(client, surfaces="countertop").json()
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(marble["id"], ["counter-1"])]})
    assert r.status_code == 200, r.text


def test_concurrent_manual_surfaces_both_kept(client, monkeypatch):
    """Two hand-added walls at the same time: the scan's load-modify-save is per-room
    serialised, so neither is lost; files are written atomically (no temp files left)."""
    import threading
    import time

    from app import storage
    from app.pipeline import coverage, scan

    s, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    n_walls = sum(x["kind"] == "wall" for x in room["scan"]["surfaces"])
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    seg = client.post(f"/api/rooms/{rid}/segment",
                      json={"points": [_wall_click(s, wall.alpha)], "labels": [1], "surface": "wall"}).json()
    body = {"kind": "wall", "mask_id": seg["mask_id"], "quad": seg["quad"],
            "quad_width_mm": seg["quad_width_mm"], "quad_height_mm": seg["quad_height_mm"]}
    slow = coverage.object_alpha

    def object_alpha(*a, **kw):  # between the scan's load and its save
        time.sleep(0.3)
        return slow(*a, **kw)

    monkeypatch.setattr(coverage, "object_alpha", object_alpha)
    codes = []
    threads = [threading.Thread(target=lambda: codes.append(
        client.post(f"/api/rooms/{rid}/scan/surfaces", json=body).status_code)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert codes == [200, 200]
    walls = [x["id"] for x in client.get(f"/api/rooms/{rid}/scan").json()["surfaces"] if x["kind"] == "wall"]
    assert walls == [f"wall-{i}" for i in range(1, n_walls + 3)]
    assert not list((storage.root() / "scans" / rid).glob("*.tmp"))


def test_replace_the_only_wall(client, monkeypatch):
    """"Fix a surface" on a room with one wall replaces it: still exactly one wall."""
    import numpy as np

    from app import storage
    from app.pipeline import depth, labels, scan

    s = syn.Scene()
    monkeypatch.setattr(labels, "get_labeler", lambda: _StubLabeler(s.labels))
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator(s.geometry(stride=4)))
    png = cv2.imencode(".png", s.image)[1].tobytes()
    room = client.post("/api/rooms", files={"image": ("r.png", png, "image/png")}).json()
    rid = room["id"]
    assert [x["id"] for x in room["scan"]["surfaces"] if x["kind"] == "wall"] == ["wall-1"]
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    mask_id = storage.new_id()
    storage.save_image("masks", f"{mask_id}.png", (wall.alpha >= 0.5).astype(np.uint8) * 255)
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "wall", "mask_id": mask_id, "quad": wall.plane.quad.tolist(),
        "quad_width_mm": wall.plane.width_mm, "replaces": "wall-1"})
    assert r.status_code == 200, r.text
    assert [x["id"] for x in r.json()["surfaces"] if x["kind"] == "wall"] == ["wall-1"]


def test_shop_key_guards_shop_endpoints(client, monkeypatch):
    """With MARBLE_SHOP_KEY set, listing everything, shop uploads and deletes need the
    X-Shop-Key header; customer uploads and their own listing stay open."""
    monkeypatch.setenv("MARBLE_SHOP_KEY", "s3cret")
    key, wrong = {"X-Shop-Key": "s3cret"}, {"X-Shop-Key": "nope"}
    files = {"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")}
    data = {"name": "Shop tile", "width_mm": "600", "height_mm": "600", "source": "shop"}

    assert client.post("/api/marbles", files=files, data=data).status_code == 403
    assert client.post("/api/marbles", files=files, data=data, headers=wrong).status_code == 403
    r = client.post("/api/marbles", files=files, data=data, headers=key)
    assert r.status_code == 200, r.text
    shop = r.json()
    mine = _post_marble(client, source="customer", session_id="s1")
    assert mine.status_code == 200, mine.text
    _post_marble(client, source="customer", session_id="s2")

    assert client.get("/api/marbles?all=true").status_code == 403
    assert client.get("/api/marbles?all=true", headers=wrong).status_code == 403
    assert len(client.get("/api/marbles?all=true", headers=key).json()) == 3
    ids = {m["id"] for m in client.get("/api/marbles?session_id=s1").json()}
    assert ids == {shop["id"], mine.json()["id"]}

    assert client.delete(f"/api/marbles/{shop['id']}").status_code == 403
    assert client.delete(f"/api/marbles/{shop['id']}", headers=wrong).status_code == 403
    assert client.delete(f"/api/marbles/{shop['id']}", headers=key).status_code == 200


def test_shop_key_unset_is_open(client, monkeypatch):
    monkeypatch.delenv("MARBLE_SHOP_KEY", raising=False)
    shop = _post_marble(client).json()
    assert client.get("/api/marbles?all=true").status_code == 200
    assert client.delete(f"/api/marbles/{shop['id']}").status_code == 200
