"""The backup: a dump of the database that can be read back, and the files beside it."""
from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backup.py"
spec = importlib.util.spec_from_file_location("backup_script", SCRIPT)
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


@pytest.fixture()
def disk(tmp_path, monkeypatch):
    """The app's files, and an empty folder for the copies."""
    from app import storage

    monkeypatch.setattr(storage, "ROOT", tmp_path / "storage")
    for kind, name in (("marbles", "a.jpg"), ("rooms", "r.jpg"), ("scans", "r/scan.json"), ("training", "r/fixes/1.png"),
                       ("renders", "r/x.jpg"), ("geometry", "r.npz")):
        storage.put_bytes(kind, name, name.encode())
    monkeypatch.setenv("MARBLE_BACKUP_DIR", str(tmp_path / "copies"))
    return tmp_path


def _copied(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in (root / "files").rglob("*") if p.is_file()}


def test_a_backup_holds_the_database_and_the_files(disk, database):
    from app import models

    with models.session() as s:
        s.add(models.User(id="u1", email="kept@example.com", password_hash="x"))
        s.commit()
    assert backup.main([]) == 0

    copies = disk / "copies"
    (dump,) = (copies / "database").iterdir()
    text = subprocess.run([backup.tool("pg_restore"), "--data-only", "--table=user", "-f", "-", str(dump)],
                          capture_output=True, text=True, check=True).stdout
    assert "kept@example.com" in text
    # what is made again from the photo is not copied
    assert _copied(copies) == {"files/marbles/a.jpg", "files/rooms/r.jpg", "files/scans/r/scan.json",
                               "files/training/r/fixes/1.png"}


def test_only_what_changed_is_copied_and_nothing_is_taken_away(disk):
    from app import storage

    copies = disk / "copies"
    assert backup.copy_files(copies) == 4
    assert backup.copy_files(copies) == 0
    storage.put_bytes("scans", "r/scan.json", b"a later fix")
    storage.delete_file("marbles", "a.jpg")  # deleted by mistake: the copy is why there is a backup
    assert backup.copy_files(copies) == 1
    assert (copies / "files/scans/r/scan.json").read_bytes() == b"a later fix"
    assert (copies / "files/marbles/a.jpg").exists()


def test_the_newest_dumps_are_kept(tmp_path):
    for day in range(1, 18):
        (tmp_path / f"marble-202601{day:02d}-030000.dump").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("not ours")
    backup.prune(tmp_path, keep=14)
    left = sorted(p.name for p in tmp_path.glob("*.dump"))
    assert len(left) == 14 and left[0] == "marble-20260104-030000.dump"
    assert (tmp_path / "notes.txt").exists()


def test_a_dump_that_failed_leaves_the_good_ones(disk, monkeypatch, capsys):
    """A database that does not answer: the command says so, fails, and leaves no
    half-written dump that would push out a good one. The files are copied all the same."""
    monkeypatch.setenv("MARBLE_DATABASE_URL", "postgresql://u:a-secret-word@127.0.0.1:1/marble")
    good = disk / "copies" / "database" / "marble-20260101-030000.dump"
    good.parent.mkdir(parents=True)
    good.write_bytes(b"good")
    assert backup.main(["--keep", "1"]) == 1
    assert [p.name for p in good.parent.iterdir()] == [good.name]
    assert "files/marbles/a.jpg" in _copied(disk / "copies")
    out = capsys.readouterr()
    assert "FAILED" in out.err and "a-secret-word" not in out.err + out.out


def test_the_password_is_not_on_the_command_line(monkeypatch, tmp_path):
    seen = []

    def run(cmd, **kw):
        seen.append((cmd, kw["env"]))
        if "-f" in cmd:
            Path(cmd[cmd.index("-f") + 1]).write_bytes(b"dump")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setenv("MARBLE_DATABASE_URL", "postgresql://me:a%40secret@db.example:5433/marble")
    monkeypatch.setattr(backup, "tool", lambda name: name)
    monkeypatch.setattr(backup.subprocess, "run", run)
    backup.dump_database(tmp_path)
    cmd, env = seen[0]
    assert "secret" not in " ".join(cmd)
    assert (env["PGPASSWORD"], env["PGHOST"], env["PGPORT"], env["PGUSER"], env["PGDATABASE"]) == (
        "a@secret", "db.example", "5433", "me", "marble")


@pytest.mark.parametrize("where", ["", "storage/copies"])
def test_a_folder_that_is_no_backup_is_refused(disk, monkeypatch, capsys, where):
    """No folder named, or one inside the files themselves."""
    monkeypatch.setenv("MARBLE_BACKUP_DIR", str(disk / where) if where else "")
    assert backup.main([]) == 2
    assert "MARBLE_BACKUP_DIR" in capsys.readouterr().err
