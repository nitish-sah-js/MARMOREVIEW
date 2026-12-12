"""The admin account: the script that makes one, and the rows it takes over."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _run(args, storage: Path, settings: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["MARBLE_STORAGE"] = str(storage)
    env["MARBLE_PBKDF2_ROUNDS"] = "10000"
    env["PYTHONPATH"] = str(BACKEND)
    # The repository's own .env.local (which this process has already read)
    # must not decide what the test does.
    for name in ("MARBLE_ADMIN_EMAIL", "MARBLE_ADMIN_PASSWORD"):
        env.pop(name, None)
    if settings is not None:
        env["MARBLE_ENV_FILE"] = str(settings)
    else:
        empty = storage.parent / "empty.env"
        empty.write_text("", encoding="utf-8")
        env["MARBLE_ENV_FILE"] = str(empty)
    return subprocess.run([sys.executable, str(BACKEND / "scripts" / "create_admin.py"), *args],
                          capture_output=True, text=True, env=env, cwd=str(BACKEND), timeout=120)


def test_the_script_makes_the_admin_and_takes_the_legacy_rows(tmp_path):
    import sqlite3

    # a database from before the sellers existed: a product with no owner
    db = tmp_path / "marble.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE marble (id VARCHAR PRIMARY KEY, name VARCHAR, width_mm FLOAT, "
                "height_mm FLOAT, finish VARCHAR, image VARCHAR, created_at DATETIME)")
    con.execute("INSERT INTO marble VALUES ('old', 'Old slab', 600, 300, 'polished', 'old.jpg', '2026-01-01')")
    con.commit()
    con.close()

    r = _run(["--email", "admin@example.com", "--password", "a long enough password"], tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "created the admin" in r.stdout

    con = sqlite3.connect(db)
    owner = con.execute("SELECT owner_id FROM marble WHERE id = 'old'").fetchone()[0]
    con.close()
    assert owner, "the legacy row has no owner"

    # the account is there, and it can sign in
    r = _run(["--email", "admin@example.com"], tmp_path)
    assert r.returncode == 2
    assert "give the password" in r.stdout
    r = _run(["--email", "admin@example.com", "--password", "a long enough password"], tmp_path)
    assert r.returncode == 1
    assert "already an account" in r.stdout
    r = _run(["--email", "admin@example.com", "--force", "--password", "another long password"], tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "updated the admin" in r.stdout


def test_the_settings_file_can_hold_the_credentials(tmp_path):
    """The repository's `.env.local` can hold the email and the password."""
    settings = tmp_path / "settings.env"
    settings.write_text("MARBLE_ADMIN_EMAIL=admin@example.com\n"
                        "MARBLE_ADMIN_PASSWORD=a long enough password\n",
                        encoding="utf-8")
    r = _run([], tmp_path, settings=settings)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "created the admin admin@example.com" in r.stdout


def test_the_admin_can_sign_in(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import models, storage

    monkeypatch.setattr(storage, "ROOT", tmp_path)
    monkeypatch.setattr(models, "_engine", None)
    assert _run(["--email", "admin@example.com", "--password", "a long enough password"],
                tmp_path).returncode == 0

    from app.main import app

    client = TestClient(app)
    r = client.post("/api/auth/login", json={"email": "admin@example.com",
                                             "password": "a long enough password"})
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "admin"
    # and the admin's views answer
    assert client.get("/api/admin/sellers").status_code == 200
    assert client.get("/api/admin/marbles").status_code == 200
