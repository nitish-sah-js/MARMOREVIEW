"""The tables, and the database they live in.

The database is Postgres, named by `MARBLE_DATABASE_URL`. Its tables are made and
changed by the revisions in `backend/migrations` (Alembic): a change to a model
here needs a revision there, and `tests/test_database.py` says so when one is missing.
"""
from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import UniqueConstraint
from sqlalchemy.engine import URL, make_url
from sqlmodel import Field, Session, SQLModel, create_engine


class Marble(SQLModel, table=True):
    id: str = Field(primary_key=True)
    name: str
    width_mm: float
    height_mm: float
    finish: str = "polished"  # polished | honed | matte
    # What the seller says it is, to find it by: its colour (products.COLOURS, or "" for none) and the
    # collection it belongs to (free text, "" for none).
    colour: str = ""
    collection: str = ""
    image: str  # file name under storage/marbles
    surfaces: str = "floor,wall,countertop"  # comma list of allowed surfaces
    # The seller the product belongs to (or the admin).
    owner_id: str = Field(index=True, foreign_key="user.id")
    # The slab's edge (countertops only): how thick it is, how far it reaches over
    # its base, and how its corner is finished.
    thickness_mm: float = 20.0
    overhang_mm: float = 20.0
    edge_profile: str = "square"  # products.EDGE_PROFILES: square, eased, bevel, half_bullnose, full_bullnose
    # The photo's own resolution in pixels per millimetre: too low and the tile
    # cannot show its pattern (the shop is told when it is added).
    source_px_per_mm: float | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Room(SQLModel, table=True):
    id: str = Field(primary_key=True)
    # Who uploaded it: the room, its scan and what is drawn on it are theirs and the admin's.
    owner_id: str = Field(index=True, foreign_key="user.id")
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
    # A preset is a room kept to start from again: `seller` (its owner's own), or one of the
    # admin's demo rooms: `shared` (every seller has it) or `given` (the sellers in
    # `PresetGrant` have it). Picking one opens a copy of its own (`copied_from`), so a
    # preset never changes under the next person.
    preset: str = Field(default="none", index=True)  # none | seller | shared | given
    preset_name: str = ""
    category: str = ""  # a demo room's kind of room ("Kitchen"): its tab on the first screen
    copied_from: str | None = Field(default=None, foreign_key="room.id", ondelete="SET NULL")
    # The phone visit the room was made for (a session with `guest`): the one room a guest
    # may see is one of its own. The room is the seller's all the same.
    guest_id: str | None = Field(default=None, index=True, foreign_key="authsession.id", ondelete="SET NULL")
    # The room's last finished picture (a file under storage/renders); the ones before go.
    last_render: str | None = None
    # full | slim: a slim room's depth points and lighting map were dropped to save the
    # disk; they are made again from its photo when it is opened.
    files: str = "full"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PresetGrant(SQLModel, table=True):
    """A demo room the admin gave to a seller (`Room.preset` "given")."""

    room_id: str = Field(primary_key=True, foreign_key="room.id", ondelete="CASCADE")
    user_id: str = Field(primary_key=True, index=True, foreign_key="user.id", ondelete="CASCADE")


class TileUse(SQLModel, table=True):
    """A tile laid on a surface of a room: once per room, surface and tile. What the
    admin reads to see which tiles are tried, and what a room's finished picture shows."""

    __table_args__ = (UniqueConstraint("room_id", "surface", "marble_id"),)

    id: str = Field(primary_key=True)
    room_id: str = Field(index=True, foreign_key="room.id", ondelete="CASCADE")
    owner_id: str = Field(index=True, foreign_key="user.id")  # who laid it
    marble_id: str = Field(index=True)  # not a link: the row outlives the product
    marble_name: str  # what the product was called then
    surface: str  # floor | wall | countertop
    at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), index=True)


class User(SQLModel, table=True):
    """A person who can sign in.

    A seller has their own catalogue; nobody else sees it. The admin sees
    every seller's.
    """

    id: str = Field(primary_key=True)
    email: str = Field(index=True, unique=True)  # lowercased
    password_hash: str  # PBKDF2, never the password itself
    role: str = "seller"  # seller | admin
    display_name: str = ""
    shop_name: str = ""
    phone: str = ""  # "+" and the digits, country code first; "" when not given
    phone_is_whatsapp: bool = False
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_login_at: datetime | None = None


class AuthSession(SQLModel, table=True):
    """A signed-in session.

    Only the hash of the token is kept, so a copy of the database gives no
    usable session.
    """

    id: str = Field(primary_key=True)
    token_hash: str = Field(index=True, unique=True)
    user_id: str = Field(index=True, foreign_key="user.id")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime
    revoked: bool = False
    user_agent: str = ""
    # A phone that scanned the seller's QR (`auth.Guest`): it may show the tiles in a room,
    # and nothing else of the account.
    guest: bool = False


# The revisions that make and change the tables.
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"

_engine = None
_engine_lock = threading.Lock()


def database_url(raw: str | None = None) -> URL:
    """The database's address as the engine takes it: `MARBLE_DATABASE_URL`, or `raw`.

    Postgres only, through the driver the app installs (psycopg), whatever driver
    the address names.
    """
    if raw is None:
        raw = os.environ.get("MARBLE_DATABASE_URL", "")
    raw = raw.strip()
    if not raw:
        raise RuntimeError(
            "MARBLE_DATABASE_URL is not set. The app keeps its rows in Postgres: give its address in "
            ".env.local or the shell, like postgresql://user:password@localhost:5432/marble")
    url = make_url(raw)
    kind = url.get_backend_name()
    if kind not in ("postgresql", "postgres"):
        raise RuntimeError(f"MARBLE_DATABASE_URL names a {kind} database: the app runs on Postgres only.")
    return url.set(drivername="postgresql+psycopg")


def in_schema(raw: str, schema: str) -> str:
    """The address of the same database, with its tables in `schema`.

    A run that must leave nothing behind (a test, `scripts/audit_isolation.py --run`)
    works in a schema of its own and drops it afterwards.
    """
    url = make_url(raw)
    options = " ".join(o for o in (url.query.get("options"), f"-csearch_path={schema}") if o)
    return url.update_query_dict({"options": options}).render_as_string(hide_password=False)


def new_engine():
    """An engine on the database. `pool_pre_ping`: a connection the database closed
    (it restarted) is replaced, not handed to a request."""
    return create_engine(database_url(), pool_pre_ping=True)


def upgrade(eng, revision: str = "head") -> None:
    """Bring the database to a revision of `backend/migrations` (the newest, unless one
    is named): an empty one gets every table, an older one the changes since."""
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, revision)


def engine():
    """The database engine (created once). The lock matters: two requests at the
    same time (a page that loads two lists at once) would otherwise both bring
    the tables up to date."""
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                eng = new_engine()
                upgrade(eng)
                _engine = eng
    return _engine


def session() -> Session:
    return Session(engine())
