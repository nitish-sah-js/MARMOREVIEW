"""Copy what cannot be made again to another place: the database and the files.

    cd backend
    .venv/Scripts/python scripts/backup.py                 (to MARBLE_BACKUP_DIR)
    .venv/Scripts/python scripts/backup.py --to E:/marble-backup

In that folder: `database/marble-<date>-<time>.dump`, one a run, the newest 14 kept; and
`files/`, the photos, scans and training logs as they are now (a file deleted here stays
there). The renders and the depth points are not copied: the app makes them again.
The folder should be on another disk, or one a cloud service copies: a backup on the
disk it protects goes with it.

To bring a database back, into an empty one:
    pg_restore --no-owner -d <database> marble-<date>-<time>.dump
and copy `files/` over `backend/storage/`.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app import models, storage  # noqa: E402

KEEP = 14
# Made again from a room's photo, or a developer's own measurements.
NOT_COPIED = {"renders", "geometry", "bench", "diag"}


def tool(name: str) -> str:
    """Postgres' own command: from MARBLE_PG_BIN, the PATH, or where Windows installs it."""
    here = os.environ.get("MARBLE_PG_BIN", "").strip()
    found = shutil.which(name, path=here) if here else shutil.which(name)
    if found:
        return found
    installed = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL"
    versions = [p for p in installed.glob(f"*/bin/{name}.exe") if p.parts[-3].isdigit()]
    if not versions:
        raise RuntimeError(f"{name} was not found: name Postgres' bin folder in MARBLE_PG_BIN")
    return str(max(versions, key=lambda p: int(p.parts[-3])))


def _run(cmd: list[str], env: dict[str, str]) -> None:
    done = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"{Path(cmd[0]).stem}: {(done.stderr or '').strip()}")


def dump_database(folder: Path) -> Path:
    """A dump of the app's database in `folder`. It gets its name only once it is whole
    and can be read back."""
    url = models.database_url()
    # The password goes through the environment: a command line is seen by every program.
    env = {**os.environ, "PGHOST": url.host or "localhost", "PGPORT": str(url.port or 5432),
           "PGUSER": url.username or "", "PGPASSWORD": url.password or "", "PGDATABASE": url.database or "",
           "PGCONNECT_TIMEOUT": "15"}
    folder.mkdir(parents=True, exist_ok=True)
    whole = folder / f"marble-{datetime.now():%Y%m%d-%H%M%S}.dump"
    part = whole.with_suffix(".part")
    try:
        _run([tool("pg_dump"), "--no-password", "--format=custom", "-f", str(part)], env)
        _run([tool("pg_restore"), "--list", str(part)], env)
        os.replace(part, whole)
    finally:
        part.unlink(missing_ok=True)
    return whole


def prune(folder: Path, keep: int) -> None:
    """Remove the oldest dumps (their names sort by date)."""
    for old in sorted(folder.glob("marble-*.dump"), reverse=True)[keep:]:
        old.unlink()


def copy_files(to: Path) -> int:
    """Copy what is new or changed under the storage folder; returns how many files."""
    root = storage.root()
    copied = 0
    for kind in sorted(p for p in root.iterdir() if p.is_dir() and p.name not in NOT_COPIED):
        for src in kind.rglob("*"):
            if src.name.endswith(".tmp") or not src.is_file():
                continue
            dst = to / "files" / src.relative_to(root)
            try:
                now = src.stat()
                if dst.exists():
                    then = dst.stat()
                    if (then.st_size, then.st_mtime_ns) == (now.st_size, now.st_mtime_ns):
                        continue
                    # a USB disk's FAT keeps a time to 2 s only: the bytes say
                    if then.st_size == now.st_size and src.read_bytes() == dst.read_bytes():
                        continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                part = dst.with_name(dst.name + ".part")
                shutil.copy2(src, part)
                os.replace(part, dst)
            except FileNotFoundError:
                if src.exists():
                    raise
                continue  # deleted while the backup ran
            copied += 1
    return copied


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--to", default=os.environ.get("MARBLE_BACKUP_DIR", ""), help="the folder (default: MARBLE_BACKUP_DIR)")
    ap.add_argument("--keep", type=int, default=KEEP, help=f"how many dumps to keep (default {KEEP})")
    args = ap.parse_args(argv)
    if not args.to.strip():
        print("Name the backup's folder: MARBLE_BACKUP_DIR in .env.local, or --to.", file=sys.stderr)
        return 2
    to = Path(args.to).resolve()
    if to.is_relative_to(storage.root().resolve()):
        print("MARBLE_BACKUP_DIR is inside the app's own files: name a folder somewhere else.", file=sys.stderr)
        return 2

    failed = False
    print(f"{datetime.now():%Y-%m-%d %H:%M} backup to {to}")
    # The rows first: every file they name is then on the disk already when the files are copied.
    try:
        dump = dump_database(to / "database")
        prune(to / "database", max(1, args.keep))
        print(f"database: {dump.name}, {dump.stat().st_size / 1e6:.2f} MB")
    except Exception as e:
        failed = True
        print(f"FAILED, the database was not copied: {e}", file=sys.stderr)
    try:
        print(f"files: {copy_files(to)} new or changed")
    except Exception as e:
        failed = True
        print(f"FAILED, not every file was copied: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
