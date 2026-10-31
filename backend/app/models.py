from __future__ import annotations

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


class Room(SQLModel, table=True):
    id: str = Field(primary_key=True)
    image: str  # file name under storage/rooms
    width: int
    height: int
    focal_px: float
    focal_source: str = "default"  # exif | moge | vanishing | default
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


_engine = None


def engine():
    global _engine
    if _engine is None:
        _engine = create_engine(
            f"sqlite:///{storage.root() / 'marble.db'}", connect_args={"check_same_thread": False}
        )
        SQLModel.metadata.create_all(_engine)
        _migrate(_engine)
    return _engine


def session() -> Session:
    return Session(engine())


def _migrate(eng) -> None:
    """Add columns introduced after a database was created (SQLite has no auto-migration)."""
    with eng.begin() as c:
        cols = {row[1] for row in c.exec_driver_sql("PRAGMA table_info(room)")}
        if "focal_source" not in cols:
            c.exec_driver_sql("ALTER TABLE room ADD COLUMN focal_source VARCHAR NOT NULL DEFAULT 'default'")

        mcols = {row[1] for row in c.exec_driver_sql("PRAGMA table_info(marble)")}
        if "surfaces" not in mcols:
            c.exec_driver_sql(
                "ALTER TABLE marble ADD COLUMN surfaces VARCHAR NOT NULL DEFAULT 'floor,wall,countertop'")
        if "source" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN source VARCHAR NOT NULL DEFAULT 'shop'")
        if "session_id" not in mcols:
            c.exec_driver_sql("ALTER TABLE marble ADD COLUMN session_id VARCHAR")
