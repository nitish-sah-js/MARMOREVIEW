"""Audit the isolation: walk the API as one seller with another seller's ids.

The point is to find the places where a seller could see somebody else's
catalogue, their photos or their rooms - the holes are not obvious from reading
the code, and a new endpoint may forget the check.

    cd backend
    .venv/Scripts/python scripts/audit_isolation.py --base http://127.0.0.1:8000

The script signs two sellers up, gives the first one a product and a room, and
then tries every id-sensitive endpoint as the second one, as an anonymous visitor
and as the admin. Anything that answers with 200 (or 403) where it
should answer 404 (or 401) is reported.

With --run it starts its own server on a spare port with a temporary storage and
a schema of its own in the database (`MARBLE_DATABASE_URL`), dropped at the end: it
needs no server running, and its sellers never meet the real ones.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def request(base: str, method: str, path: str, body=None, headers=None, cookies=None):
    """One request; returns (status, body, cookies)."""
    url = base + path
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    if cookies:
        req.add_header("Cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()))
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            set_cookie = r.headers.get_all("Set-Cookie") or []
            return r.status, _json(raw), _cookies(set_cookie)
    except urllib.error.HTTPError as e:
        raw = e.read()
        set_cookie = e.headers.get_all("Set-Cookie") or []
        return e.code, _json(raw), _cookies(set_cookie)


def _json(raw: bytes):
    try:
        return json.loads(raw)
    except ValueError:
        return raw[:200]


def _cookies(set_cookie_headers) -> dict:
    out = {}
    for header in set_cookie_headers:
        first = header.split(";")[0]
        if "=" in first:
            k, v = first.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def merge(a: dict, b: dict) -> dict:
    out = dict(a)
    out.update(b)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="http://127.0.0.1:8000", help="the running server")
    ap.add_argument("--run", action="store_true", help="start a server of our own and audit that")
    args = ap.parse_args()

    if not args.run:
        return audit(args.base)

    import subprocess

    sys.path.insert(0, str(BACKEND))
    from sqlalchemy import create_engine

    from app import models  # (the app's settings file is read here)

    try:
        database = create_engine(models.database_url(), isolation_level="AUTOCOMMIT")
    except RuntimeError as e:
        print(e)
        return 2
    schema = f"audit_{os.getpid()}"
    with database.connect() as c:
        c.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    server = None
    try:
        port = 8099
        env = dict(os.environ)
        env["MARBLE_STORAGE"] = tempfile.mkdtemp(prefix="marble-audit-")
        env["MARBLE_DATABASE_URL"] = models.in_schema(os.environ["MARBLE_DATABASE_URL"], schema)
        env["MARBLE_PBKDF2_ROUNDS"] = "10000"
        env["PYTHONPATH"] = str(BACKEND)
        # an admin account, so the admin's view is checked too
        admin_password = "a long enough password"
        subprocess.run(
            [sys.executable, str(BACKEND / "scripts" / "create_admin.py"),
             "--email", "audit-admin@example.com", "--password", admin_password],
            cwd=str(BACKEND), env=env, capture_output=True, text=True)
        os.environ["MARBLE_AUDIT_ADMIN"] = "audit-admin@example.com"
        os.environ["MARBLE_AUDIT_ADMIN_PASSWORD"] = admin_password
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
            cwd=str(BACKEND), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
        for _ in range(60):
            try:
                if request(base, "GET", "/api/health")[0] == 200:
                    break
            except Exception:
                time.sleep(0.5)
        else:
            print("the server did not start")
            return 2
        return audit(base)
    finally:
        if server is not None:
            server.terminate()
            server.wait(timeout=10)
        with database.connect() as c:
            c.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        database.dispose()


def audit(base: str) -> int:
    stamp = str(int(time.time()))
    a_email, b_email = f"audit-a-{stamp}@example.com", f"audit-b-{stamp}@example.com"
    password = "a long enough password"

    status, _, a_cookies = request(base, "POST", "/api/auth/signup",
                                   {"email": a_email, "password": password})
    if status != 200:
        print("could not sign the first seller up:", status)
        return 2
    status, _, b_cookies = request(base, "POST", "/api/auth/signup",
                                   {"email": b_email, "password": password})
    if status != 200:
        print("could not sign the second seller up:", status)
        return 2

    # the first seller gets a product and a room
    product = _upload(base, a_cookies, "/api/marbles", {
        "name": "Audit slab", "width_mm": "600", "height_mm": "600"}, _png())
    room = _upload(base, a_cookies, "/api/rooms", {}, _png(size=(240, 320)))
    if not product or not room:
        print("could not upload the seller's product and room")
        return 2

    pid, rid = product["id"], room["id"]
    photo, room_photo = product["image_url"], room["image_url"]

    checks = [
        ("GET", "/api/marbles", None, 200),          # the seller's own list: empty
        ("GET", f"/api/marbles/{pid}", None, 404),    # the other seller's product
        ("PUT", f"/api/marbles/{pid}", {"name": "mine"}, 404),
        ("DELETE", f"/api/marbles/{pid}", None, 404),
        ("GET", photo, None, 404),                    # the photo itself
        ("GET", f"/api/rooms/{rid}", None, 404),      # the other seller's room
        ("GET", f"/api/rooms/{rid}/scan", None, 404),
        ("DELETE", f"/api/rooms/{rid}/scan/surfaces/floor", None, 404),
        ("GET", room_photo, None, 404),               # and its photo
    ]
    problems = []
    for method, path, body, want in checks:
        status, _, _ = request(base, method, path, body, cookies=b_cookies)
        if status != want:
            problems.append(f"seller B: {method} {path} -> {status} (expected {want})")

    # a visitor who is not signed in
    for method, path, body, want in [
        ("GET", "/api/marbles", None, 401),
        ("GET", f"/api/marbles/{pid}", None, 401),
        ("GET", photo, None, 404),
        ("GET", f"/api/rooms/{rid}", None, 401),
        ("GET", room_photo, None, 404),
        ("GET", "/api/admin/marbles", None, 401),
    ]:
        status, _, _ = request(base, method, path, body)
        if status != want:
            problems.append(f"visitor: {method} {path} -> {status} (expected {want})")

    # the admin sees everything
    status, body, admin_cookies = request(base, "POST", "/api/auth/login",
                                          {"email": os.environ.get("MARBLE_AUDIT_ADMIN", ""),
                                           "password": os.environ.get("MARBLE_AUDIT_ADMIN_PASSWORD", "")})
    if status == 200:
        for method, path, body, want in [
            ("GET", f"/api/marbles/{pid}", None, 200),
            ("GET", photo, None, 200),
            ("GET", f"/api/rooms/{rid}", None, 200),
            ("GET", room_photo, None, 200),
            ("GET", "/api/admin/marbles", None, 200),
        ]:
            status, _, _ = request(base, method, path, body, cookies=admin_cookies)
            if status != want:
                problems.append(f"admin: {method} {path} -> {status} (expected {want})")
    else:
        print("(no admin account to check the admin's view: set MARBLE_AUDIT_ADMIN)")

    if problems:
        print(f"{len(problems)} problem(s):")
        for p in problems:
            print("  " + p)
        return 1
    print("the isolation holds: no seller sees another seller's catalogue, photos or rooms")
    return 0


def _png(size: tuple[int, int] = (60, 90)) -> bytes:
    import cv2
    import numpy as np

    return cv2.imencode(".png", np.full((*size, 3), 210, np.uint8))[1].tobytes()


def _upload(base: str, cookies: dict, path: str, fields: dict, png: bytes):
    """A multipart upload; returns the answer as a dict (None: it failed)."""
    boundary = "----auditboundary"
    body = b""
    for key, value in fields.items():
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"m.png\"\r\n"
             "Content-Type: image/png\r\n\r\n").encode() + png + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(base + path, data=body, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    for k, v in cookies.items():
        req.add_header("Cookie", f"{k}={v}")
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        print("upload failed:", e.code, e.read()[:200])
        return None


if __name__ == "__main__":
    raise SystemExit(main())
