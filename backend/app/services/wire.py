"""How a job and its answer travel between the app and a GPU worker: one zip, with a
`meta.json` and the files. A zip is read in memory and never unpacked to the disk:
what a name in it may become is the reader's to decide.
"""
from __future__ import annotations

import io
import json
import zipfile

import numpy as np

# Changes when the two sides no longer understand each other: a worker of another
# version is told to update (`api/workers.py`).
VERSION = 1
# A room's points, lighting map and scan are under 10 MB.
MAX_BYTES = 200_000_000
META = "meta.json"


def pack(meta: dict, files: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        z.writestr(META, json.dumps(meta))
        for name, data in (files or {}).items():
            # what is compressed already is sent as it is
            how = zipfile.ZIP_STORED if name.endswith((".jpg", ".png", ".npz")) else None
            z.writestr(name, data, compress_type=how)
    return buf.getvalue()


def unpack(data: bytes) -> tuple[dict, dict[str, bytes]]:
    """(meta, files); ValueError for anything that is not a package of ours."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_BYTES:
                raise ValueError("the package is too large")
            files = {i.filename: z.read(i) for i in z.infolist()}
        meta = json.loads(files.pop(META))
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as e:
        raise ValueError(f"not a package: {e}") from e
    if not isinstance(meta, dict):
        raise ValueError("not a package: its meta is no object")
    return meta, files


def pack_bits(mask: np.ndarray) -> bytes:
    """A bool array, eight to the byte."""
    return np.packbits(np.asarray(mask, bool)).tobytes()


def unpack_bits(data: bytes, shape: list[int]) -> np.ndarray:
    n = int(np.prod(shape))
    if n < 0 or len(data) != (n + 7) // 8:
        raise ValueError("the mask is not of the size it says")
    return np.unpackbits(np.frombuffer(data, np.uint8), count=n).astype(bool).reshape(shape)
