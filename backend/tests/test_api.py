import cv2
import numpy as np
import pytest

from . import synthetic as syn


@pytest.fixture()
def client(tmp_path, monkeypatch, database):
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    monkeypatch.setenv("MARBLE_PBKDF2_ROUNDS", "10000")  # the tests hash a lot of passwords
    from app import storage
    from app.pipeline import depth, intrinsic, labels, segment

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(segment, "_segmenter", None)
    monkeypatch.setattr(depth, "_estimator", None)
    monkeypatch.setattr(depth, "_failed", False)
    monkeypatch.setattr(labels, "_labeler", None)
    monkeypatch.setattr(labels, "_failed", False)
    monkeypatch.setattr(intrinsic, "_decomposer", None)
    monkeypatch.setattr(intrinsic, "_failed", False)
    from app.main import app
    from app.products import product_texture

    from .people import seller

    product_texture.cache_clear()
    # Nobody does anything without an account: the tests' client is a signed-in seller.
    return seller(app, "the-tests@example.com")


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
    from app.services.scanning import exif_focal

    img, _ = syn.make_room()
    data = _exif_jpeg(img)
    assert exif_focal(data[:1024], 960, 720) == pytest.approx(26 / 36 * 960)
    assert exif_focal(b"\xff\xd8 truncated", 960, 720) is None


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


def test_a_product_belongs_to_the_seller_who_added_it(client):
    """A seller adds a tile: it is in their catalogue, and in nobody else's."""
    from app.main import app
    from tests.people import seller

    tile = _post_marble(client, surfaces="floor").json()
    assert tile["surfaces"] == ["floor"]
    assert tile["owner_id"] == client.get("/api/auth/me").json()["id"]
    assert "source" not in tile  # there is one kind of product: a seller's
    assert [m["id"] for m in client.get("/api/marbles").json()] == [tile["id"]]
    # another seller does not see it, and cannot fetch it by its id
    other = seller(app, "other@example.com")
    assert other.get("/api/marbles").json() == []
    assert other.get(f"/api/marbles/{tile['id']}").status_code == 404


def test_a_visitor_without_an_account_has_no_catalogue(client):
    """There is no visitor's session: no list, no upload, no product by its id."""
    from app.main import app
    from tests.people import anonymous

    tile = _post_marble(client).json()
    visitor = anonymous(app)
    assert visitor.get("/api/marbles").status_code == 401
    assert _post_marble(visitor).status_code == 401
    assert visitor.get(f"/api/marbles/{tile['id']}").status_code == 401
    assert not visitor.cookies  # and the app hands a visitor nothing to come back with


def test_marble_surfaces_are_checked(client):
    assert _post_marble(client, surfaces="roof").status_code == 400
    assert _post_marble(client, surfaces=",").status_code == 400
    # normalised: deduplicated, canonical order
    assert _post_marble(client, surfaces="countertop, floor,floor").json()["surfaces"] == [
        "floor", "countertop"]


def test_a_seller_can_change_a_product_in_their_catalogue(client):
    """A seller's products are editable: their details and their photo."""
    from app import storage
    from app.main import app
    from tests.people import seller

    me = seller(app, "me@example.com")
    product = _post_marble(me, name="Statuario", surfaces="floor").json()
    r = me.put(f"/api/marbles/{product['id']}",
               json={"name": "Statuario White", "width_mm": 600, "height_mm": 600,
                     "finish": "honed", "surfaces": "floor,wall,countertop"})
    assert r.status_code == 200, r.text
    changed = r.json()
    assert changed["name"] == "Statuario White"
    assert (changed["width_mm"], changed["height_mm"]) == (600, 600)
    assert changed["finish"] == "honed"
    assert changed["surfaces"] == ["floor", "wall", "countertop"]
    assert me.get(f"/api/marbles/{product['id']}").json()["name"] == "Statuario White"

    # a new photo
    r = me.post(f"/api/marbles/{product['id']}/photo",
                files={"image": ("m.jpg", _jpg(syn.make_marble(seed=2)), "image/jpeg")})
    assert r.status_code == 200, r.text
    assert r.json()["image_url"] != product["image_url"]
    assert (storage.root() / "marbles" / f"{product['id']}.jpg").exists() is False  # the old one went

    # another seller may not change it
    other = seller(app, "other@example.com")
    assert other.put(f"/api/marbles/{product['id']}", json={"name": "x"}).status_code == 404
    assert other.post(f"/api/marbles/{product['id']}/photo",
                      files={"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")}).status_code == 404
    assert other.delete(f"/api/marbles/{product['id']}").status_code == 404

    # an id that does not exist
    assert me.put("/api/marbles/0123456789abcdef", json={"name": "x"}).status_code == 404
    assert me.put(f"/api/marbles/{product['id']}", json={"surfaces": "roof"}).status_code == 400


def test_one_product_by_its_id(client):
    from app.main import app
    from tests.people import seller

    me = seller(app, "me@example.com")
    product = _post_marble(me).json()
    assert me.get(f"/api/marbles/{product['id']}").json()["id"] == product["id"]
    assert me.get("/api/marbles/0123456789abcdef").status_code == 404


def test_the_catalogue_changes_need_a_signed_in_seller(client):
    """Nobody without an account changes a product."""
    from app.main import app
    from tests.people import anonymous, seller

    me = seller(app, "me@example.com")
    product = _post_marble(me).json()
    visitor = anonymous(app)
    files = {"image": ("m.jpg", _jpg(syn.make_marble()), "image/jpeg")}
    assert visitor.put(f"/api/marbles/{product['id']}", json={"name": "x"}).status_code == 401
    assert visitor.post(f"/api/marbles/{product['id']}/photo", files=files).status_code == 401
    assert visitor.delete(f"/api/marbles/{product['id']}").status_code == 401
    # the owner can
    assert me.put(f"/api/marbles/{product['id']}", json={"name": "x"}).status_code == 200
    assert me.post(f"/api/marbles/{product['id']}/photo", files=files).status_code == 200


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
        assert set(x) == {"id", "kind", "label", "quad", "width_mm", "height_mm", "offset_mm", "splits", "parts",
                          "group"}
        assert x["splits"] == [] and x["parts"] == {} and x["group"] is None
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
    from app.pipeline import band, scan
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
    assert (diff[objects] == 0).all()  # by default no pixel of an object is touched

    # With the band switched on (`pipeline/band.py`) an object's outer pixels are re-toned towards
    # the tile; deeper in, the object is the photo's, pixel for pixel.
    monkeypatch.setenv("MARBLE_BAND", "on")
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [
        _layer(wall_marble["id"], walls), _layer(floor_marble["id"], ["floor"], layout="staggered")]})
    assert r.status_code == 200, r.text
    assert len(saved) == 2
    on = saved[1]
    diff = np.abs(on.astype(int) - photo).max(-1)
    depth = cv2.distanceTransform(objects.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    assert (diff[objects & (depth > band.INSIDE_PX + 1)] == 0).all()
    assert (diff[objects] != 0).sum() < 0.05 * objects.sum()


def test_compose_takes_a_tile_per_wall(client, monkeypatch):
    """Every wall may have a tile of its own, so a room can need more than a layer per kind."""
    s, room = _scene_room(client, monkeypatch)
    one, two = (_post_marble(client, surfaces="wall").json()["id"] for _ in range(2))
    walls = [x["id"] for x in room["scan"]["surfaces"] if x["kind"] == "wall"]
    url = f"/api/rooms/{room['id']}/compose"
    assert client.post(url, json={"layers": [_layer(one, walls[:1]), _layer(two, walls[1:])]}).status_code == 200

    # five tiles are asked of the scan (it has no wall-7), not refused as too many
    five = [_layer(one, [w]) for w in (*walls[:2], "wall-7", "wall-8", "wall-9")]
    r = client.post(url, json={"layers": five})
    assert r.status_code == 400 and "wall-7" in r.text, r.text
    # a surface still has one tile, and the list an end
    assert client.post(url, json={"layers": [_layer(one, walls[:1]), _layer(two, walls[:1])]}).status_code == 400
    assert client.post(url, json={"layers": [_layer(one, [f"w-{k}"]) for k in range(21)]}).status_code == 422


def test_the_log_says_how_long_the_finished_image_took(client, monkeypatch, caplog):
    import re

    _, room = _scene_room(client, monkeypatch)
    tile = _post_marble(client, surfaces="floor,wall").json()["id"]
    walls = [x["id"] for x in room["scan"]["surfaces"] if x["kind"] == "wall"]
    caplog.set_level("INFO", logger="marble")
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(tile, ["floor", *walls])]})
    assert r.status_code == 200, r.text
    line, = [r.getMessage() for r in caplog.records if r.getMessage().startswith("image ")]
    assert re.fullmatch(rf"image {room['id'][:4]}: \d+x\d+ drawn in [\d.]+s, [\d.]+s of CPU time "
                        r"\(load [\d.]+s, outlines [\d.]+s, floor [\d.]+s, walls [\d.]+s, save [\d.]+s\)", line), line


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


def test_the_surface_map_is_the_room_as_it_is_drawn(client, monkeypatch):
    """What the browser lights up under the mouse is what the room view draws: every surface's
    outline as `drawing.drawn_room` gives it, not the scan's raw mask."""
    import numpy as np

    from app import storage
    from app.pipeline import scan, straighten
    from app.services import drawing, geometry_cache

    s, room = _scene_room(client, monkeypatch)
    r = client.get(f"/api/rooms/{room['id']}/surface-map")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png", r.text
    got = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_UNCHANGED)
    h, w = s.image.shape[:2]
    k = min(1.0, drawing.MAP_LONG_SIDE / max(h, w))
    assert got.dtype == np.uint8 and got.shape == (round(h * k), round(w * k))

    room_scan = scan.load_scan(room["id"])
    ids = [x["id"] for x in room["scan"]["surfaces"]]
    assert ids == [x.id for x in room_scan.surfaces]  # a value's place is the scan block's
    assert set(np.unique(got)) <= {0, *((i + 1) * drawing.MAP_STEP for i in range(len(ids)))}
    photo = storage.load_image("rooms", f"{room['id']}.jpg")
    geo = geometry_cache.room_geometry(room["id"])
    _, planes = geometry_cache.wall_frames(room["id"], room_scan, geo, photo)
    order = sorted(room_scan.surfaces, key=drawing.render_key)
    outlines = drawing.drawn_room(room_scan, order, photo, straighten.photo_lines(photo), planes, geo).outlines
    seen = np.zeros((h, w), np.uint8)
    for x in order:
        seen[outlines.get(x.id, x.alpha) >= 0.5] = (ids.index(x.id) + 1) * drawing.MAP_STEP
    want = cv2.resize(seen, (got.shape[1], got.shape[0]), interpolation=cv2.INTER_NEAREST)
    assert (got == want).mean() > 0.99
    for name in ("floor", "wall-1", "wall-2", "counter-1"):
        assert (got == (ids.index(name) + 1) * drawing.MAP_STEP).sum() > 500, name


def test_the_surface_map_without_a_scan_409(client):
    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    r = client.get(f"/api/rooms/{room['id']}/surface-map")
    assert r.status_code == 409 and r.json()["detail"] == "this room has no automatic scan"
    assert client.get("/api/rooms/0123456789abcdef/surface-map").status_code == 404


def test_a_surface_past_the_maps_last_value_is_left_out():
    import numpy as np

    from app.pipeline import scan
    from app.services import drawing

    def surf(i):
        a = np.zeros((40, 64), np.float32)
        a[:, 2 * i:2 * i + 2] = 1.0
        return scan.ScanSurface(f"wall-{i + 1}", "wall", f"Wall {i + 1}", None, (0.0, 0.0), a, source="hand")

    room_scan = scan.RoomScan("ok", [surf(i) for i in range(32)], None)
    got = drawing.surface_map(room_scan, np.zeros((40, 64, 3), np.uint8), None, {}, None)
    assert got[0, 0] == drawing.MAP_STEP and got[0, 61] == 31 * drawing.MAP_STEP and got[0, 63] == 0


def test_compose_without_scan_409(client):
    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    marble = _post_marble(client).json()
    r = client.post(f"/api/rooms/{room['id']}/compose", json={"layers": [_layer(marble["id"], ["floor"])]})
    assert r.status_code == 409
    assert r.json()["detail"] == "this room has no automatic scan"


# ------------------------------------------------------------------ intrinsic shading


class _StubDecomposer:
    name = "marigold"  # today's model: a map from another model is ignored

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

    monkeypatch.setenv("MARBLE_INTRINSIC", "auto")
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

    monkeypatch.setenv("MARBLE_INTRINSIC", "auto")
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

    monkeypatch.setenv("MARBLE_INTRINSIC", "auto")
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


def test_manual_countertop_replace_keeps_a_slab(client, monkeypatch):
    """A countertop fixed by hand keeps its slab: its faces are fitted again to the
    customer's own outline (the scanned ones no longer match it) and keep the
    geometry the slab is built from, so thickness, overhang and profile still
    apply in the room (they were dropped, and the room lost its front edge)."""
    import cv2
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
    assert client.get(f"/api/rooms/{rid}/scan").json() == r.json()
    after = scan.load_scan(rid)
    by_id = {x.id: x for x in after.surfaces}
    assert by_id["counter-1"].source == "hand"
    faces = [x for x in after.surfaces if x.kind == "counter_edge"]
    assert faces, "the hand-made countertop has no slab face"
    for face in faces:
        assert face.id.startswith("counter-1-edge") and face.source == "hand"
        assert face.edge and face.edge["col_ranges"], face.edge
        assert max(abs(v) for v in face.offset_mm) < 10000, face.offset_mm

    marble = _post_marble(client, surfaces="countertop").json()

    def compose(**edge):
        r = client.post(f"/api/rooms/{rid}/compose",
                        json={"layers": [{**_layer(marble["id"], ["counter-1"]), **edge}]})
        assert r.status_code == 200, r.text
        name = r.json()["image_url"].split("/files/renders/", 1)[1]
        return cv2.imdecode(np.fromfile(str(storage.root() / "renders" / name), np.uint8), cv2.IMREAD_COLOR)

    thin, thick = compose(thickness_mm=20), compose(thickness_mm=60)
    assert (np.abs(thin.astype(int) - thick.astype(int)).max(axis=2) > 6).sum() > 300, \
        "the hand-made countertop's slab does not follow the thickness"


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


def test_the_catalogue_is_only_the_callers_own(client):
    """There is no public catalogue: the listing holds what the caller may use."""
    from app.main import app
    from tests.people import seller

    me = seller(app, "me@example.com")
    mine = _post_marble(me).json()
    theirs = _post_marble(client).json()  # the caller's own tile

    assert [m["id"] for m in me.get("/api/marbles").json()] == [mine["id"]]
    assert [m["id"] for m in client.get("/api/marbles").json()] == [theirs["id"]]
    # and the old "everything" query is gone
    assert client.get("/api/marbles?all=true").status_code == 200
    assert [m["id"] for m in client.get("/api/marbles?all=true").json()] == [theirs["id"]]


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


def test_second_fix_keeps_what_the_editor_showed(client, monkeypatch):
    """Fix a surface twice: the second fix starts from the first one's outline, which
    holds OBJECT pixels the user added. An add loop drawn over them (already selected,
    so it adds nothing new) and the outline itself must both survive the save; they were
    cut by the labels, leaving a hole where the editor showed the selection."""
    import numpy as np

    from app.pipeline import labels, lasso, scan

    s, room = _scene_room(client, monkeypatch, rug=RUG)
    rid = room["id"]
    rug = s.labels == labels.OBJECT
    inner_rug = cv2.erode(rug.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)

    def fake_apply(img, polygon, mode, base=None, labels=None, segmenter=None, room_id="", geo=None, snap=True):
        return base | rug

    monkeypatch.setattr(lasso, "apply_loop", fake_apply)
    ys, xs = np.nonzero(rug)
    over_rug = [[int(xs.min()), int(ys.min())], [int(xs.max()), int(ys.min())],
                [int(xs.max()), int(ys.max())], [int(xs.min()), int(ys.max())]]

    def fix_floor():
        sel = client.post(f"/api/rooms/{rid}/scan/surfaces/floor/selection").json()
        r = client.post(f"/api/rooms/{rid}/segment/loop", json={
            "polygon": over_rug, "mode": "add", "base_mask_id": sel["mask_id"], "surface": "floor"})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
            "kind": "floor", "mask_id": r.json()["mask_id"], "quad": sel["quad"],
            "quad_width_mm": sel["quad_width_mm"], "quad_height_mm": sel["quad_height_mm"], "replaces": "floor"})
        assert r.status_code == 200, r.text
        return next(x for x in scan.load_scan(rid).surfaces if x.id == "floor").alpha

    assert fix_floor()[inner_rug].min() > 0.95  # first fix: circled in
    assert fix_floor()[inner_rug].min() > 0.95  # second fix: already in, drawn over again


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


# ------------------------------------------------------------ clad an object (a box)

CLAD_BOX = (700.0, 1300.0, 1800.0, 2300.0, 700.0)  # x0, x1, z0, z1, top: front, side and top in view


def _box_room(client, monkeypatch):
    """A room with a box standing on the floor (the labeller calls it an object)."""
    from app.pipeline import depth, labels

    s = syn.Scene(yaw_deg=-20, obj=CLAD_BOX)
    monkeypatch.setattr(labels, "get_labeler", lambda: _StubLabeler(s.labels))
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator(s.geometry(stride=4)))
    png = cv2.imencode(".png", s.image)[1].tobytes()
    r = client.post("/api/rooms", files={"image": ("r.png", png, "image/png")})
    assert r.status_code == 200, r.text
    return s, r.json()


def _save_selection(client, rid, mask, kind="wall", **extra):
    import numpy as np

    from app import storage

    mask_id = storage.new_id()
    storage.save_image("masks", f"{mask_id}.png", mask.astype(np.uint8) * 255)
    ys, xs = np.nonzero(mask)
    quad = [[float(xs.min()), float(ys.min())], [float(xs.max()), float(ys.min())],
            [float(xs.max()), float(ys.max())], [float(xs.min()), float(ys.max())]]
    return client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": kind, "mask_id": mask_id, "quad": quad, "quad_width_mm": 800.0, **extra})


def test_clad_a_box_saves_one_surface_per_face(client, monkeypatch):
    import json

    import numpy as np

    from app import storage
    from app.pipeline import scan

    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    box = s.obj_axis >= 0
    r = _save_selection(client, rid, box, clad=True)
    assert r.status_code == 200, r.text
    block = r.json()
    assert block["clad"] == {"group": "box-1", "faces": 3}
    faces = [x for x in block["surfaces"] if x["group"] == "box-1"]
    assert len(faces) == 3 and all(x["kind"] == "wall" for x in faces)
    assert sorted(x["label"] for x in faces) == ["Box 1 front", "Box 1 side", "Box 1 top"]
    # kept on disk, alphas included
    meta = json.loads((storage.root() / "scans" / rid / "scan.json").read_text(encoding="utf-8"))
    assert sorted(m["group"] for m in meta["surfaces"] if m.get("group")) == ["box-1"] * 3
    for x in faces:
        assert (storage.root() / "scans" / rid / f"{x['id']}.png").exists()
    by_id = {x.id: x for x in scan.load_scan(rid).surfaces}
    # tiled although the labels say OBJECT: each true face is covered by one of them
    for a in range(3):
        inner = cv2.erode((s.obj_axis == a).astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
        best = max(by_id[x["id"]].alpha[inner].mean() for x in faces)
        assert best > 0.95, a
    total = np.sum([by_id[x["id"]].alpha for x in faces], axis=0)
    inner_box = cv2.erode(box.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
    assert total[inner_box].min() > 0.95
    # the wall behind and the floor lose the box
    for x in by_id.values():
        if x.kind in ("floor", "wall") and x.group is None:
            assert x.alpha[inner_box].max() < 0.05, x.id


def test_clad_faces_start_their_grid_on_the_box_corner(client, monkeypatch):
    import numpy as np

    from app.pipeline import geometry, scan

    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    assert _save_selection(client, rid, s.obj_axis >= 0, clad=True).status_code == 200
    faces = [x for x in scan.load_scan(rid).surfaces if x.group == "box-1"]
    K = geometry.intrinsics(s.f, s.w, s.h)
    x0, x1, z0, z1, top = CLAD_BOX
    # the camera (x = 0) sees the box's front (z = z0) and its left side (x = x0): they
    # share the vertical edge at (x0, z0); on the floor (room frame -> camera)
    corner = s.R @ np.array([x0, s.cam_h, z0])
    for face in faces:
        if face.label.endswith("top"):
            continue
        u, v = scan._plane_coords(face.plane, corner, K)
        assert abs(u - face.offset_mm[0]) < 2.0, face.label
        assert abs(v - face.offset_mm[1]) < 2.0, face.label  # the floor line


def test_clad_a_flat_wall_or_without_depth_is_one_surface(client, monkeypatch):
    from app import storage

    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    flat = s.wall.copy()
    flat[:, :] &= False
    flat[60:200, 100:400] = s.wall[60:200, 100:400]
    r = _save_selection(client, rid, flat, clad=True)
    assert r.status_code == 200, r.text
    assert r.json()["clad"] == {"faces": 1, "reason": "one_plane"}
    assert all(x["group"] is None for x in r.json()["surfaces"])
    storage.path("geometry", f"{rid}.npz").unlink()
    r = _save_selection(client, rid, s.obj_axis >= 0, clad=True)
    assert r.status_code == 200, r.text
    assert r.json()["clad"] == {"faces": 1, "reason": "no_depth"}


def test_clad_is_for_walls_only(client, monkeypatch):
    s, room = _box_room(client, monkeypatch)
    for kind in ("floor", "countertop"):
        r = _save_selection(client, room["id"], s.obj_axis >= 0, kind=kind, clad=True)
        assert r.status_code == 400, kind


def test_clad_again_replaces_the_whole_box(client, monkeypatch):
    from app import storage
    from app.pipeline import scan

    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    first = _save_selection(client, rid, s.obj_axis >= 0, clad=True).json()
    old = [x["id"] for x in first["surfaces"] if x["group"] == "box-1"]
    r = _save_selection(client, rid, s.obj_axis >= 0, clad=True, replaces=old[1])
    assert r.status_code == 200, r.text
    assert r.json()["clad"]["group"] == "box-1"
    surfaces = scan.load_scan(rid).surfaces
    assert sum(x.group == "box-1" for x in surfaces) == 3
    assert not any(x.group not in (None, "box-1") for x in surfaces)
    on_disk = {p.stem for p in (storage.root() / "scans" / rid).glob("*.png")} - {"labels", "classes"}
    assert on_disk == {x.id for x in surfaces}


def test_a_plain_fix_of_a_box_makes_it_one_wall(client, monkeypatch):
    """Fix a surface on a box with "tile every side" unticked: the customer says it is
    not a box. The whole box becomes one plain wall. Replacing only the face that was
    opened left the other faces under it (the same pixels tiled twice, a ragged seam
    between them) and gave that face a frame of its own, so nothing lined up."""
    import numpy as np

    from app import storage
    from app.pipeline import scan

    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    box = s.obj_axis >= 0
    block = _save_selection(client, rid, box, clad=True).json()
    faces = [x["id"] for x in block["surfaces"] if x["group"] == "box-1"]
    assert len(faces) == 3
    side = next(x["id"] for x in block["surfaces"] if x["label"] == "Box 1 side")
    # as the editor does it: it starts from the object's own outline (all its faces)
    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/{side}/selection").json()
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "wall", "mask_id": sel["mask_id"], "quad": sel["quad"], "quad_width_mm": sel["quad_width_mm"],
        "quad_height_mm": sel["quad_height_mm"], "replaces": side})
    assert r.status_code == 200, r.text
    after = r.json()["surfaces"]
    assert all(x["group"] is None for x in after)
    assert [x["id"] for x in after if x["id"] in faces] == [side]
    wall = next(x for x in after if x["id"] == side)
    assert wall["label"].startswith("Wall ")
    surfaces = scan.load_scan(rid).surfaces
    inner = cv2.erode(box.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    covered = np.sum([x.alpha for x in surfaces], axis=0)
    assert covered[inner].min() > 0.95 and covered[inner].max() < 1.05  # once, not twice
    on_disk = {q.stem for q in (storage.root() / "scans" / rid).glob("*.png")} - {"labels", "classes"}
    assert on_disk == {x.id for x in surfaces}


def test_a_box_left_half_fixed_by_an_older_save_is_read_as_one_wall(client, monkeypatch):
    """A scan written before that: one face of a box saved again as a plain surface (its
    plane the editor's own quad), its sibling faces still under it. It is read as the
    one wall the customer made of it."""
    import dataclasses

    from app.pipeline import geometry, scan

    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    box = s.obj_axis >= 0
    _save_selection(client, rid, box, clad=True)
    with scan.room_lock(rid):
        saved = scan.load_scan(rid)
        front = next(x for x in saved.surfaces if x.label == "Box 1 front")
        own = geometry.Plane(front.plane.quad, front.plane.width_mm, front.plane.height_mm)  # source "quad"
        k = saved.surfaces.index(front)
        saved.surfaces[k] = dataclasses.replace(front, plane=own, offset_mm=(0.0, 0.0), alpha=box.astype("float32"))
        scan.save_scan(rid, saved)
    read = scan.load_scan(rid)
    assert all(x.group is None for x in read.surfaces)
    assert [x.id for x in read.surfaces if x.label.startswith("Box")] == []
    wall = next(x for x in read.surfaces if x.id == front.id)
    assert wall.label == "Wall " + front.id.split("-")[1] and wall.source == "hand"
    assert len([x for x in read.surfaces if x.kind == "wall"]) == len([x for x in saved.surfaces if x.kind == "wall"]) - 2
    block = client.get(f"/api/rooms/{rid}").json()["scan"]
    assert all(x["group"] is None for x in block["surfaces"])


def test_fixing_a_box_face_selects_the_whole_box(client, monkeypatch):
    from app import storage

    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    block = _save_selection(client, rid, s.obj_axis >= 0, clad=True).json()
    face = next(x for x in block["surfaces"] if x["label"] == "Box 1 side")
    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/{face['id']}/selection").json()
    mask = storage.load_image("masks", f"{sel['mask_id']}.png", cv2.IMREAD_GRAYSCALE) > 127
    box = s.obj_axis >= 0
    assert (mask & box).sum() > 0.97 * box.sum()


def test_compose_draws_the_box_over_the_wall_behind(client, monkeypatch):
    import numpy as np

    from app import storage
    from app.pipeline import scan

    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    block = _save_selection(client, rid, s.obj_axis >= 0, clad=True).json()
    faces = [x["id"] for x in block["surfaces"] if x["group"] == "box-1"]
    walls = [x["id"] for x in block["surfaces"] if x["kind"] == "wall" and x["group"] is None]
    marble = _post_marble(client, surfaces="wall").json()
    saved = _capture_renders(monkeypatch)
    # the frontend lists the box's faces first: the render order must not depend on it
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(marble["id"], faces + walls)]})
    assert r.status_code == 200, r.text
    out = saved[-1].astype(int)
    photo = storage.load_image("rooms", f"{rid}.jpg").astype(int)
    diff = np.abs(out - photo).max(-1)
    by_id = {x.id: x for x in scan.load_scan(rid).surfaces}
    for f in faces:
        assert diff[by_id[f].alpha > 0.99].mean() > 10, f
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(marble["id"], walls)]})
    assert r.status_code == 200, r.text
    walls_only = saved[-1].astype(int)
    inner = cv2.erode((s.obj_axis >= 0).astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
    assert np.abs(out - walls_only).max(-1)[inner].mean() > 10


# A pillar the label model calls "wall": 120 mm wide, 400 mm deep, on the back wall, floor to above
# the view. The same scene as PILLAR / _room in test_leftover.py (written out again: tests/ has no
# shared module for it).
PILLAR = (900.0, 1020.0, 2600.0, 3000.0, -2000.0)


def _pillar_room(client, monkeypatch, leftovers=True):
    """A room with a deep pillar the labeller calls wall; `leftovers` is MARBLE_WALL_LEFTOVERS."""
    from app.pipeline import depth, labels
    from app.pipeline.labels import WALL

    monkeypatch.setenv("MARBLE_WALL_LEFTOVERS", "on" if leftovers else "off")
    s = syn.Scene(yaw_deg=0, pitch_deg=5, wall_z=3000.0, ceiling_y=-1300.0, side_wall_x=-1500.0, obj=PILLAR)
    lab = s.labels.copy()
    lab[s.part == s.OBJ] = WALL
    monkeypatch.setattr(labels, "get_labeler", lambda: _StubLabeler(lab))
    monkeypatch.setattr(depth, "get_estimator", lambda: _StubEstimator(s.geometry(stride=4)))
    png = cv2.imencode(".png", s.image)[1].tobytes()
    r = client.post("/api/rooms", files={"image": ("r.png", png, "image/png")})
    assert r.status_code == 200, r.text
    return s, r.json()


def test_an_uploaded_room_with_a_deep_pillar_offers_it_as_a_box(client, monkeypatch):
    s, room = _pillar_room(client, monkeypatch)
    faces_ = [x for x in room["scan"]["surfaces"] if x["group"] == "box-1"]
    assert sorted(x["label"] for x in faces_) == ["Box 1 front", "Box 1 side"]
    assert all(x["kind"] == "wall" for x in faces_)
    from app.pipeline import scan
    from app.services import scanning
    # the scan made them (the API's block does not say; scan.json's `made_by` does): a rescan may replace them
    assert {x.source for x in scan.load_scan(room["id"]).surfaces if x.group} == {"scan"}
    assert scanning.scan_summary(room["id"])["hand_surfaces"] == 0


def test_a_deep_pillar_is_left_alone_with_the_switch_off(client, monkeypatch):
    s, room = _pillar_room(client, monkeypatch, leftovers=False)
    assert not [x for x in room["scan"]["surfaces"] if x["group"]]


def test_the_pillar_is_drawn_with_the_walls_tile(client, monkeypatch):
    """Compose with one wall layer for "all walls": with the pillar found its pixels are
    the tile's, not the photo's; without it the same pixels stay the photo's."""
    import numpy as np

    from app import storage

    marble = _post_marble(client, surfaces="wall").json()
    saved = _capture_renders(monkeypatch)

    def moved(leftovers):
        """The mean grey-level change over the pillar's pixels, render against photo."""
        s, room = _pillar_room(client, monkeypatch, leftovers=leftovers)
        rid = room["id"]
        walls = [x["id"] for x in room["scan"]["surfaces"] if x["kind"] == "wall"]
        r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(marble["id"], walls)]})
        assert r.status_code == 200, r.text
        photo = storage.load_image("rooms", f"{rid}.jpg").astype(int)
        diff = np.abs(saved[-1].astype(int) - photo).max(-1)
        return diff[s.part == s.OBJ].mean()

    on = moved(True)
    off = moved(False)
    assert on > 10, on
    assert off < on / 2, (off, on)


def test_the_cross_removes_every_face_of_a_scan_made_box(client, monkeypatch):
    s, room = _pillar_room(client, monkeypatch)
    sid = next(x["id"] for x in room["scan"]["surfaces"] if x["group"] == "box-1")
    r = client.delete(f"/api/rooms/{room['id']}/scan/surfaces/{sid}")
    assert r.status_code == 200, r.text
    assert not [x for x in r.json()["surfaces"] if x["group"]]  # the route answers the scan block itself


def test_a_hand_edit_clears_the_reasons_the_scan_saved(client, monkeypatch):
    """`scan.json` lists the pieces the scan left bare or clad; once a person has removed the box
    (or replaced a surface, or saved a clad object) those pixels are not what it described."""
    from app.pipeline import scan

    s, room = _pillar_room(client, monkeypatch)
    rid = room["id"]
    assert [d["group"] for d in scan.load_scan(rid).leftovers] == ["box-1"]
    sid = next(x["id"] for x in room["scan"]["surfaces"] if x["group"] == "box-1")
    assert client.delete(f"/api/rooms/{rid}/scan/surfaces/{sid}").status_code == 200
    assert scan.load_scan(rid).leftovers == []


def test_adding_a_surface_by_hand_clears_the_reasons_the_scan_saved(client, monkeypatch):
    from app.pipeline import scan

    s, room = _pillar_room(client, monkeypatch)
    rid = room["id"]
    assert scan.load_scan(rid).leftovers
    back = max((x for x in scan.load_scan(rid).surfaces if x.kind == "wall" and not x.group), key=lambda x: (x.alpha >= 0.5).sum())
    seg = client.post(f"/api/rooms/{rid}/segment",
                      json={"points": [_wall_click(s, back.alpha)], "labels": [1], "surface": "wall"})
    assert seg.status_code == 200, seg.text
    seg = seg.json()
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "wall", "mask_id": seg["mask_id"], "quad": seg["quad"], "quad_width_mm": seg["quad_width_mm"],
        "quad_height_mm": seg["quad_height_mm"]})
    assert r.status_code == 200, r.text
    assert scan.load_scan(rid).leftovers == []


def test_the_splits_save_keeps_the_reasons(client, monkeypatch):
    """A split changes no coverage: what the scan said about its bare pieces still holds."""
    from app.pipeline import scan

    s, room = _pillar_room(client, monkeypatch)
    rid = room["id"]
    wall = next(x["id"] for x in room["scan"]["surfaces"] if x["kind"] == "wall" and not x["group"])
    r = client.put(f"/api/rooms/{rid}/scan/surfaces/{wall}/splits", json={"lines": [[400, 0, 400, 700]], "parts": {}})
    assert r.status_code == 200, r.text
    assert [d["group"] for d in scan.load_scan(rid).leftovers] == ["box-1"]


def test_clad_closes_the_hairline_between_the_object_and_the_wall(client, monkeypatch):
    """The object's selection stops a few pixels short of its outline, and the wall's own
    outline keeps clear of the object: tiled on both sides, the strip of photo left
    between them showed as a dark line around the box. The wall goes on behind it."""
    import numpy as np

    from app.pipeline import scan

    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    box = s.obj_axis >= 0
    tight = cv2.erode(box.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)  # 3 px short all round
    before = np.sum([x.alpha for x in scan.load_scan(rid).surfaces if x.kind in ("floor", "wall")], axis=0)
    ring = cv2.dilate(box.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) & ~tight
    assert (before[ring] < 0.5).mean() > 0.5  # most of the ring is nobody's
    r = _save_selection(client, rid, tight, clad=True)
    assert r.status_code == 200, r.text
    after = np.sum([x.alpha for x in scan.load_scan(rid).surfaces], axis=0)
    assert (after[ring] >= 0.5).mean() > 0.97
    # the wall and the floor stop a little *under* the object's edge (the faces are drawn
    # over them: where two soft edges only met, the photo showed through), nowhere else
    twice = after > 1.02
    k = lambda n: np.ones((n, n), np.uint8)  # noqa: E731
    saved = np.sum([x.alpha for x in scan.load_scan(rid).surfaces if x.group], axis=0) >= 0.5  # the object, as saved
    near_edge = (cv2.dilate(saved.astype(np.uint8), k(9)) & ~cv2.erode(saved.astype(np.uint8), k(17))).astype(bool)
    assert not (twice & ~near_edge).any()


def test_a_clad_object_is_lit_against_its_largest_face_and_the_wall_behind():
    """The other faces keep their light relative to the largest one; the whole object is
    as much brighter than the wall behind as the room's light says, within bounds."""
    import numpy as np

    from app.services import cladding
    from app.pipeline import geometry, scan

    h, w = 120, 200
    plane = geometry.Plane(np.array([[0, 0], [10, 0], [10, 10], [0, 10]], np.float64), 100.0, 100.0)

    def surf(sid, x0, x1, group=None):
        a = np.zeros((h, w), np.float32)
        a[20:100, x0:x1] = 1.0
        return scan.ScanSurface(sid, "wall", sid, plane, (0.0, 0.0), a, source="hand", group=group)

    room_scan = scan.RoomScan("ok", [surf("wall-1", 0, 80), surf("wall-2", 80, 150, "box-1"),
                                     surf("wall-3", 150, 170, "box-1")])
    shading = np.ones((h, w), np.float32)
    shading[:, 80:150] = 2.5  # the front, in the window's light
    shading[:, 150:170] = 0.5  # the side, in the shade
    ref, gain = cladding.group_light(room_scan, None, shading)["box-1"]
    assert np.array_equal(ref, room_scan.surfaces[1].alpha >= 0.5)  # the largest face, not all of them
    assert gain == pytest.approx(cladding.GROUP_GAIN[1] ** (1 / 2.2))  # 2.5 x the wall: bounded
    shading[:, 80:150] = 1.1
    assert cladding.group_light(room_scan, None, shading)["box-1"][1] == pytest.approx(1.1 ** (1 / 2.2))
    assert cladding.group_light(room_scan, None, None)["box-1"][1] == 1.0  # no light map: no gain
    room_scan.surfaces.pop(0)  # no wall beside it
    assert cladding.group_light(room_scan, None, shading)["box-1"][1] == 1.0


def test_remove_a_wall(client, monkeypatch):
    """A wall the scan got wrong (two walls found as one) can be taken out, so the
    customer can draw the real ones; the rest of the room stays as it was."""
    from app import storage

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    before = room["scan"]["surfaces"]
    assert (storage.root() / "scans" / rid / "wall-1.png").exists()

    r = client.delete(f"/api/rooms/{rid}/scan/surfaces/wall-1")
    assert r.status_code == 200, r.text
    block = r.json()
    assert block["status"] == "ok"
    assert block["surfaces"] == [x for x in before if x["id"] != "wall-1"]
    assert client.get(f"/api/rooms/{rid}/scan").json() == block
    assert not (storage.root() / "scans" / rid / "wall-1.png").exists()
    # the room still composes with what is left, and no longer with the removed wall
    marble = _post_marble(client).json()
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(marble["id"], ["wall-2"])]})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(marble["id"], ["wall-1"])]})
    assert r.status_code >= 400
    # gone is gone: a second remove finds nothing
    assert client.delete(f"/api/rooms/{rid}/scan/surfaces/wall-1").status_code == 404


def test_remove_surface_refusals(client, monkeypatch):
    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    assert client.delete(f"/api/rooms/{rid}/scan/surfaces/wall-9").status_code == 404
    assert client.delete("/api/rooms/0123456789abcdef/scan/surfaces/wall-1").status_code == 404
    # a slab's face is not a surface of its own: it goes with its countertop
    assert client.delete(f"/api/rooms/{rid}/scan/surfaces/counter-1-edge").status_code == 400
    assert client.get(f"/api/rooms/{rid}/scan").json() == room["scan"]


def test_remove_surface_without_scan_404(client):
    img, _ = syn.make_room()
    bare = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    assert client.delete(f"/api/rooms/{bare['id']}/scan/surfaces/floor").status_code == 404


def test_remove_a_countertop_takes_its_faces(client, monkeypatch):
    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    ids = [x["id"] for x in room["scan"]["surfaces"]]
    assert {"counter-1", "counter-1-edge"} <= set(ids)
    r = client.delete(f"/api/rooms/{rid}/scan/surfaces/counter-1")
    assert r.status_code == 200, r.text
    assert [x["id"] for x in r.json()["surfaces"]] == [i for i in ids if not i.startswith("counter-1")]


def test_remove_a_box_face_takes_the_whole_box(client, monkeypatch):
    s, room = _box_room(client, monkeypatch)
    rid = room["id"]
    block = _save_selection(client, rid, s.obj_axis >= 0, clad=True).json()
    faces = [x["id"] for x in block["surfaces"] if x["group"] == "box-1"]
    assert len(faces) == 3
    r = client.delete(f"/api/rooms/{rid}/scan/surfaces/{faces[1]}")
    assert r.status_code == 200, r.text
    assert [x["id"] for x in r.json()["surfaces"]] == [x["id"] for x in block["surfaces"] if x["group"] != "box-1"]


def test_removed_wall_can_be_drawn_again_and_is_logged(client, monkeypatch):
    """Remove, then add by hand: the new wall takes the free id; the training log keeps
    what was removed (the scan's mistake) beside the fixes."""
    import json

    from app import storage
    from app.pipeline import scan

    s, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    wall = next(x for x in scan.load_scan(rid).surfaces if x.id == "wall-1")
    click = _wall_click(s, wall.alpha)
    assert client.delete(f"/api/rooms/{rid}/scan/surfaces/wall-1").status_code == 200

    removed = sorted((storage.root() / "training" / rid / "removed").iterdir())
    assert len(removed) == 1
    meta = json.loads((removed[0] / "meta.json").read_text(encoding="utf-8"))
    assert meta["surface_ids"] == ["wall-1"] and meta["kind"] == "wall" and meta["made_by"] == ["scan"]
    assert (removed[0] / "wall-1.png").exists()
    assert not list((storage.root() / "training").rglob("*.tmp"))

    seg = client.post(f"/api/rooms/{rid}/segment", json={"points": [click], "labels": [1], "surface": "wall"}).json()
    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "wall", "mask_id": seg["mask_id"], "quad": seg["quad"], "quad_width_mm": seg["quad_width_mm"]})
    assert r.status_code == 200, r.text
    assert sorted(x["id"] for x in r.json()["surfaces"]) == sorted(x["id"] for x in room["scan"]["surfaces"])


def test_remove_surface_without_training_log(client, monkeypatch):
    from app import storage

    monkeypatch.setenv("MARBLE_TRAINING_LOG", "off")
    _, room = _scene_room(client, monkeypatch)
    assert client.delete(f"/api/rooms/{room['id']}/scan/surfaces/wall-1").status_code == 200
    assert not (storage.root() / "training").exists()


def _spy_on_the_band(monkeypatch):
    from app.pipeline import band

    calls = []
    real = band.retone

    def spy(render, photo, label_map, tiled, codes):
        out = real(render, photo, label_map, tiled, codes)
        calls.append({"render": render.copy(), "out": out.copy(), "labels": label_map, "tiled": tiled.copy(),
                      "codes": set(codes)})
        return out

    monkeypatch.setattr(band, "retone", spy)
    return calls


def test_the_room_view_re_tones_the_rim_around_objects(client, monkeypatch):
    """With the band switched on, the last step of the room view: the rim of old surface around an
    object is re-toned, and nothing away from objects changes."""
    from app.pipeline import band
    from app.pipeline.labels import FLOOR, OBJECT, WALL

    from .test_room_scale import _dark_marble, _layer

    _, room = _scene_room(client, monkeypatch, obj=(-1200.0, -400.0, 3000.0, 3600.0, 600.0))
    calls = _spy_on_the_band(monkeypatch)
    monkeypatch.setenv("MARBLE_BAND", "on")
    r = client.post(f"/api/rooms/{room['id']}/compose",
                    json={"layers": [_layer(_dark_marble(client)["id"], ["floor", "wall-1", "wall-2"])]})
    assert r.status_code == 200, r.text
    assert len(calls) == 1 and calls[0]["codes"] == {FLOOR, WALL}
    c = calls[0]
    obj = c["labels"] == OBJECT
    changed = (c["out"] != c["render"]).any(-1)
    assert changed.sum() > 200
    d_out = cv2.distanceTransform((~obj).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    d_in = cv2.distanceTransform(obj.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    assert (d_out[changed & ~obj] <= band.RING_PX).all()
    assert (d_in[changed & obj] <= band.INSIDE_PX + 1).all()


def test_the_room_view_is_not_re_toned_by_default(client, monkeypatch):
    from .test_room_scale import _dark_marble, _layer

    _, room = _scene_room(client, monkeypatch, obj=(-1200.0, -400.0, 3000.0, 3600.0, 600.0))
    calls = _spy_on_the_band(monkeypatch)
    r = client.post(f"/api/rooms/{room['id']}/compose",
                    json={"layers": [_layer(_dark_marble(client)["id"], ["floor", "wall-1", "wall-2"])]})
    assert r.status_code == 200, r.text
    assert calls == []
