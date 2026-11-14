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


def _exif_jpeg(img, f35=26):
    """A JPEG that carries the photo's focal length (FocalLengthIn35mmFilm)."""
    import io

    from PIL import Image

    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    exif = pil.getexif()
    exif[0x8769] = {41989: f35}
    buf = io.BytesIO()
    pil.save(buf, "JPEG", quality=90, exif=exif)
    return buf.getvalue()


def test_room_upload_uses_the_exif_focal_from_the_browsers_head(client):
    """The browser shrinks the photo (which drops the EXIF block) and sends the
    first 64 KB of the original along, so the server still knows the real focal
    length instead of guessing it."""
    from app import models
    from app.pipeline import geometry

    img, _ = syn.make_room()
    head = _exif_jpeg(img)[: 64 * 1024]
    r = client.post(
        "/api/rooms",
        files={
            "image": ("r.jpg", _jpg(img), "image/jpeg"),
            "exif_head": ("head.jpg", head, "image/jpeg"),
        },
    )
    assert r.status_code == 200, r.text
    with models.session() as s:
        room = s.get(models.Room, r.json()["id"])
    assert room.focal_source == "exif"
    assert room.focal_exif_px == pytest.approx(geometry.focal_from_35mm(26, room.width, room.height))
    assert room.focal_px == pytest.approx(room.focal_exif_px)
    # the diagnostic: we know the head arrived (and that it had no usable tag)
    assert room.exif_head_received is True


def test_room_upload_records_that_no_head_arrived(client):
    """Without the head the server cannot know whether the photo had an EXIF focal
    or the browser simply did not send it."""
    from app import models

    img, _ = syn.make_room()
    r = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")})
    assert r.status_code == 200, r.text
    with models.session() as s:
        room = s.get(models.Room, r.json()["id"])
    assert room.exif_head_received is False
    assert room.focal_exif_px is None


def test_room_upload_survives_an_unusable_exif_head(client):
    """A head that carries no EXIF (or is not a JPEG at all) is ignored."""
    from app import models

    img, _ = syn.make_room()
    r = client.post(
        "/api/rooms",
        files={
            "image": ("r.jpg", _jpg(img), "image/jpeg"),
            "exif_head": ("head.jpg", b"\xff\xd8 not a jpeg", "image/jpeg"),
        },
    )
    assert r.status_code == 200, r.text
    with models.session() as s:
        room = s.get(models.Room, r.json()["id"])
    assert room.focal_exif_px is None


def test_exif_focal_survives_a_truncated_buffer():
    """The EXIF block sits at the start of a JPEG, so a short head still has it;
    a truncated one must not raise (it only means: no focal length known)."""
    from app.main import _exif_focal

    img, _ = syn.make_room()
    data = _exif_jpeg(img)
    assert _exif_focal(data[:1024], 960, 720) == pytest.approx(26 / 36 * 960)
    assert _exif_focal(b"\xff\xd8 truncated", 960, 720) is None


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


def _saved_tile(client, **extra):
    data = {"name": "Slab", "width_mm": "1200", "height_mm": "600", **extra}
    return client.post("/api/shop/tiles",
                       files={"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")}, data=data)


def test_saved_tiles_are_kept_out_of_the_catalogue(client):
    """The shop's own tiles: stored, editable, and not in the customers' catalogue."""
    from app import storage

    r = _saved_tile(client, surfaces="floor")
    assert r.status_code == 200, r.text
    tile = r.json()
    assert tile["name"] == "Slab" and tile["surfaces"] == ["floor"]
    assert tile["image_url"] == f"/files/tiles/{tile['id']}.jpg"
    assert (storage.root() / "tiles" / f"{tile['id']}.jpg").exists()

    # the customers do not see it: not in the catalogue, not in anyone's listing
    assert client.get("/api/marbles").json() == []
    assert client.get("/api/marbles?all=true").json() == []

    # the shop does
    tiles = client.get("/api/shop/tiles").json()
    assert [t["id"] for t in tiles] == [tile["id"]]

    # it can be changed (the photo stays)
    r = client.put(f"/api/shop/tiles/{tile['id']}",
                   json={"name": "Statuario", "width_mm": 600, "height_mm": 600,
                         "finish": "honed", "surfaces": "wall,countertop"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Statuario"
    assert (r.json()["width_mm"], r.json()["height_mm"]) == (600, 600)
    assert r.json()["finish"] == "honed" and r.json()["surfaces"] == ["wall", "countertop"]
    assert client.put("/api/shop/tiles/0123456789abcdef", json={"name": "x"}).status_code == 404
    assert client.put(f"/api/shop/tiles/{tile['id']}", json={"surfaces": "roof"}).status_code == 400
    assert client.put(f"/api/shop/tiles/{tile['id']}", json={"width_mm": 0}).status_code == 422


def test_publishing_a_saved_tile_puts_it_in_the_catalogue(client):
    """Publishing copies the photo, so the saved tile and the catalogue entry stay apart."""
    from app import storage

    tile = _saved_tile(client, surfaces="floor").json()
    r = client.post(f"/api/shop/tiles/{tile['id']}/publish", json={})
    assert r.status_code == 200, r.text
    marble = r.json()
    assert marble["name"] == tile["name"] and marble["surfaces"] == ["floor"]
    assert marble["source"] == "shop" and marble["image_url"].startswith("/files/marbles/")
    assert client.get("/api/marbles").json()[0]["id"] == marble["id"]

    # the same slab in another size: the catalogue entry may differ from the saved tile
    r = client.post(f"/api/shop/tiles/{tile['id']}/publish",
                    json={"name": "Slab 60", "width_mm": 600, "height_mm": 600, "surfaces": "floor,wall"})
    assert r.status_code == 200, r.text
    other = r.json()
    assert (other["width_mm"], other["height_mm"]) == (600, 600)
    assert other["surfaces"] == ["floor", "wall"]
    # the saved tile is unchanged
    assert client.get("/api/shop/tiles").json()[0]["width_mm"] == 1200

    # deleting the catalogue entry keeps the saved tile (and its photo)
    assert client.delete(f"/api/marbles/{marble['id']}").status_code == 200
    assert client.get("/api/shop/tiles").json()[0]["id"] == tile["id"]
    assert (storage.root() / "tiles" / f"{tile['id']}.jpg").exists()

    # deleting the saved tile keeps the catalogue
    assert client.delete(f"/api/shop/tiles/{tile['id']}").status_code == 200
    assert client.get("/api/shop/tiles").json() == []
    assert client.get("/api/marbles").json()[0]["id"] == other["id"]
    assert client.delete(f"/api/shop/tiles/{tile['id']}").status_code == 404


def test_the_shop_tile_library_needs_the_shop_key(client, monkeypatch):
    monkeypatch.setenv("MARBLE_SHOP_KEY", "s3cret")
    key, wrong = {"X-Shop-Key": "s3cret"}, {"X-Shop-Key": "nope"}
    files = {"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")}
    data = {"name": "Slab", "width_mm": "600", "height_mm": "600"}

    assert client.get("/api/shop/tiles").status_code == 403
    assert client.get("/api/shop/tiles", headers=wrong).status_code == 403
    assert client.post("/api/shop/tiles", files=files, data=data).status_code == 403
    r = client.post("/api/shop/tiles", files=files, data=data, headers=key)
    assert r.status_code == 200, r.text
    tile = r.json()
    assert client.put(f"/api/shop/tiles/{tile['id']}", json={"name": "x"}, headers=wrong).status_code == 403
    assert client.post(f"/api/shop/tiles/{tile['id']}/publish", json={}, headers=wrong).status_code == 403
    assert client.delete(f"/api/shop/tiles/{tile['id']}", headers=wrong).status_code == 403
    assert client.delete(f"/api/shop/tiles/{tile['id']}", headers=key).status_code == 200


def test_the_shop_can_change_a_product_in_the_catalogue(client):
    """The catalogue's products are editable: their details and their photo."""
    from app import storage

    product = _post_marble(client, name="Statuario", surfaces="floor").json()
    r = client.put(f"/api/marbles/{product['id']}",
                   json={"name": "Statuario White", "width_mm": 600, "height_mm": 600,
                         "finish": "honed", "surfaces": "floor,wall,countertop"})
    assert r.status_code == 200, r.text
    changed = r.json()
    assert changed["name"] == "Statuario White"
    assert (changed["width_mm"], changed["height_mm"]) == (600, 600)
    assert changed["finish"] == "honed"
    assert changed["surfaces"] == ["floor", "wall", "countertop"]
    assert client.get(f"/api/marbles/{product['id']}").json()["name"] == "Statuario White"

    # a new photo
    r = client.post(f"/api/marbles/{product['id']}/photo",
                    files={"image": ("m.jpg", _jpg(syn.make_marble(seed=2)), "image/jpeg")})
    assert r.status_code == 200, r.text
    assert r.json()["image_url"] != product["image_url"]
    assert (storage.root() / "marbles" / f"{product['id']}.jpg").exists() is False  # the old one went

    # a customer's tile is not the shop's to change
    own = _post_marble(client, source="customer", session_id="s1").json()
    assert client.put(f"/api/marbles/{own['id']}", json={"name": "x"}).status_code == 400
    assert client.post(f"/api/marbles/{own['id']}/photo",
                       files={"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")}).status_code == 400
    assert client.put("/api/marbles/0123456789abcdef", json={"name": "x"}).status_code == 404
    assert client.put(f"/api/marbles/{product['id']}", json={"surfaces": "roof"}).status_code == 400


def test_one_product_by_its_id(client):
    product = _post_marble(client).json()
    assert client.get(f"/api/marbles/{product['id']}").json()["id"] == product["id"]
    assert client.get("/api/marbles/0123456789abcdef").status_code == 404


def test_the_shop_key_guards_the_catalogue_changes(client, monkeypatch):
    product = _post_marble(client).json()
    monkeypatch.setenv("MARBLE_SHOP_KEY", "s3cret")
    key, wrong = {"X-Shop-Key": "s3cret"}, {"X-Shop-Key": "nope"}
    files = {"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")}
    assert client.put(f"/api/marbles/{product['id']}", json={"name": "x"}).status_code == 403
    assert client.put(f"/api/marbles/{product['id']}", json={"name": "x"}, headers=wrong).status_code == 403
    assert client.post(f"/api/marbles/{product['id']}/photo", files=files).status_code == 403
    r = client.put(f"/api/marbles/{product['id']}", json={"name": "x"}, headers=key)
    assert r.status_code == 200, r.text
    assert client.post(f"/api/marbles/{product['id']}/photo", files=files, headers=key).status_code == 200


def test_the_shop_history_says_what_it_changed(client):
    """The shop's history: what it did to its photos, newest first."""
    tile = _saved_tile(client, name="Statuario").json()
    client.put(f"/api/shop/tiles/{tile['id']}", json={"width_mm": 600})
    client.post(f"/api/shop/tiles/{tile['id']}/publish", json={})
    client.delete(f"/api/shop/tiles/{tile['id']}")

    events = client.get("/api/shop/history").json()
    assert [e["kind"] for e in events] == ["tile_forgotten", "tile_published", "tile_edited", "tile_saved"]
    assert "Statuario" in events[-1]["what"] and events[-1]["tile_id"] == tile["id"]
    # the forgotten tile's photo is gone, so it has no picture any more
    assert events[0]["image_url"] is None
    assert events[1]["image_url"].startswith("/files/marbles/")
    assert events[2]["details"]["changed"] == ["width"]
    # the times are there and in UTC
    assert events[0]["at"].endswith("+00:00")


def test_the_shop_history_needs_the_shop_key(client, monkeypatch):
    monkeypatch.setenv("MARBLE_SHOP_KEY", "s3cret")
    assert client.get("/api/shop/history").status_code == 403
    assert client.get("/api/shop/history", headers={"X-Shop-Key": "nope"}).status_code == 403
    assert client.get("/api/shop/history", headers={"X-Shop-Key": "s3cret"}).status_code == 200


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
        assert set(x) == {"id", "kind", "label", "quad", "width_mm", "height_mm", "offset_mm", "splits", "parts"}
        assert x["splits"] == [] and x["parts"] == {}
        assert len(x["quad"]) == 4 and len(x["offset_mm"]) == 2
        assert x["kind"] in ("floor", "wall", "countertop", "counter_edge")
    r = client.get(f"/api/rooms/{room['id']}/scan")
    assert r.status_code == 200
    assert r.json() == block
    assert client.get("/api/rooms/0123456789abcdef/scan").status_code == 404


def test_scan_finds_a_worktop_the_labeller_did_not_name(client, monkeypatch):
    """The scan of a kitchen whose worktop the labeller called something else
    (OneFormer calls a concrete worktop a "shelf"): the countertop is found in
    the room, so the customer does not get "we couldn't find a countertop"."""
    from app.pipeline import labels as L
    from app.pipeline import scan

    s = syn.Scene(pitch_deg=25, yaw_deg=10,
                  counter=(-1500.0, 1500.0, 1800.0, 2600.0, 500.0))
    labels = s.labels.copy()
    labels[labels == L.COUNTERTOP] = L.OBJECT  # the labeller saw a "shelf"

    class _ShelfLabeler:
        name = "stub"

        def label(self, image_bgr):
            assert image_bgr.shape[:2] == labels.shape
            return labels

    from app.pipeline import depth

    class _StubEstimator:
        name = "stub"

        def estimate(self, image_bgr, focal_px=None):
            return s.geometry(stride=4)

    monkeypatch.setattr(L, "get_labeler", lambda: _ShelfLabeler())
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator())
    png = cv2.imencode(".png", s.image)[1].tobytes()
    room = client.post("/api/rooms", files={"image": ("r.png", png, "image/png")})
    assert room.status_code == 200, room.text
    block = room.json()["scan"]
    assert block["status"] == "ok"
    kinds = {x["kind"] for x in block["surfaces"]}
    assert "countertop" in kinds, block["surfaces"]
    # the worktop's pixels are the surface's (the labeller's object labels do not
    # cut it away)
    counter = next(x for x in scan.load_scan(room.json()["id"]).surfaces if x.kind == "countertop")
    assert (counter.alpha >= scan.ALPHA_ON).sum() > 1000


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


def _hand_wall(client, rid, wall, replaces=None):
    import numpy as np

    from app import storage

    mask_id = storage.new_id()
    storage.save_image("masks", f"{mask_id}.png", (wall.alpha >= 0.5).astype(np.uint8) * 255)
    body = {"kind": "wall", "mask_id": mask_id, "quad": wall.plane.quad.tolist(),
            "quad_width_mm": wall.plane.width_mm}
    if replaces:
        body["replaces"] = replaces
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json=body)
    assert r.status_code == 200, r.text
    return mask_id


def test_training_log_keeps_auto_scan_and_fixes(client, monkeypatch):
    """The automatic scan is kept as the models made it, and every hand fix is recorded."""
    import json

    import numpy as np

    from app import storage
    from app.pipeline import scan

    monkeypatch.delenv("MARBLE_TRAINING_LOG", raising=False)  # on by default
    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    auto = storage.root() / "training" / rid / "auto"
    ids = {x["id"] for x in room["scan"]["surfaces"]}
    assert (auto / "scan.json").exists() and (auto / "labels.png").exists()
    assert {p.stem for p in auto.glob("*.png")} == ids | {"labels"}
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    auto_alpha = (auto / "wall-1.png").read_bytes()

    _hand_wall(client, rid, wall, replaces="wall-1")
    _hand_wall(client, rid, wall)
    assert (auto / "wall-1.png").read_bytes() == auto_alpha  # the fix did not touch the snapshot

    fixes = sorted((storage.root() / "training" / rid / "fixes").iterdir())
    metas = sorted((json.loads((d / "meta.json").read_text(encoding="utf-8")) for d in fixes),
                   key=lambda m: m["action"])
    assert [(m["action"], m["replaced"]) for m in metas] == [("added", None), ("replaced", "wall-1")]
    assert all(m["room_image"] == f"{rid}.jpg" and m["kind"] == "wall" for m in metas)
    mask = cv2.imread(str(fixes[0] / "mask.png"), cv2.IMREAD_GRAYSCALE)
    assert mask.shape == wall.alpha.shape and set(np.unique(mask)) <= {0, 255}
    assert not list((storage.root() / "training").rglob("*.tmp"))


def _export_module():
    import importlib.util
    from pathlib import Path

    p = Path(__file__).resolve().parents[1] / "scripts" / "export_training.py"
    spec = importlib.util.spec_from_file_location("export_training", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_export_training_dataset(client, monkeypatch, tmp_path):
    import json

    import numpy as np

    from app import storage
    from app.pipeline import labels, scan

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    _hand_wall(client, rid, wall, replaces="wall-1")
    _hand_wall(client, rid, wall)
    # An unfinished record (no meta.json) is skipped.
    (storage.root() / "training" / rid / "fixes" / "broken").mkdir()

    ex = _export_module()
    out = tmp_path / "dataset"
    rows = ex.export(storage.root(), out)
    assert sorted(r["action"] for r in rows) == ["added", "replaced"]
    assert len((out / "manifest.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    replaced = next(r for r in rows if r["action"] == "replaced")
    added = next(r for r in rows if r["action"] == "added")
    d = out / replaced["sample"]
    assert {p.name for p in d.iterdir()} == {"image.jpg", "mask.png", "before.png", "labels_auto.png",
                                            "labels_fixed.png", "meta.json", "edits.json"}
    assert not (out / added["sample"] / "before.png").exists()
    assert json.loads((d / "meta.json").read_text(encoding="utf-8"))["has_before"] is True

    mask = cv2.imread(str(d / "mask.png"), cv2.IMREAD_GRAYSCALE) >= 128
    auto = cv2.imread(str(d / "labels_auto.png"), cv2.IMREAD_GRAYSCALE)
    fixed = cv2.imread(str(d / "labels_fixed.png"), cv2.IMREAD_GRAYSCALE)
    assert np.array_equal(auto, scan.load_scan(rid).labels)
    assert set(np.unique(fixed[mask])) <= {labels.WALL, ex.IGNORE}
    assert np.array_equal(fixed[~mask & (fixed != ex.IGNORE)], auto[~mask & (fixed != ex.IGNORE)])

    assert ex.export(storage.root(), tmp_path / "floors", kind="floor") == []
    assert ex.export(storage.root(), tmp_path / "future", since="2999-01-01") == []


def test_fixed_labels_rules():
    import numpy as np

    ex = _export_module()
    auto = np.array([[2, 2, 5, 0]], np.uint8)
    mask = np.array([[True, False, True, True]])
    before = np.array([[255, 255, 0, 0]], np.uint8)
    # kept-out scan pixel -> ignore; user pixel on an OBJECT -> ignore; else the wall code.
    assert ex.fixed_labels(auto, mask, before, "wall").tolist() == [[2, 255, 255, 2]]
    assert ex.fixed_labels(auto, mask, None, "floor").tolist() == [[1, 2, 255, 1]]
    # ...unless the user circled the OBJECT pixel in ("add"); a "cut" pixel of the surface's
    # own code that the user left out -> ignore.
    added = np.array([[False, False, True, False]])
    assert ex.fixed_labels(auto, mask, None, "wall", added=added).tolist() == [[2, 2, 2, 2]]
    cut = np.array([[False, True, False, False]])
    assert ex.fixed_labels(auto, mask, None, "wall", cut=cut).tolist() == [[2, 255, 255, 2]]
    assert ex.fixed_labels(auto, mask, None, "floor", cut=cut).tolist() == [[1, 2, 255, 1]]


def test_training_log_off(client, monkeypatch):
    from app import storage
    from app.pipeline import scan

    monkeypatch.setenv("MARBLE_TRAINING_LOG", "off")
    _, room = _scene_room(client, monkeypatch)
    wall = next(x for x in scan.load_scan(room["id"]).surfaces if x.id == "wall-1")
    _hand_wall(client, room["id"], wall, replaces="wall-1")
    assert not (storage.root() / "training").exists()


def test_training_log_failure_does_not_break_fix(client, monkeypatch):
    from app import training
    from app.pipeline import scan

    _, room = _scene_room(client, monkeypatch)
    wall = next(x for x in scan.load_scan(room["id"]).surfaces if x.id == "wall-1")

    def boom(*a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr(training, "_tmp", boom)
    _hand_wall(client, room["id"], wall, replaces="wall-1")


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


# ------------------------------------------------------------------ fix a surface with loops

RUG = (-600.0, 600.0, 1800.0, 2400.0)


def _mask_file(mask_id):
    from app import storage

    return cv2.imread(str(storage.path("masks", f"{mask_id}.png")), cv2.IMREAD_GRAYSCALE) > 127


def _record(mask_id):
    import json

    from app import storage

    return json.loads(storage.path("masks", f"{mask_id}.json").read_text(encoding="utf-8"))


def test_fix_surface_starts_from_the_scan_outline(client, monkeypatch):
    from app.pipeline import scan

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    floor = next(x for x in room["scan"]["surfaces"] if x["id"] == "floor")
    r = client.post(f"/api/rooms/{rid}/scan/surfaces/floor/selection")
    assert r.status_code == 200, r.text
    sel = r.json()
    # The surface's own plane, not a new estimate.
    assert sel["quad"] == floor["quad"]
    assert (sel["quad_width_mm"], sel["quad_height_mm"]) == (floor["width_mm"], floor["height_mm"])
    assert sel["geometry_source"] in ("points", "manual") and sel["focal_px"] > 0
    assert sel["overlay"].startswith("data:image/png;base64,")
    alpha = next(x for x in scan.load_scan(rid).surfaces if x.id == "floor").alpha
    assert (_mask_file(sel["mask_id"]) == (alpha >= 0.5)).all()
    assert _record(sel["mask_id"]) == {"origin": "scan", "surface_id": "floor", "surface": "floor", "room_id": rid}

    assert client.post(f"/api/rooms/{rid}/scan/surfaces/wall-9/selection").status_code == 404
    assert client.post(f"/api/rooms/{rid}/scan/surfaces/counter-1-edge/selection").status_code == 400
    assert client.post("/api/rooms/0123456789abcdef/scan/surfaces/floor/selection").status_code == 404


def test_selection_without_scan_404(client):
    img, _ = syn.make_room()
    bare = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    assert client.post(f"/api/rooms/{bare['id']}/scan/surfaces/floor/selection").status_code == 404


def test_loop_edits_chain_save_and_training_record(client, monkeypatch, tmp_path):
    """Add and cut loops on the scan's floor: the saved floor keeps what the user circled
    in even where the labels say OBJECT, and the fix record holds the loops."""
    import json

    import numpy as np

    from app import storage
    from app.pipeline import labels, lasso, scan

    monkeypatch.delenv("MARBLE_TRAINING_LOG", raising=False)
    s, room = _scene_room(client, monkeypatch, rug=RUG)
    rid = room["id"]
    rug = s.labels == labels.OBJECT
    assert rug.sum() > 2000
    gap = np.zeros_like(rug)
    far = s.floor & ~cv2.dilate(rug.astype(np.uint8), np.ones((41, 41), np.uint8)).astype(bool)
    ys, xs = np.nonzero(far)
    y, x = int(np.median(ys)), int(np.median(xs))
    gap[y - 10:y + 10, x - 10:x + 10] = True
    calls = []

    def fake_apply(img, polygon, mode, base=None, labels=None, segmenter=None, room_id="", geo=None, snap=True):
        calls.append((mode, len(polygon), base is not None, labels is not None, room_id, geo is not None))
        return base | rug if mode == "add" else base & ~gap

    monkeypatch.setattr(lasso, "apply_loop", fake_apply)
    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/floor/selection").json()
    square = [[10, 10], [60, 10], [60, 60], [10, 60]]
    r = client.post(f"/api/rooms/{rid}/segment/loop",
                    json={"polygon": square, "mode": "add", "base_mask_id": sel["mask_id"], "surface": "floor"})
    assert r.status_code == 200, r.text
    added = r.json()
    assert set(added) == set(sel)
    r = client.post(f"/api/rooms/{rid}/segment/loop",
                    json={"polygon": square, "mode": "cut", "base_mask_id": added["mask_id"], "surface": "floor"})
    assert r.status_code == 200, r.text
    cut = r.json()
    assert calls == [("add", 4, True, True, rid, True), ("cut", 4, True, True, rid, True)]
    rec = _record(cut["mask_id"])
    assert (rec["origin"], rec["mode"], rec["parent"], rec["polygon"]) == ("loop", "cut", added["mask_id"], square)
    assert _record(added["mask_id"])["parent"] == sel["mask_id"]

    floor_before = next(x for x in scan.load_scan(rid).surfaces if x.id == "floor").alpha
    assert floor_before[rug].mean() < 0.05  # the scan cut the rug out
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "floor", "mask_id": cut["mask_id"], "quad": sel["quad"],
        "quad_width_mm": sel["quad_width_mm"], "quad_height_mm": sel["quad_height_mm"], "replaces": "floor"})
    assert r.status_code == 200, r.text
    alpha = next(x for x in scan.load_scan(rid).surfaces if x.id == "floor").alpha
    inner_rug = cv2.erode(rug.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    assert alpha[inner_rug].min() > 0.95  # circled back in: not cut by the OBJECT labels
    assert alpha[cv2.erode(gap.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)].max() < 0.05

    fix = next((storage.root() / "training" / rid / "fixes").iterdir())
    meta = json.loads((fix / "meta.json").read_text(encoding="utf-8"))
    assert (meta["origin"], meta["loops"], meta["replaced"]) == ("scan", 2, "floor")
    loops = json.loads((fix / "edits.json").read_text(encoding="utf-8"))
    assert [(e["mode"], e["polygon"]) for e in loops] == [("add", square), ("cut", square)]

    def read(name):
        return cv2.imread(str(fix / name), cv2.IMREAD_GRAYSCALE) > 127

    assert (read("start.png") == (floor_before >= 0.5)).all()
    assert (read("added.png") == (rug & ~gap)).all()
    assert (read("cut.png") == (gap & (floor_before >= 0.5))).all()

    ex = _export_module()
    rows = ex.export(storage.root(), tmp_path / "ds")
    d = tmp_path / "ds" / rows[0]["sample"]
    assert {"start.png", "edits.json", "added.png", "cut.png"} <= {p.name for p in d.iterdir()}
    fixed = cv2.imread(str(d / "labels_fixed.png"), cv2.IMREAD_GRAYSCALE)
    assert (fixed[rug] == labels.FLOOR).all()  # the user said the rug area is floor


def test_loop_endpoint_rejects_bad_input(client, monkeypatch):
    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/floor/selection").json()
    url = f"/api/rooms/{rid}/segment/loop"
    square = [[100, 300], [400, 300], [400, 600], [100, 600]]
    # add / cut need a selection; tiny or degenerate loops are refused.
    assert client.post(url, json={"polygon": square, "mode": "add"}).status_code == 400
    assert client.post(url, json={"polygon": [[1, 1], [3, 1], [3, 3]], "mode": "add",
                                  "base_mask_id": sel["mask_id"]}).status_code == 400
    assert client.post(url, json={"polygon": square, "mode": "grow", "base_mask_id": sel["mask_id"]}).status_code == 422
    assert client.post(url, json={"polygon": square, "mode": "cut", "base_mask_id": "0123456789abcdef"}).status_code == 404
    # A selection of another room is refused even if the photos are the same size.
    _, other = _scene_room(client, monkeypatch)
    other_sel = client.post(f"/api/rooms/{other['id']}/scan/surfaces/floor/selection").json()
    assert client.post(url, json={"polygon": square, "mode": "cut",
                                  "base_mask_id": other_sel["mask_id"]}).status_code == 400


def test_edge_line_chain_save_and_training_record(client, monkeypatch, tmp_path):
    """The Edge tool: its result is a selection like a loop's (record mode "edge"), and at
    save what it filled stays even where the labels say OBJECT (the user drew the edge),
    while what it trimmed stays out; the training record lists it with the loops."""
    import json

    import numpy as np

    from app import storage
    from app.pipeline import labels, lasso, scan

    monkeypatch.delenv("MARBLE_TRAINING_LOG", raising=False)
    s, room = _scene_room(client, monkeypatch, rug=RUG)
    rid = room["id"]
    rug = s.labels == labels.OBJECT
    strip = np.zeros_like(rug)
    far = s.floor & ~cv2.dilate(rug.astype(np.uint8), np.ones((41, 41), np.uint8)).astype(bool)
    ys, xs = np.nonzero(far)
    y, x = int(np.median(ys)), int(np.median(xs))
    strip[y - 10:y + 10, x - 10:x + 10] = True
    calls = []

    def fake_edge(base, line):
        calls.append((base.shape, tuple(line)))
        return (base | rug) & ~strip

    monkeypatch.setattr(lasso, "apply_edge", fake_edge)
    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/floor/selection").json()
    url = f"/api/rooms/{rid}/segment/edge"
    line = [100.5, 300, 400, 310.25]
    r = client.post(url, json={"line": line, "base_mask_id": sel["mask_id"], "surface": "floor"})
    assert r.status_code == 200, r.text
    edged = r.json()
    assert set(edged) == set(sel)
    assert calls == [((s.image.shape[0], s.image.shape[1]), tuple(line))]
    rec = _record(edged["mask_id"])
    assert (rec["origin"], rec["mode"], rec["parent"], rec["snap"], rec["polygon"]) == \
        ("loop", "edge", sel["mask_id"], False, [[100.5, 300], [400, 310.2]])

    floor_before = next(x for x in scan.load_scan(rid).surfaces if x.id == "floor").alpha
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "floor", "mask_id": edged["mask_id"], "quad": sel["quad"],
        "quad_width_mm": sel["quad_width_mm"], "quad_height_mm": sel["quad_height_mm"], "replaces": "floor"})
    assert r.status_code == 200, r.text
    alpha = next(x for x in scan.load_scan(rid).surfaces if x.id == "floor").alpha
    inner = lambda m: cv2.erode(m.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)  # noqa: E731
    assert alpha[inner(rug)].min() > 0.95  # filled by the edge: not cut by the OBJECT labels
    assert alpha[inner(strip)].max() < 0.05  # trimmed by the edge

    fix = next((storage.root() / "training" / rid / "fixes").iterdir())
    loops = json.loads((fix / "edits.json").read_text(encoding="utf-8"))
    assert [(e["mode"], e["snap"]) for e in loops] == [("edge", False)]

    def read(name):
        return cv2.imread(str(fix / name), cv2.IMREAD_GRAYSCALE) > 127

    assert (read("added.png") == (rug & ~strip)).all()
    assert (read("cut.png") == (strip & (floor_before >= 0.5))).all()


def test_edge_endpoint_rejects_bad_input(client, monkeypatch):
    import numpy as np

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/floor/selection").json()
    url = f"/api/rooms/{rid}/segment/edge"
    ok = {"base_mask_id": sel["mask_id"]}
    assert client.post(url, json={"line": [100, 300, 400, 300]}).status_code == 422  # no selection
    assert client.post(url, json={"line": [100, 300, 400], **ok}).status_code == 422  # not a line
    assert client.post(url, json={"line": [100, 300, 103, 301], **ok}).status_code == 400  # too short
    assert client.post(url, json={"line": [100, 300, 400, 300],
                                  "base_mask_id": "0123456789abcdef"}).status_code == 404
    # A line far from the selection (the sky of the photo): nothing to straighten there.
    floor = _mask_file(sel["mask_id"])
    top = int(np.nonzero(floor.any(axis=1))[0].min()) if floor.any() else 0
    r = client.post(url, json={"line": [100, 2, 400, 2], **ok})
    assert top > 60 and r.status_code in (400, 422), (top, r.status_code)


def test_redraw_loop_without_scan(client):
    """No scan, no labels, classic segmenter: a rough loop around the floor still works."""
    from app.pipeline import lasso

    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    h, w = img.shape[:2]
    loop = [[0, 0.55 * h], [w - 1, 0.55 * h], [w - 1, h - 1], [0, h - 1]]
    r = client.post(f"/api/rooms/{room['id']}/segment/loop", json={"polygon": loop, "mode": "redraw"})
    assert r.status_code == 200, r.text
    seg = r.json()
    assert len(seg["quad"]) == 4 and seg["segmenter"] == "classic"
    m = _mask_file(seg["mask_id"])
    assert m.any() and not (m & ~lasso.loop_mask(m.shape, loop)).any()
    assert _record(seg["mask_id"])["parent"] is None
    r = client.post(f"/api/rooms/{room['id']}/scan/surfaces",
                    json={"kind": "floor", "mask_id": seg["mask_id"], "quad": seg["quad"],
                          "quad_width_mm": seg["quad_width_mm"]})
    assert r.status_code == 200, r.text


def test_exact_shape_is_kept_as_drawn_at_save(client, monkeypatch):
    """A shape drawn with "snap to edges" off is the user's own outline: saved as drawn,
    not cut by the scan's OBJECT labels."""
    import numpy as np

    from app.pipeline import labels, lasso, scan

    s, room = _scene_room(client, monkeypatch, rug=RUG)
    rid = room["id"]
    rug = s.labels == labels.OBJECT
    ys, xs = np.nonzero(rug)
    poly = [[float(xs.min() - 30), float(ys.min() - 30)], [float(xs.max() + 30), float(ys.min() - 30)],
            [float(xs.max() + 30), float(ys.max() + 30)], [float(xs.min() - 30), float(ys.max() + 30)]]
    r = client.post(f"/api/rooms/{rid}/segment/loop",
                    json={"polygon": poly, "mode": "redraw", "surface": "floor", "snap": False})
    assert r.status_code == 200, r.text
    seg = r.json()
    assert (_mask_file(seg["mask_id"]) == lasso.loop_mask(rug.shape, poly)).all()
    assert _record(seg["mask_id"])["snap"] is False
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "floor", "mask_id": seg["mask_id"], "quad": seg["quad"],
        "quad_width_mm": seg["quad_width_mm"], "replaces": "floor"})
    assert r.status_code == 200, r.text
    alpha = next(x for x in scan.load_scan(rid).surfaces if x.id == "floor").alpha
    inner = cv2.erode(rug.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    assert alpha[inner].min() > 0.95


# ------------------------------------------------------------------ partitions


def _dark_marble(client, surfaces="floor,wall,countertop"):
    import numpy as np

    img = np.full((256, 256, 3), 25, np.uint8)
    return client.post("/api/marbles", files={"image": ("d.jpg", _jpg(img), "image/jpeg")},
                       data={"name": "Black", "width_mm": "600", "height_mm": "600", "surfaces": surfaces}).json()


def _vertical_split(alpha):
    """A short vertical line through the middle of a surface (it cuts all the way)."""
    import numpy as np

    ys, xs = np.nonzero(alpha > 0.99)
    xm = float(np.median(xs)) + 0.5
    ym = float(np.median(ys))
    return [xm, ym - 20.0, xm, ym + 20.0]


def test_split_wall_parts_take_their_own_tile_or_none(client, monkeypatch):
    import numpy as np

    from app import storage
    from app.pipeline import partition, scan

    s, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    line = _vertical_split(wall.alpha)
    xm = int(line[0])
    left, right = partition.key_at([line], xm - 50, line[1]), partition.key_at([line], xm + 50, line[1])
    white = _post_marble(client, surfaces="wall").json()
    black = _dark_marble(client)

    r = client.put(f"/api/rooms/{rid}/scan/surfaces/wall-1/splits",
                   json={"lines": [line], "parts": {left: black["id"], right: None}})
    assert r.status_code == 200, r.text
    block = next(x for x in r.json()["surfaces"] if x["id"] == "wall-1")
    assert block["splits"] == [[round(v, 1) for v in line]] and block["parts"] == {left: black["id"], right: None}
    assert next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1").splits == [line]

    saved = _capture_renders(monkeypatch)
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(white["id"], ["wall-1"])]})
    assert r.status_code == 200, r.text
    out = saved[0].astype(int)
    photo = storage.load_image("rooms", f"{rid}.jpg").astype(int)
    diff = np.abs(out - photo).max(-1)
    cols = np.arange(wall.alpha.shape[1])[None, :]
    solid = wall.alpha > 0.99
    left_px = solid & (cols < xm - 4)
    right_px = solid & (cols > xm + 4)
    assert left_px.sum() > 500 and right_px.sum() > 500
    assert (diff[right_px] == 0).all()  # no tile: the photo stays
    assert diff[left_px].mean() > 10
    assert out[left_px].mean() < 0.6 * photo[left_px].mean()  # the black tile

    # Parts not listed take the layer's tile.
    r = client.put(f"/api/rooms/{rid}/scan/surfaces/wall-1/splits", json={"lines": [line], "parts": {right: None}})
    assert r.status_code == 200
    saved.clear()
    client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(white["id"], ["wall-1"])]})
    out2 = saved[0].astype(int)
    assert out2[left_px].mean() > out[left_px].mean() + 20

    # No lines: the split is gone.
    r = client.put(f"/api/rooms/{rid}/scan/surfaces/wall-1/splits", json={"lines": [], "parts": {right: None}})
    assert r.status_code == 400  # a part key that does not match 0 lines
    r = client.put(f"/api/rooms/{rid}/scan/surfaces/wall-1/splits", json={"lines": []})
    assert r.status_code == 200
    block = next(x for x in r.json()["surfaces"] if x["id"] == "wall-1")
    assert block["splits"] == [] and block["parts"] == {}


def test_split_four_parts_cover_the_wall(client, monkeypatch):
    import numpy as np

    from app.pipeline import partition, scan

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    v = _vertical_split(wall.alpha)
    ym = (v[1] + v[3]) / 2
    lines = [v, [v[0] - 30, ym, v[0] + 30, ym + 1]]
    parts = partition.part_alphas(wall.alpha, lines)
    assert len(parts) == 4
    assert np.allclose(sum(parts.values()), wall.alpha, atol=1e-5)
    black = _dark_marble(client)
    r = client.put(f"/api/rooms/{rid}/scan/surfaces/wall-1/splits",
                   json={"lines": lines, "parts": {k: black["id"] for k in list(parts)[:2]}})
    assert r.status_code == 200, r.text
    assert len(next(x for x in r.json()["surfaces"] if x["id"] == "wall-1")["parts"]) == 2


def test_split_input_is_checked(client, monkeypatch):
    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    url = f"/api/rooms/{rid}/scan/surfaces/wall-1/splits"
    line = [300.0, 100.0, 300.0, 200.0]
    floor_only = _post_marble(client, surfaces="floor").json()
    assert client.put(url, json={"lines": [line], "parts": {"++": None}}).status_code == 400  # key length
    assert client.put(url, json={"lines": [line], "parts": {"x": None}}).status_code == 400
    assert client.put(url, json={"lines": [line], "parts": {"+": floor_only["id"]}}).status_code == 400  # not for walls
    assert client.put(url, json={"lines": [line], "parts": {"+": "0123456789abcdef"}}).status_code == 404
    assert client.put(url, json={"lines": [[5, 5, 5, 6]]}).status_code == 400  # no length
    assert client.put(url, json={"lines": [[1e6, 5, 1e6, 600]]}).status_code == 400  # off the photo
    assert client.put(url, json={"lines": [line] * 13}).status_code == 422  # too many
    assert client.put(f"/api/rooms/{rid}/scan/surfaces/wall-9/splits", json={"lines": [line]}).status_code == 404
    assert client.put(f"/api/rooms/{rid}/scan/surfaces/counter-1-edge/splits", json={"lines": [line]}).status_code == 400


def test_split_survives_fixing_the_surface(client, monkeypatch):
    from app.pipeline import scan

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    line = _vertical_split(wall.alpha)
    assert client.put(f"/api/rooms/{rid}/scan/surfaces/wall-1/splits",
                      json={"lines": [line], "parts": {"+": None}}).status_code == 200
    _hand_wall(client, rid, wall, replaces="wall-1")
    fixed = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    assert fixed.splits == [line] and fixed.parts == {"+": None}


def test_get_room_reopens_it_with_its_splits(client, monkeypatch):
    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    line = [300.0, 100.0, 300.0, 200.0]
    assert client.put(f"/api/rooms/{rid}/scan/surfaces/wall-1/splits",
                      json={"lines": [line], "parts": {"+": None}}).status_code == 200
    r = client.get(f"/api/rooms/{rid}")
    assert r.status_code == 200, r.text
    got = r.json()
    assert {k: got[k] for k in ("id", "image_url", "width", "height")} == \
        {k: room[k] for k in ("id", "image_url", "width", "height")}
    wall = next(x for x in got["scan"]["surfaces"] if x["id"] == "wall-1")
    assert wall["splits"] == [line] and wall["parts"] == {"+": None}
    assert client.get("/api/rooms/0123456789abcdef").status_code == 404
