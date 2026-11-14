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
    source: str = "shop"  # shop | customer
    session_id: str | None = None  # owner session of a customer upload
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
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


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

        mcols = {row[1] for row in c.exec_driver_sql("PRAGMA table_info(marble)")}
        if "surfaces" not in mcols:
            c.exec_driver_sql(
                "ALTER TABLE marble ADD COLUMN surfaces VARCHAR NOT NULL DEFAULT 'floor,wall,countertop'")
        if "source" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN source VARCHAR NOT NULL DEFAULT 'shop'")
        if "session_id" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN session_id VARCHAR")
