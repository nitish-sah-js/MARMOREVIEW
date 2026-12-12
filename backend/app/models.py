from __future__ import annotations

import threading
from datetime import datetime, timezone

from sqlmodel import Field, Session, SQLModel, create_engine

from . import storage


class Marble(SQLModel, table=True):
    id: str = Field(primary_key=True)
    name: str
    width_mm: float
    height_mm: float
    finish: str = "polished"  # polished | honed | matte
    image: str  # file name under storage/marbles
    surfaces: str = "floor,wall,countertop"  # comma list of allowed surfaces
    source: str = "shop"  # seller | customer (shop = the rows from before the sellers)
    session_id: str | None = None  # owner session of a customer upload
    # The seller the product belongs to (None: a customer's upload, or a row from
    # before the sellers existed - those belong to the admin).
    owner_id: str | None = Field(default=None, index=True)
    # The slab's edge (countertops only): how thick it is, how far it reaches over
    # its base, and how its corner is finished.
    thickness_mm: float = 20.0
    overhang_mm: float = 20.0
    edge_profile: str = "square"  # products.EDGE_PROFILES: square, eased, bevel, half_bullnose, full_bullnose
    # The photo's own resolution in pixels per millimetre: too low and the tile
    # cannot show its pattern (the shop is told when it is added).
    source_px_per_mm: float | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SavedTile(SQLModel, table=True):
    """A tile the shop keeps for itself: its photo and its details, ready to be
    published to the catalogue later (the customers never see this list)."""

    id: str = Field(primary_key=True)
    name: str
    width_mm: float
    height_mm: float
    finish: str = "polished"  # polished | honed | matte
    image: str  # file name under storage/tiles
    surfaces: str = "floor,wall,countertop"  # comma list of the surfaces it is for
    thickness_mm: float = 20.0
    overhang_mm: float = 20.0
    edge_profile: str = "square"  # products.EDGE_PROFILES: square, eased, bevel, half_bullnose, full_bullnose
    # The seller the tile belongs to (None: a row from before the sellers existed).
    owner_id: str | None = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Event(SQLModel, table=True):
    """What the shop changed: a line of its history (a photo it saved, edited,
    published or forgot). The shop page shows it; the customers never see it."""

    id: str = Field(primary_key=True)
    at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    kind: str  # tile_saved | tile_edited | tile_photo | tile_published | tile_forgotten
    what: str  # what happened, in words
    tile_id: str | None = None
    image_url: str | None = None  # the photo it was about (None: it is gone)
    details: str = "{}"  # JSON
    # The seller the entry belongs to (None: a row from before the sellers existed).
    owner_id: str | None = Field(default=None, index=True)


class Room(SQLModel, table=True):
    id: str = Field(primary_key=True)
    image: str  # file name under storage/rooms
    width: int
    height: int
    focal_px: float
    focal_source: str = "default"  # exif | moge | vanishing | default
    # The focal the photo's EXIF claims (None: the photo carried none). Kept so
    # the estimate the geometry model made can be compared with the real one.
    focal_exif_px: float | None = None
    # Whether the browser sent the photo's head (where its EXIF block is).
    exif_head_received: bool = False
    # The room's scale: real millimetres per millimetre of the depth model. 1 until the
    # customer measures something in the room ("Width of yellow area" in Fix a surface);
    # then every surface of the room is drawn with it (`pipeline/roomscale.py`). The
    # depth points, the scan's planes and a slab's seam geometry stay in the model's own
    # millimetres - the scale is applied where the room is drawn, nowhere else.
    scale: float = 1.0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class User(SQLModel, table=True):
    """A person who can sign in.

    A seller has their own catalogue and their own library; nobody else sees
    them. The admin sees every seller's, and owns the rows that existed before
    the sellers did.
    """

    id: str = Field(primary_key=True)
    email: str = Field(index=True, unique=True)  # lowercased
    password_hash: str  # PBKDF2, never the password itself
    role: str = "seller"  # seller | admin
    display_name: str = ""
    shop_name: str = ""
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_login_at: datetime | None = None


class AuthSession(SQLModel, table=True):
    """A signed-in session.

    Only the hash of the token is kept, so a copy of the database gives no
    usable session. `kind` is "user" for a signed-in person and "customer" for
    the anonymous session a customer's own tiles belong to.
    """

    id: str = Field(primary_key=True)
    token_hash: str = Field(index=True, unique=True)
    user_id: str | None = Field(default=None, index=True)
    kind: str = "user"  # user | customer
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime
    revoked: bool = False
    user_agent: str = ""


class RoomShare(SQLModel, table=True):
    """A room a seller shows a customer: the share link's token, the room and the
    products laid on it (`app/api/share.py`).

    Only the hash of the token is kept, like a session's, so a copy of the database
    gives no usable link. Whoever holds the token may see those products on that
    room, and nothing else (`auth.can_see_marble`).
    """

    id: str = Field(primary_key=True)
    token_hash: str = Field(index=True, unique=True)
    room_id: str = Field(index=True)
    marble_ids: str  # comma list of the products it shows
    owner_id: str = Field(index=True)  # who made it (a seller, or the admin)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AppSetting(SQLModel, table=True):
    """A setting the app keeps in the database (the admin who owns the rows
    that existed before the sellers did)."""

    key: str = Field(primary_key=True)
    value: str


_engine = None
_engine_lock = threading.Lock()


def engine():
    """The database engine (created once). The lock matters: two requests at the
    same time (the shop page loads the catalogue and the tile library at once)
    would otherwise create the tables twice."""
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                eng = create_engine(
                    f"sqlite:///{storage.root() / 'marble.db'}", connect_args={"check_same_thread": False}
                )
                SQLModel.metadata.create_all(eng)
                _migrate(eng)
                _engine = eng
    return _engine


def session() -> Session:
    return Session(engine())


def _migrate(eng) -> None:
    """Add columns introduced after a database was created (SQLite has no auto-migration)."""
    with eng.begin() as c:
        cols = {row[1] for row in c.exec_driver_sql("PRAGMA table_info(room)")}
        if "focal_source" not in cols:
            c.exec_driver_sql("ALTER TABLE room ADD COLUMN focal_source VARCHAR NOT NULL DEFAULT 'default'")
        if "focal_exif_px" not in cols:
            c.exec_driver_sql("ALTER TABLE room ADD COLUMN focal_exif_px FLOAT")
        if "exif_head_received" not in cols:
            c.exec_driver_sql("ALTER TABLE room ADD COLUMN exif_head_received BOOLEAN NOT NULL DEFAULT 0")
        if "scale" not in cols:
            c.exec_driver_sql("ALTER TABLE room ADD COLUMN scale FLOAT NOT NULL DEFAULT 1")

        mcols = {row[1] for row in c.exec_driver_sql("PRAGMA table_info(marble)")}
        if "surfaces" not in mcols:
            c.exec_driver_sql(
                "ALTER TABLE marble ADD COLUMN surfaces VARCHAR NOT NULL DEFAULT 'floor,wall,countertop'")
        if "source" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN source VARCHAR NOT NULL DEFAULT 'shop'")
        if "session_id" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN session_id VARCHAR")
        if "thickness_mm" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN thickness_mm FLOAT NOT NULL DEFAULT 20")
        if "overhang_mm" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN overhang_mm FLOAT NOT NULL DEFAULT 20")
        if "edge_profile" not in mcols:
            # Legacy rows keep the profile they were created with; new products
            # default to square through the model and the API.
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN edge_profile VARCHAR NOT NULL DEFAULT 'eased'")
        if "source_px_per_mm" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN source_px_per_mm FLOAT")
        if "owner_id" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN owner_id VARCHAR")

        # the shop's own tile library has the columns of a product too (a slab can
        # be published in another size, with another edge)
        tcols = {row[1] for row in c.exec_driver_sql("PRAGMA table_info(savedtile)")}
        if tcols:  # the table only exists in the databases that have it
            if "thickness_mm" not in tcols:
                c.exec_driver_sql("ALTER TABLE savedtile ADD COLUMN thickness_mm FLOAT NOT NULL DEFAULT 20")
            if "overhang_mm" not in tcols:
                c.exec_driver_sql("ALTER TABLE savedtile ADD COLUMN overhang_mm FLOAT NOT NULL DEFAULT 20")
            if "edge_profile" not in tcols:
                c.exec_driver_sql("ALTER TABLE savedtile ADD COLUMN edge_profile VARCHAR NOT NULL DEFAULT 'eased'")
            if "owner_id" not in tcols:
                c.exec_driver_sql("ALTER TABLE savedtile ADD COLUMN owner_id VARCHAR")

        ecols = {row[1] for row in c.exec_driver_sql("PRAGMA table_info(event)")}
        if "owner_id" not in ecols:
            c.exec_driver_sql("ALTER TABLE event ADD COLUMN owner_id VARCHAR")

    # The rows that existed before the sellers did belong to the admin.
    admin_id = _setting(eng, "admin_owner_id")
    if admin_id:
        assign_legacy_owner(eng, admin_id)


def _setting(eng, key: str) -> str | None:
    """A setting from the database (None: not set)."""
    with eng.connect() as c:
        row = c.exec_driver_sql("SELECT value FROM appsetting WHERE key = ?", (key,)).first()
    return row[0] if row else None


def set_setting(eng, key: str, value: str) -> None:
    """Write a setting."""
    with eng.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO appsetting (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def assign_legacy_owner(eng, admin_id: str) -> int:
    """Give the rows that have no owner to the admin.

    The products, tiles and events the shop made before the sellers existed
    belong to the admin; nobody else sees them. Idempotent: rows that already
    have an owner are left alone.
    """
    n = 0
    with eng.begin() as c:
        for table in ("marble", "savedtile", "event"):
            res = c.exec_driver_sql(
                f"UPDATE {table} SET owner_id = ? WHERE owner_id IS NULL", (admin_id,))
            n += max(0, res.rowcount or 0)
    return n
