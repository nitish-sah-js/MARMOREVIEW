"""The tile scan through the API: who may ask, and what comes back."""
from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from .people import anonymous, seller
from .test_tilequad import QUAD, normalised, scene


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    from app import models, storage
    from app.pipeline import segment

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    monkeypatch.setattr(segment, "_segmenter", None)
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def jpeg(img) -> bytes:
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()


PHOTO = jpeg(scene(QUAD, background=(35, 40, 45)))
CORNERS = json.dumps(normalised(QUAD).tolist())


def photo(data: bytes = PHOTO):
    return {"image": ("tile.jpg", data, "image/jpeg")}


def test_a_visitor_may_not_scan(client):
    from app.main import app

    visitor = anonymous(app)
    assert visitor.post("/api/seller/tile-scan/detect", files=photo()).status_code == 401
    assert visitor.post("/api/seller/tile-scan/preview", files=photo(),
                        data={"corners": CORNERS, "aspect": "2"}).status_code == 401


def test_detect_answers_with_four_corners(client):
    from app.main import app

    r = seller(app).post("/api/seller/tile-scan/detect", files=photo())
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"corners", "found", "aspect", "blur_px", "sharp"}
    assert len(body["corners"]) == 4 and all(0 <= v <= 1 for p in body["corners"] for v in p)


def test_detect_refuses_what_is_not_a_photo(client):
    from app.main import app

    r = seller(app).post("/api/seller/tile-scan/detect", files=photo(b"not an image"))
    assert r.status_code == 400 and r.json()["detail"] == "not a supported image"


def test_the_preview_is_the_tile_alone(client):
    from app.main import app

    r = seller(app).post("/api/seller/tile-scan/preview", files=photo(),
                         data={"corners": CORNERS, "aspect": "2"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
    assert abs(img.shape[1] / img.shape[0] - 2.0) < 0.02 and max(img.shape[:2]) <= 1024
    assert img.mean() > 150           # the pale tile, none of the dark table


@pytest.mark.parametrize("corners", ["", "{}", "[[0,0],[1,0],[1,1]]", "[[0.2,0.5],[0.8,0.5],[0.8,0.501],[0.2,0.501]]"])
def test_the_preview_refuses_bad_corners_with_a_sentence(client, corners):
    from app.main import app

    r = seller(app).post("/api/seller/tile-scan/preview", files=photo(),
                         data={"corners": corners, "aspect": "2"})
    assert r.status_code in (400, 422)
    assert isinstance(r.json()["detail"], (str, list))


def test_a_scan_writes_nothing(client, tmp_path):
    from app.main import app

    s = seller(app)
    before = sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
    s.post("/api/seller/tile-scan/detect", files=photo())
    s.post("/api/seller/tile-scan/preview", files=photo(), data={"corners": CORNERS, "aspect": "2"})
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == before


def stored(client_, url: str) -> np.ndarray:
    r = client_.get(url)
    assert r.status_code == 200
    return cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)


DETAILS = {"name": "Slab", "width_mm": "1200", "height_mm": "600"}


@pytest.mark.parametrize("route", ["/api/marbles", "/api/seller/tiles"])
def test_an_upload_with_corners_stores_the_tile_alone(client, route):
    from app.main import app

    s = seller(app)
    r = s.post(route, files=photo(), data={**DETAILS, "corners": CORNERS})
    assert r.status_code == 200, r.text
    img = stored(s, r.json()["image_url"])
    assert abs(img.shape[1] / img.shape[0] - 2.0) < 0.01     # 1200 : 600
    assert img.mean() > 150                                   # no dark table
    assert img.shape[1] >= 800                                # the photo's own resolution


@pytest.mark.parametrize("route", ["/api/marbles", "/api/seller/tiles"])
def test_an_upload_without_corners_is_stored_as_before(client, route):
    from app import storage
    from app.main import app

    s = seller(app)
    r = s.post(route, files=photo(), data=DETAILS)
    assert r.status_code == 200, r.text
    expected = cv2.imdecode(np.frombuffer(jpeg(storage.decode_image(PHOTO, storage.MAX_MARBLE_SIDE)), np.uint8),
                            cv2.IMREAD_COLOR)
    assert np.array_equal(stored(s, r.json()["image_url"]), expected)


def test_a_new_photo_with_corners_takes_the_rows_own_proportions(client):
    from app.main import app

    s = seller(app)
    tile = s.post("/api/seller/tiles", files=photo(), data={**DETAILS, "width_mm": "600"}).json()
    r = s.post(f"/api/seller/tiles/{tile['id']}/photo", files=photo(), data={"corners": CORNERS})
    assert r.status_code == 200, r.text
    img = stored(s, r.json()["image_url"])
    assert abs(img.shape[1] / img.shape[0] - 1.0) < 0.01     # 600 : 600, the row's own
    product = s.post("/api/marbles", files=photo(), data=DETAILS).json()
    r = s.post(f"/api/marbles/{product['id']}/photo", files=photo(), data={"corners": CORNERS})
    assert r.status_code == 200, r.text
    img = stored(s, r.json()["image_url"])
    assert abs(img.shape[1] / img.shape[0] - 2.0) < 0.01     # 1200 : 600


def test_bad_corners_refuse_the_upload_and_store_nothing(client, tmp_path):
    from app.main import app

    s = seller(app)
    r = s.post("/api/marbles", files=photo(), data={**DETAILS, "corners": "[[0,0],[1,0]]"})
    assert r.status_code == 400 and r.json()["detail"].startswith("corners:")
    assert s.get("/api/marbles").json() == []
    assert not list(tmp_path.glob("marbles/*.jpg"))


def test_a_rotated_phone_photo_is_cut_where_the_seller_saw_it(client):
    """A phone held upright stores the photo on its side with an EXIF note. The browser shows it
    upright, so the corners are of the upright photo, and the server must cut that one."""
    import io

    from PIL import Image

    from app.main import app

    upright = scene(QUAD, background=(35, 40, 45))                     # what the seller sees: 1200 x 900
    on_its_side = cv2.rotate(upright, cv2.ROTATE_90_COUNTERCLOCKWISE)  # what the sensor stored
    pil = Image.fromarray(cv2.cvtColor(on_its_side, cv2.COLOR_BGR2RGB))
    exif = pil.getexif()
    exif[0x0112] = 6                                                   # "turn 90 degrees clockwise to view"
    buf = io.BytesIO()
    pil.save(buf, "JPEG", quality=95, exif=exif)
    s = seller(app)
    r = s.post("/api/seller/tiles", files=photo(buf.getvalue()), data={**DETAILS, "corners": CORNERS})
    assert r.status_code == 200, r.text
    img = stored(s, r.json()["image_url"])
    assert img.mean() > 150 and abs(img.shape[1] / img.shape[0] - 2.0) < 0.01
    # the tile's cooler half is still on the left: it was not cut from the sideways photo
    assert img[:, : img.shape[1] // 2, 2].mean() < img[:, img.shape[1] // 2 :, 2].mean()
