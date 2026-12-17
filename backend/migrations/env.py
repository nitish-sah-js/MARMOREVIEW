"""Alembic's entry point.

Run two ways: by the app when it starts (`models.upgrade` hands over a connection
it has open), and by the `alembic` command when a revision is written or applied
by hand (then the connection is made here, from `MARBLE_DATABASE_URL`).
"""
from __future__ import annotations

import logging

from alembic import context
from sqlmodel import SQLModel
from sqlmodel.sql.sqltypes import AutoString, UTCDateTime

from app import models  # the tables register themselves on SQLModel.metadata


def _render_item(type_, obj, autogen_context):
    """SQLModel's own types are written as the plain ones they are in the database, so
    a revision imports nothing but sqlalchemy."""
    if type_ == "type" and isinstance(obj, AutoString):
        return "sa.String()"
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def _run(connection) -> None:
    context.configure(connection=connection, target_metadata=SQLModel.metadata,
                      render_item=_render_item)
    with context.begin_transaction():
        context.run_migrations()


_connection = context.config.attributes.get("connection")
if _connection is not None:
    _run(_connection)
else:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    _engine = models.new_engine()
    with _engine.begin() as _own:
        _run(_own)
    _engine.dispose()
