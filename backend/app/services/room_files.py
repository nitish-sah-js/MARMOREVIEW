"""A room's files in the bucket.

A room is worked on from this machine's disk: the scan and the render read paths.
With a bucket set (`storage.bucket`), what must outlive this disk is copied there
after every change, in the background, and fetched back when this machine does not
hold the room (a new server, a wiped disk).

Kept: the room's photo, its scan, its fine-tuning log and its last finished picture.
Not kept: the lighting map and the depth points, megabytes each and made again from
the photo (`scanning.remake`) - but a preset keeps them, so that starting from it
needs no model; the editor's masks and the earlier renders, which are working files.
Without a bucket nothing here does anything.
"""
from __future__ import annotations

import json
import logging
import queue
import threading

from .. import storage
from ..models import Room, session
from ..pipeline import scan

log = logging.getLogger("marble.room_files")

# The folders that hold a room's own files, each under `<kind>/<room id>/`.
FOLDERS = ("scans", "training")
# Made again from the photo, so not kept: the lighting map and the note of its model.
REMADE = ("shading.npy", "shading.json")

_pending: queue.Queue[str] = queue.Queue()
_queued: set[str] = set()
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()


def _files(room: Room) -> list[tuple[str, str]]:
    """(kind, name) of every file of the room this machine holds that is kept."""
    root = storage.root()
    whole = room.preset != "none"  # a preset keeps what is made again for any other room
    out = [("rooms", room.image), ("renders", room.last_render or ""), ("geometry", f"{room.id}.npz" if whole else "")]
    out = [(kind, name) for kind, name in out if name and (root / kind / name).is_file()]
    for kind in FOLDERS:
        folder = root / kind / room.id
        if folder.is_dir():
            out += [(kind, f"{room.id}/{p.relative_to(folder).as_posix()}") for p in sorted(folder.rglob("*"))
                    if p.is_file() and (whole or p.name not in REMADE) and not p.name.endswith(".tmp")]
    return out


def _stamp(kind: str, name: str) -> list[int]:
    """What says a file is unchanged: its size and when it was written."""
    st = storage.path(kind, name).stat()
    return [st.st_size, st.st_mtime_ns]


def _sent(room: Room) -> dict[str, list[int]]:
    """What the bucket already has of this room, as of this machine's last push or pull."""
    p = storage.path("sync", f"{room.id}.json")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember(room: Room, sent: dict[str, list[int]]) -> None:
    storage.put_bytes("sync", f"{room.id}.json", json.dumps(sent).encode("utf-8"))


def push(room: Room) -> int:
    """Copy to the bucket what changed of the room since the last push, and remove
    from it what is gone here; returns how many files were sent."""
    remote = storage.bucket()
    if remote is None:
        return 0
    with scan.room_lock(room.id):  # the scan is not half written while it is read
        sent = _sent(room)
        here = {f"{kind}/{name}": (kind, name) for kind, name in _files(room)}
        changed = {}
        for key, (kind, name) in here.items():
            stamp = _stamp(kind, name)
            if sent.get(key) != stamp:
                changed[key] = (kind, name, storage.path(kind, name).read_bytes(), stamp)
    for key, (kind, name, data, stamp) in changed.items():  # the network: outside the lock
        remote.put(kind, name, data)
        sent[key] = stamp
    for key in [k for k in sent if k not in here]:
        kind, name = key.split("/", 1)
        remote.delete(kind, name)
        del sent[key]
    _remember(room, sent)
    return len(changed)


def pull(room: Room) -> int:
    """Fetch from the bucket what this machine does not hold of the room; returns how
    many files came. The scan's own record (`scan.json`) comes last, as it is written."""
    remote = storage.bucket()
    if remote is None:
        return 0
    wanted = [("rooms", room.image), ("geometry", f"{room.id}.npz")]
    wanted += [("renders", room.last_render)] if room.last_render else []
    wanted += [(kind, name) for kind in FOLDERS for name in remote.names(kind, f"{room.id}/")]
    wanted.sort(key=lambda f: f[1].endswith("/scan.json"))
    got = 0
    with scan.room_lock(room.id):
        sent = _sent(room)
        for kind, name in wanted:
            if storage.path(kind, name).exists():
                continue
            try:
                storage.put_bytes(kind, name, remote.get(kind, name))
            except FileNotFoundError:
                continue
            sent[f"{kind}/{name}"] = _stamp(kind, name)  # it came from there: not sent back
            got += 1
        _remember(room, sent)
    return got


def ensure_local(room: Room) -> bool:
    """Make sure this machine holds the room; True when its files had to be fetched."""
    if storage.bucket() is None or storage.path("rooms", room.image).exists():
        return False
    got = pull(room)
    log.info("room %s was not on this machine: %d file(s) fetched from the bucket", room.id, got)
    return got > 0


def forget(room: Room) -> None:
    """Take the room's files out of the bucket (the room was deleted)."""
    remote = storage.bucket()
    if remote is None:
        return
    remote.delete("rooms", room.image)
    remote.delete("geometry", f"{room.id}.npz")
    for name in remote.names("renders", f"{room.id}/"):
        remote.delete("renders", name)
    for kind in FOLDERS:
        for name in remote.names(kind, f"{room.id}/"):
            remote.delete(kind, name)
    storage.delete_file("sync", f"{room.id}.json")


def push_later(room_id: str) -> None:
    """Ask for the room to be pushed, without waiting for it: a request must not wait
    for the bucket. Asked twice before it ran, it runs once."""
    global _worker
    if storage.bucket() is None:
        return
    with _worker_lock:
        if room_id in _queued:
            return
        _queued.add(room_id)
        _pending.put(room_id)
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="room-files", daemon=True)
            _worker.start()


def _run() -> None:
    while True:
        room_id = _pending.get()
        with _worker_lock:
            _queued.discard(room_id)
        try:
            with session() as s:
                room = s.get(Room, room_id)
            if room is not None:
                push(room)
        except Exception:  # the next change pushes again: a failure here loses nothing
            log.exception("room %s could not be copied to the bucket", room_id)
        finally:
            _pending.task_done()


def wait() -> None:
    """Until every push asked for has run (the tests, a script that must not leave early)."""
    _pending.join()


def slim(room: Room) -> int:
    """Give an old room's large files back to the disk: its depth points, its lighting
    map, and every render but its last finished picture. They are megabytes a room and
    are made again from the photo when the room is opened (`scanning.remake`). A preset
    keeps everything. Returns the bytes freed."""
    if room.preset != "none":
        return 0
    root = storage.root()
    going = [root / "geometry" / f"{room.id}.npz"] + [root / "scans" / room.id / name for name in REMADE]
    last = (root / "renders" / room.last_render) if room.last_render else None
    going += [p for p in (root / "renders" / room.id).glob("*") if p != last]
    freed = 0
    with scan.room_lock(room.id):
        for p in going:
            if p.is_file():
                freed += p.stat().st_size
                p.unlink()
        with session() as s:
            row = s.get(Room, room.id)
            row.files = "slim"
            s.add(row)
            s.commit()
    return freed


def mark_full(room: Room) -> Room:
    """The room has its depth points again: it is not slim any more. (Without the
    models nothing was made: it stays slim, and the next opening tries again.)"""
    if room.files != "slim" or not storage.path("geometry", f"{room.id}.npz").exists():
        return room
    with session() as s:
        row = s.get(Room, room.id)
        row.files = "full"
        s.add(row)
        s.commit()
        s.refresh(row)
    return row
