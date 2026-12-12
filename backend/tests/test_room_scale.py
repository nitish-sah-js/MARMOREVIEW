"""A room has one scale, and the customer's measurement sets it.

"Width of yellow area" in Fix a surface was a number of its own per surface, while part
of the room was drawn from the depth model's scale: a wall ignored it altogether (the
room's frame, `level.py`), a countertop's slab face too, the floor took it. So a wall
the customer measured kept its tiles' size, and a floor they measured got tiles of
another size than the walls'. The measurement now sets `Room.scale` (real mm per mm of
the depth model), and the room is drawn with it - every surface, in one place.
"""
import numpy as np
import pytest

from . import synthetic as syn
from .test_api import _dark_marble, _jpg, _layer, _scene_room, client  # noqa: F401  (client: the fixture)


def _mm_per_px(plane, at) -> float:
    """The millimetres one image pixel covers on a plane at the pixel `at`: what
    decides how large a tile is drawn there."""
    inv = np.linalg.inv(plane.homography())

    def uv(x, y):
        q = inv @ np.array([x, y, 1.0])
        return q[:2] / q[2]

    return float(np.linalg.norm(uv(at[0] + 1.0, at[1]) - uv(at[0], at[1])))


def _drawn(client, monkeypatch, rid, marble_id, sid):
    """[(alpha, plane)] of every piece the room view draws for a surface, in order (a
    countertop: its top, then its front faces)."""
    from app.api import compose as room_view

    calls = []
    real = room_view.render_surface

    def spy(img, alpha, plane, *a, **kw):
        calls.append((alpha.copy(), plane))
        return real(img, alpha, plane, *a, **kw)

    monkeypatch.setattr(room_view, "render_surface", spy)
    r = client.post(f"/api/rooms/{rid}/compose", json={"layers": [_layer(marble_id, [sid])]})
    monkeypatch.setattr(room_view, "render_surface", real)
    assert r.status_code == 200, r.text
    assert calls, f"{sid} was not drawn"
    return calls


def _middle(alpha):
    ys, xs = np.nonzero(alpha > 0.99)
    return float(np.median(xs)), float(np.median(ys))


def _sizes(client, monkeypatch, rid, marble_id, at):
    """{surface id: mm per pixel as the room view draws it, at the pixel `at[id]`}."""
    return {sid: _mm_per_px(_drawn(client, monkeypatch, rid, marble_id, sid)[0][1], p) for sid, p in at.items()}


def _room(client, monkeypatch):
    from app.pipeline import scan

    _, room = _scene_room(client, monkeypatch)
    rid = room["id"]
    marble = _dark_marble(client)
    surfaces = {x.id: x for x in scan.load_scan(rid).surfaces}
    assert {"floor", "wall-1", "wall-2", "counter-1"} <= set(surfaces)
    at = {sid: _middle(surfaces[sid].alpha) for sid in ("floor", "wall-1", "wall-2", "counter-1")}
    return rid, marble["id"], at


def _fix(client, rid, sid, kind, times=1.0, **extra):
    """Fix a surface as the editor does: start from its outline, save it with the width
    the field shows multiplied by `times`."""
    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/{sid}/selection")
    assert sel.status_code == 200, sel.text
    sel = sel.json()
    return client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": kind, "mask_id": sel["mask_id"], "quad": sel["quad"],
        "quad_width_mm": sel["quad_width_mm"] * times, "quad_height_mm": sel["quad_height_mm"] * times,
        "replaces": sid, **extra}), sel


def _scale(rid) -> float:
    from app.services.scanning import find_room

    return find_room(rid).scale


@pytest.mark.parametrize("sid,kind", [("wall-1", "wall"), ("floor", "floor"), ("counter-1", "countertop")])
def test_a_typed_width_sets_the_scale_of_the_whole_room(client, monkeypatch, sid, kind):
    """The customer types twice the width the editor shows, on a wall, the floor or a
    countertop: every surface of the room is drawn at twice the scale (its tiles half as
    large in the photo), the surface they measured first of all. A wall kept the depth
    model's scale whatever was typed."""
    rid, marble, at = _room(client, monkeypatch)
    before = _sizes(client, monkeypatch, rid, marble, at)

    r, _ = _fix(client, rid, sid, kind, times=2.0, width_set=True)
    assert r.status_code == 200, r.text
    assert _scale(rid) == pytest.approx(2.0, rel=0.03)

    after = _sizes(client, monkeypatch, rid, marble, at)
    for x in at:
        assert after[x] / before[x] == pytest.approx(2.0, rel=0.04), (x, before[x], after[x])


def test_the_width_the_editor_shows_is_the_one_the_room_is_drawn_with(client, monkeypatch):
    """After a measurement, the field shows the measured size for the surface, and the
    room's other surfaces in the same scale; saving again without typing changes nothing."""
    rid, marble, at = _room(client, monkeypatch)
    r, shown = _fix(client, rid, "wall-1", "wall", times=3.0, width_set=True)
    assert r.status_code == 200, r.text

    again = client.post(f"/api/rooms/{rid}/scan/surfaces/wall-1/selection").json()
    assert again["quad_width_mm"] == pytest.approx(3.0 * shown["quad_width_mm"], rel=0.03)
    floor = client.post(f"/api/rooms/{rid}/scan/surfaces/floor/selection").json()
    scanned = next(x for x in client.get(f"/api/rooms/{rid}/scan").json()["surfaces"] if x["id"] == "floor")
    assert floor["quad_width_mm"] == pytest.approx(_scale(rid) * scanned["width_mm"], rel=0.01)

    before = _sizes(client, monkeypatch, rid, marble, at)
    r, _ = _fix(client, rid, "wall-1", "wall")  # nothing typed
    assert r.status_code == 200, r.text
    assert _scale(rid) == pytest.approx(3.0, rel=0.03)
    after = _sizes(client, monkeypatch, rid, marble, at)
    for x in at:
        assert after[x] / before[x] == pytest.approx(1.0, rel=0.03), x


def test_a_width_nobody_typed_does_not_move_the_scale(client, monkeypatch):
    """The field's own estimate is rounded to 10 cm: sent back unchanged it is not a
    measurement. The floor took it as one (its tiles 30 % off the walls' here)."""
    rid, marble, at = _room(client, monkeypatch)
    before = _sizes(client, monkeypatch, rid, marble, at)
    r, _ = _fix(client, rid, "floor", "floor", times=1.3)  # no width_set
    assert r.status_code == 200, r.text
    assert _scale(rid) == 1.0
    after = _sizes(client, monkeypatch, rid, marble, at)
    for x in at:
        assert after[x] / before[x] == pytest.approx(1.0, rel=0.03), x


def test_a_slab_is_as_thick_as_the_product_in_the_rooms_scale(client, monkeypatch):
    """A room twice as large as the depth model took it for: the same 40 mm slab is half
    as many pixels thick (its face followed the model's scale, not the customer's)."""
    rid, marble, _ = _room(client, monkeypatch)

    def band_px():
        pieces = _drawn(client, monkeypatch, rid, marble, "counter-1")
        assert len(pieces) >= 2, "the countertop has no front face"
        return float(sum((alpha >= 0.5).sum() for alpha, _ in pieces[1:]))

    before = band_px()
    r, _ = _fix(client, rid, "wall-1", "wall", times=2.0, width_set=True)
    assert r.status_code == 200, r.text
    assert band_px() / before == pytest.approx(0.5, rel=0.25)


def test_a_width_far_from_the_photo_is_refused(client, monkeypatch):
    """15 typed for 1.5: the room would be ten times what the photo shows."""
    rid, marble, at = _room(client, monkeypatch)
    before = client.get(f"/api/rooms/{rid}/scan").json()
    r, _ = _fix(client, rid, "wall-1", "wall", times=10.0, width_set=True)
    assert r.status_code == 400, r.text
    assert "times" in r.json()["detail"]
    assert _scale(rid) == 1.0
    assert client.get(f"/api/rooms/{rid}/scan").json() == before


def test_a_wall_saved_with_a_width_of_its_own_joins_the_rooms_scale(client, monkeypatch):
    """The rooms fixed before the room had one scale: a floor saved with a typed width
    (drawn with it) and a wall saved with another (never drawn with it). The editor
    shows the size the room gives the wall, and the next measurement puts the floor
    in the room's scale too."""
    from dataclasses import replace

    from app.pipeline import scan

    rid, marble, at = _room(client, monkeypatch)
    true = _sizes(client, monkeypatch, rid, marble, at)
    shown = client.post(f"/api/rooms/{rid}/scan/surfaces/wall-1/selection").json()["quad_width_mm"]
    with scan.room_lock(rid):
        old = scan.load_scan(rid)
        for x in old.surfaces:
            if x.id in ("floor", "wall-1"):
                k = 2.0 if x.id == "floor" else 3.0
                x.plane = replace(x.plane, width_mm=x.plane.width_mm * k, height_mm=x.plane.height_mm * k,
                                  source="quad")
                x.offset_mm = (0.0, 0.0)
                x.source = "hand"
        scan.save_scan(rid, old)

    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/wall-1/selection").json()
    assert sel["quad_width_mm"] == pytest.approx(shown, rel=0.03)  # what is drawn, not the 3 x stored

    r = client.post(f"/api/rooms/{rid}/scan/surfaces", json={
        "kind": "wall", "mask_id": sel["mask_id"], "quad": sel["quad"],
        "quad_width_mm": sel["quad_width_mm"] * 1.5, "quad_height_mm": sel["quad_height_mm"] * 1.5,
        "replaces": "wall-1", "width_set": True})
    assert r.status_code == 200, r.text
    after = _sizes(client, monkeypatch, rid, marble, at)
    for x in at:  # the floor as well: 1.5 x the room, not 1.5 x its own 2 x
        assert after[x] / true[x] == pytest.approx(1.5, rel=0.04), x


def test_without_depth_a_typed_width_is_the_surfaces_own(client):
    """No depth points, no room to measure: the surface is laid at the width typed."""
    img, _ = syn.make_room()
    room = client.post("/api/rooms", files={"image": ("r.jpg", _jpg(img), "image/jpeg")}).json()
    seg = client.post(f"/api/rooms/{room['id']}/segment", json={"points": [[700, 650]], "labels": [1]}).json()
    r = client.post(f"/api/rooms/{room['id']}/scan/surfaces",
                    json={"kind": "floor", "mask_id": seg["mask_id"], "quad": seg["quad"],
                          "quad_width_mm": 4321.0, "width_set": True})
    assert r.status_code == 200, r.text
    assert r.json()["surfaces"][0]["width_mm"] == 4321.0
    assert _scale(room["id"]) == 1.0


def test_the_editors_preview_is_the_room_after_the_save(client, monkeypatch):
    """The Result tab of Fix a surface draws the surface at the width typed; unset, at
    the room's own size for the yellow area, whatever rounded number the field holds."""
    from app.api import editor

    rid, marble, at = _room(client, monkeypatch)
    sel = client.post(f"/api/rooms/{rid}/scan/surfaces/floor/selection").json()
    planes = []
    real = editor.render_surface

    def spy(img, alpha, plane, *a, **kw):
        planes.append(plane)
        return real(img, alpha, plane, *a, **kw)

    monkeypatch.setattr(editor, "render_surface", spy)
    body = {"room_id": rid, "mask_id": sel["mask_id"], "marble_id": marble, "quad": sel["quad"],
            "quad_width_mm": sel["quad_width_mm"] * 1.3, "quad_height_mm": sel["quad_height_mm"] * 1.3,
            "surface": "floor"}
    assert client.post("/api/render", json=body).status_code == 200
    assert client.post("/api/render", json={**body, "width_set": True}).status_code == 200
    unset, typed = (_mm_per_px(p, at["floor"]) for p in planes)
    assert typed / unset == pytest.approx(1.3, rel=0.03)
    assert unset == pytest.approx(_mm_per_px(_drawn(client, monkeypatch, rid, marble, "floor")[0][1], at["floor"]),
                                  rel=0.03)


def test_migrate_adds_the_rooms_scale(tmp_path, monkeypatch):
    """A database from before the room had a scale: the column is added, 1 for every room."""
    import sqlite3

    from app import models, storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    (tmp_path).mkdir(exist_ok=True)
    db = sqlite3.connect(tmp_path / "marble.db")
    db.execute("CREATE TABLE room (id VARCHAR PRIMARY KEY, image VARCHAR NOT NULL, width INTEGER NOT NULL, "
               "height INTEGER NOT NULL, focal_px FLOAT NOT NULL, created_at DATETIME NOT NULL)")
    db.execute("INSERT INTO room VALUES ('0123456789abcdef', 'r.jpg', 800, 600, 700.0, '2026-01-01 00:00:00')")
    db.commit()
    db.close()
    with models.session() as s:
        assert s.get(models.Room, "0123456789abcdef").scale == 1.0


def test_the_floor_is_measured_on_the_rooms_own_floor():
    """A floor drawn by hand takes in what stands on it: on a real room 49 % of its
    points lay on one plane, and the room could not measure its own floor - the typed
    width then stayed that floor's alone. The floor is measured on the plane the walls
    stand on; another surface whose points are no plane is still not measured."""
    from types import SimpleNamespace

    from app.pipeline import roomscale
    from app.pipeline.depth import RoomGeometry

    h, w, f = 120, 160, 150.0
    rng = np.random.default_rng(0)
    pts = rng.uniform([-2000, -2000, 1000], [2000, 2000, 5000], (h, w, 3)).astype(np.float32)  # no plane at all
    geo = RoomGeometry(pts, np.ones((h, w), bool), 1, f)
    mask = np.ones((h, w), bool)
    quad = [[40, 70], [120, 70], [150, 110], [10, 110]]
    floor = SimpleNamespace(normal=np.array([0.0, 1.0, 0.0]), distance=1500.0)  # 1.5 m below the camera

    assert roomscale.measure("countertop", mask, quad, geo) is None
    assert roomscale.measure("floor", mask, quad, geo) is None  # no floor known either
    width = roomscale.measure("floor", mask, quad, geo, floor=floor)
    # the quad's far edge, 10 px below the horizon: z = f * 1500 / 10, and 80 px wide there
    far = 80 * (1500.0 / 10)
    near = 140 * (1500.0 / 50)
    assert width == pytest.approx((far + near) / 2, rel=1e-6)
