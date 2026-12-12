"""The sellers' training corpus: what they upload and what they change.

The corpus is the material a model would be trained on later; for now it is
only kept, cleanly labelled and exportable.
"""
from __future__ import annotations

import json

import pytest


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MARBLE_SEGMENTER", "classic")
    monkeypatch.setenv("MARBLE_GEOMETRY", "classic")
    monkeypatch.setenv("MARBLE_LABELER", "off")
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    from app import models, storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _seller(app, email="seller@example.com"):
    from tests.people import seller

    return seller(app, email)


def test_an_upload_lands_in_the_corpus(client):
    from app import storage
    from app.main import app
    from tests.people import product

    me = _seller(app)
    prod = product(me, name="Statuario", surfaces="floor,wall")

    corpus = storage.root() / "training" / "sellers"
    sellers = list(corpus.iterdir())
    assert len(sellers) == 1
    folder = sellers[0] / "products" / prod["id"]
    assert (folder / "image.jpg").exists()
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert meta["name"] == "Statuario"
    assert meta["surfaces"] == "floor,wall"
    assert meta["width_mm"] == 600
    assert meta["finish"] == "polished"
    # the photo's own resolution is a label too: it says whether it can show the pattern
    assert meta["source_px_per_mm"] is not None


def test_an_edit_is_kept(client):
    from app import storage
    from app.main import app
    from tests.people import product

    me = _seller(app)
    prod = product(me)
    me.put(f"/api/marbles/{prod['id']}", json={"name": "Statuario White", "finish": "honed"})

    corpus = storage.root() / "training" / "sellers"
    edits = next(corpus.glob("*/edits.jsonl"))
    rows = [json.loads(line) for line in edits.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert rows
    assert rows[-1]["product_id"] == prod["id"]
    assert sorted(rows[-1]["changed"]) == ["finish", "name"]
    # the labels follow the product: the corpus must not keep the old ones
    meta = json.loads(next(corpus.glob(f"*/products/{prod['id']}/meta.json")).read_text(encoding="utf-8"))
    assert meta["name"] == "Statuario White"
    assert meta["finish"] == "honed"


def test_a_replaced_photo_is_kept_as_a_revision(client):
    import cv2

    from app import storage
    from app.main import app
    from tests.people import product
    from . import synthetic as syn

    me = _seller(app)
    prod = product(me)
    me.post(f"/api/marbles/{prod['id']}/photo",
            files={"image": ("m.jpg", cv2.imencode(".jpg", syn.make_marble(seed=2))[1].tobytes(),
                             "image/jpeg")})

    corpus = storage.root() / "training" / "sellers"
    folder = next(corpus.glob(f"*/products/{prod['id']}"))
    assert (folder / "image.jpg").exists()
    assert list((folder / "revisions").glob("*.jpg"))


def _export_module():
    """The export script, loaded from its file (the scripts are not a package)."""
    import importlib.util
    from pathlib import Path

    p = Path(__file__).resolve().parents[1] / "scripts" / "export_seller_dataset.py"
    spec = importlib.util.spec_from_file_location("export_seller_dataset", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_corpus_can_be_exported(client, tmp_path):
    from app import storage
    from app.main import app
    from tests.people import product

    me = _seller(app)
    prod = product(me, name="Statuario")

    out = tmp_path / "dataset"
    rows = _export_module().export(storage.root(), out)
    assert len(rows) == 1
    assert rows[0]["name"] == "Statuario"
    assert (out / "manifest.jsonl").exists()
    sample = out / rows[0]["seller_id"] / prod["id"] / "image.jpg"
    assert sample.exists()
