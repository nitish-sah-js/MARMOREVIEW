"""Export the sellers' training corpus as a dataset.

The corpus (app/seller_training.py) holds what every seller uploaded and
changed, with the seller's own declarations as the labels:

    <out>/<seller_id>/<product_id>/
        image.jpg         the photo as it is now
        meta.json         the declared attributes (size, finish, surfaces, ...)
        revisions/1.jpg   the photos that were replaced (a rejected photo is a
                          label too: this one was not good enough)
    <out>/manifest.jsonl  one line per product

The edit log (what the seller changed, and when) comes along in each seller's
`edits.jsonl`, copied as it is.

    cd backend
    .venv/Scripts/python scripts/export_seller_dataset.py
    .venv/Scripts/python scripts/export_seller_dataset.py --seller <seller_id> --out D:/data/sellers

No model is trained from this yet: the corpus is kept so the material is there
when there is one.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def export(storage_root: Path, out: Path, seller_id: str | None = None) -> list[dict]:
    """Write the dataset to `out`; returns the manifest rows."""
    corpus = storage_root / "training" / "sellers"
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    if not corpus.exists():
        return rows
    for seller in sorted(p for p in corpus.iterdir() if p.is_dir()):
        if seller_id and seller.name != seller_id:
            continue
        products = seller / "products"
        if not products.exists():
            continue
        for product in sorted(p for p in products.iterdir() if p.is_dir()):
            meta_path = product / "meta.json"
            if not meta_path.exists():
                continue  # an unfinished record
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            dest = out / seller.name / product.name
            dest.mkdir(parents=True, exist_ok=True)
            image = product / "image.jpg"
            if image.exists():
                shutil.copyfile(image, dest / "image.jpg")
            revisions = product / "revisions"
            if revisions.exists():
                (dest / "revisions").mkdir(exist_ok=True)
                for r in sorted(revisions.glob("*.jpg")):
                    shutil.copyfile(r, dest / "revisions" / r.name)
            shutil.copyfile(meta_path, dest / "meta.json")
            row = {**meta, "seller_id": seller.name, "sample": f"{seller.name}/{product.name}",
                   "revisions": len(list((dest / "revisions").glob("*.jpg")))
                   if (dest / "revisions").exists() else 0}
            (dest / "meta.json").write_text(json.dumps(row, indent=1), encoding="utf-8")
            rows.append(row)
        edits = seller / "edits.jsonl"
        if edits.exists():
            shutil.copyfile(edits, out / seller.name / "edits.jsonl")

    with open(out / "manifest.jsonl", "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    return rows


def main() -> None:
    default_storage = Path(os.environ.get("MARBLE_STORAGE", BACKEND / "storage"))
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--storage", type=Path, default=default_storage, help="the server's storage folder")
    ap.add_argument("--out", type=Path, help="output folder (default <storage>/datasets/sellers-<time>)")
    ap.add_argument("--seller", help="only this seller")
    a = ap.parse_args()
    out = a.out or a.storage / "datasets" / f"sellers-{time.strftime('%Y%m%d-%H%M%S')}"
    rows = export(a.storage, out, a.seller)
    sellers = sorted({r["seller_id"] for r in rows})
    print(f"{len(rows)} product(s) from {len(sellers)} seller(s) -> {out}")
    for s in sellers:
        n = sum(1 for r in rows if r["seller_id"] == s)
        print(f"  {s}: {n} product(s)")


if __name__ == "__main__":
    main()
