"""The people in the tests: a seller, another seller, the admin.

Each one is a client of its own, so each has its own cookies (and so its own
session): that is what makes the isolation tests mean something.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

PASSWORD = "a long enough password"


def _client(app) -> TestClient:
    return TestClient(app)


def signup(app, email: str = "seller@example.com", password: str = PASSWORD,
           role: str = "seller", **extra) -> TestClient:
    """A signed-in client of its own."""
    from app import auth, models, storage
    from app.models import User

    with models.session() as s:
        user = User(id=storage.new_id(), email=email,
                    password_hash=auth.hash_password(password), role=role,
                    display_name=extra.get("display_name", email), shop_name=extra.get("shop_name", ""),
                    is_active=True)
        s.add(user)
        s.commit()
    c = _client(app)
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


def seller(app, email: str = "seller@example.com", **extra) -> TestClient:
    """A seller: their own catalogue, nobody else's."""
    return signup(app, email, role="seller", **extra)


def admin(app, email: str = "admin@example.com") -> TestClient:
    """The admin: every seller's catalogue, and their own."""
    return signup(app, email, role="admin")


def anonymous(app) -> TestClient:
    """A visitor: nobody is signed in."""
    return _client(app)


def product(client, **extra) -> dict:
    """A product of the caller's own catalogue."""
    import cv2

    from . import synthetic as syn

    data = {"name": "Statuario", "width_mm": "600", "height_mm": "600", **extra}
    r = client.post("/api/marbles",
                    files={"image": ("m.jpg", cv2.imencode(".jpg", syn.make_marble())[1].tobytes(),
                                     "image/jpeg")},
                    data=data)
    assert r.status_code == 200, r.text
    return r.json()


def tile(client, **extra) -> dict:
    """A tile in the caller's own library."""
    import cv2

    from . import synthetic as syn

    data = {"name": "Slab", "width_mm": "1200", "height_mm": "600", **extra}
    r = client.post("/api/seller/tiles",
                    files={"image": ("m.jpg", cv2.imencode(".jpg", syn.make_marble())[1].tobytes(),
                                     "image/jpeg")},
                    data=data)
    assert r.status_code == 200, r.text
    return r.json()
