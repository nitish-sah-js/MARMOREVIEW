"""The sellers' training corpus: what they upload and what they change.

Every product a seller adds, every photo they replace and every field they
edit is kept here with its labels, so the corpus can be turned into a dataset
later without asking the sellers again:

    storage/training/sellers/{seller_id}/
        products/{product_id}/
            image.jpg              the photo as it is now
            meta.json              the declared attributes (size, finish, surfaces)
            revisions/{n}.jpg      the photos that were replaced
        edits.jsonl                one line per edit: what changed, and when

The labels are the seller's own declarations - the slab's real size, its
finish, the surfaces it is offered for - and the photo's own resolution in
pixels per millimetre (`source_px_per_mm`), which says whether the photo is
coarse enough to show the pattern at all.

On by default; `MARBLE_SELLER_TRAINING_LOG=off` stops it. Logging never fails
a request: a problem is logged as a warning.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from pathlib import Path

from . import storage

log = logging.getLogger("marble.seller_training")

_lock = threading.Lock()


def enabled() -> bool:
    return os.environ.get("MARBLE_SELLER_TRAINING_LOG", "on").strip().lower() not in (
        "off", "0", "false", "no")


def _seller_dir(seller_id: str) -> Path:
    d = storage.root() / "training" / "sellers" / seller_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _product_dir(seller_id: str, product_id: str) -> Path:
    d = _seller_dir(seller_id) / "products" / product_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def log_upload(seller_id: str, product_id: str, image_name: str, attributes: dict) -> None:
    """A product was added: keep its photo and what the seller declared."""
    if not enabled() or not seller_id:
        return
    try:
        d = _product_dir(seller_id, product_id)
        photo = storage.path("marbles", image_name)
        if photo.exists():
            _write_atomic(d / "image.jpg", photo.read_bytes())
        meta = {"product_id": product_id, "seller_id": seller_id, "image": "image.jpg",
                "uploaded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **attributes}
        _write_atomic(d / "meta.json", json.dumps(meta, indent=1).encode("utf-8"))
    except Exception:
        log.warning("seller training log: could not log the upload of %s", product_id, exc_info=True)


def log_revision(seller_id: str, product_id: str, image_name: str, attributes: dict) -> None:
    """The photo was replaced: the old one is kept (a rejected photo is a label
    too), and the new one becomes the current one."""
    if not enabled() or not seller_id:
        return
    try:
        d = _product_dir(seller_id, product_id)
        old = d / "image.jpg"
        if old.exists():
            revisions = d / "revisions"
            revisions.mkdir(parents=True, exist_ok=True)
            n = 1 + len(list(revisions.glob("*.jpg")))
            shutil.copyfile(old, revisions / f"{n}.jpg")
        photo = storage.path("marbles", image_name)
        if photo.exists():
            _write_atomic(d / "image.jpg", photo.read_bytes())
        meta = {"product_id": product_id, "seller_id": seller_id, "image": "image.jpg",
                "uploaded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **attributes}
        _write_atomic(d / "meta.json", json.dumps(meta, indent=1).encode("utf-8"))
    except Exception:
        log.warning("seller training log: could not log the revision of %s", product_id, exc_info=True)


def log_edit(seller_id: str, kind: str, product_id: str, changed: list[str],
             attributes: dict | None = None) -> None:
    """A product's fields were changed.

    The line goes to the seller the product belongs to, not to whoever changed
    it: the corpus belongs to the product, and the labels it holds must be the
    product's own.
    """
    if not enabled() or not seller_id:
        return
    try:
        if attributes:
            _update_meta(seller_id, product_id, attributes)
        d = _seller_dir(seller_id)
        row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "seller_id": seller_id,
               "kind": kind, "product_id": product_id, "changed": changed}
        if attributes:
            row["attributes"] = attributes
        with _lock:
            with open(d / "edits.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
    except Exception:
        log.warning("seller training log: could not log the edit of %s", product_id, exc_info=True)


def _update_meta(seller_id: str, product_id: str, attributes: dict) -> None:
    """Keep the product's labels in step with the product itself."""
    meta_path = _product_dir(seller_id, product_id) / "meta.json"
    if not meta_path.exists():
        return
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta.update(attributes)
    meta["changed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    _write_atomic(meta_path, json.dumps(meta, indent=1).encode("utf-8"))


def log_tile(seller_id: str, tile_id: str, image_name: str, attributes: dict) -> None:
    """A tile in the seller's own library (not published yet)."""
    if not enabled() or not seller_id:
        return
    try:
        d = _product_dir(seller_id, f"tile-{tile_id}")
        photo = storage.path("tiles", image_name)
        if photo.exists():
            _write_atomic(d / "image.jpg", photo.read_bytes())
        meta = {"tile_id": tile_id, "seller_id": seller_id, "image": "image.jpg",
                "kind": "tile", "uploaded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **attributes}
        _write_atomic(d / "meta.json", json.dumps(meta, indent=1).encode("utf-8"))
    except Exception:
        log.warning("seller training log: could not log the tile %s", tile_id, exc_info=True)


def summary(seller_id: str | None = None) -> dict:
    """What the corpus holds (the admin's overview)."""
    root = storage.root() / "training" / "sellers"
    if not root.exists():
        return {"sellers": [], "products": 0, "photos": 0, "edits": 0}
    sellers, products, photos, edits = [], 0, 0, 0
    for seller in sorted(p for p in root.iterdir() if p.is_dir()):
        if seller_id and seller.name != seller_id:
            continue
        prods = list((seller / "products").glob("*")) if (seller / "products").exists() else []
        n_photos = sum(1 for _ in seller.rglob("*.jpg"))
        n_edits = 0
        edits_file = seller / "edits.jsonl"
        if edits_file.exists():
            n_edits = sum(1 for line in edits_file.read_text(encoding="utf-8").splitlines() if line.strip())
        sellers.append({"seller_id": seller.name, "products": len(prods),
                        "photos": n_photos, "edits": n_edits})
        products += len(prods)
        photos += n_photos
        edits += n_edits
    return {"sellers": sellers, "products": products, "photos": photos, "edits": edits}
