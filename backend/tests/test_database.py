"""The database: Postgres, named by `MARBLE_DATABASE_URL`, its tables made by the
revisions in `backend/migrations`."""
from __future__ import annotations

import os
from datetime import datetime, timezone

import pytest

TABLES = {"user", "authsession", "marble", "room", "tileuse", "presetgrant"}


def _someone(user_id: str = "u1", role: str = "seller"):
    """A user to own things: a row cannot belong to a user who is not there."""
    from app import models

    with models.session() as s:
        s.add(models.User(id=user_id, email=f"{user_id}@example.com", password_hash="x", role=role))
        s.commit()


# ------------------------------------------------------------------ the address


def test_the_app_says_what_to_set_when_it_has_no_database(monkeypatch):
    from app import models

    monkeypatch.delenv("MARBLE_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="MARBLE_DATABASE_URL"):
        models.database_url()


@pytest.mark.parametrize("raw", [
    "postgres://u:p@db.example:5432/marble",
    "postgresql://u:p@db.example:5432/marble",
    "postgresql+psycopg2://u:p@db.example:5432/marble",
    "postgresql+psycopg://u:p@db.example:5432/marble",
])
def test_a_postgres_address_is_read_with_the_driver_the_app_installs(raw, monkeypatch):
    from app import models

    monkeypatch.setenv("MARBLE_DATABASE_URL", raw)
    url = models.database_url()
    assert url.drivername == "postgresql+psycopg"
    assert (url.username, url.password, url.host, url.port, url.database) == (
        "u", "p", "db.example", 5432, "marble")


def test_another_kind_of_database_is_refused(monkeypatch):
    from app import models

    monkeypatch.setenv("MARBLE_DATABASE_URL", "sqlite:///marble.db")
    with pytest.raises(RuntimeError, match="Postgres"):
        models.database_url()


def test_an_address_can_be_given_instead_of_the_setting(monkeypatch):
    from app import models

    monkeypatch.delenv("MARBLE_DATABASE_URL", raising=False)
    assert models.database_url("postgresql://u:p@other/db").host == "other"


def test_a_schema_of_its_own_keeps_what_the_address_already_asked_for():
    from sqlalchemy import make_url

    from app import models

    url = make_url(models.in_schema("postgresql://u:p@h/db?options=-c%20statement_timeout%3D5s", "audit_1"))
    assert url.query["options"] == "-c statement_timeout=5s -csearch_path=audit_1"
    assert (url.username, url.password, url.host, url.database) == ("u", "p", "h", "db")


# ------------------------------------------------------------------ the tests' own database


def test_a_test_cannot_reach_the_developers_database():
    """Without the `database` fixture there is no address at all."""
    assert "MARBLE_DATABASE_URL" not in os.environ


def test_a_tests_database_is_a_schema_of_its_own(database):
    from app import models

    with models.engine().connect() as c:
        schema = c.exec_driver_sql("select current_schema()").scalar()
    assert schema.startswith("test_")
    assert schema in database


# ------------------------------------------------------------------ the tables


def test_an_empty_database_gets_its_tables(database):
    from sqlalchemy import inspect

    from app import models

    assert set(inspect(models.engine()).get_table_names()) == TABLES | {"alembic_version"}


def test_the_migrations_make_the_tables_the_models_describe(database):
    """A column added to a model and not to `backend/migrations` shows here."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlmodel import SQLModel

    from app import models

    assert set(SQLModel.metadata.tables) == TABLES
    with models.engine().connect() as conn:
        difference = compare_metadata(MigrationContext.configure(conn), SQLModel.metadata)
    assert difference == [], "the models and backend/migrations disagree: write a revision"


def test_a_second_start_finds_the_rows_of_the_first(database, monkeypatch):
    from app import models

    _someone()
    with models.session() as s:
        s.add(models.Room(id="r1", image="r1.jpg", width=800, height=600, focal_px=700.0, owner_id="u1"))
        s.commit()
    models.engine().dispose()
    monkeypatch.setattr(models, "_engine", None)  # the app starts again

    with models.session() as s:
        assert s.get(models.Room, "r1").image == "r1.jpg"


def test_a_time_is_read_back_as_the_moment_it_was_written(database, monkeypatch):
    """Whatever the database server's own clock is set to: a session must not expire
    five and a half hours late on a server in Kolkata."""
    from sqlalchemy import make_url

    from app import models

    url = make_url(database)
    elsewhere = url.update_query_dict({"options": url.query["options"] + " -c timezone=Asia/Kolkata"})
    monkeypatch.setenv("MARBLE_DATABASE_URL", elsewhere.render_as_string(hide_password=False))
    when = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

    _someone()
    with models.session() as s:
        s.add(models.AuthSession(id="s1", token_hash="h1", user_id="u1", expires_at=when))
        s.commit()
    with models.session() as s:
        back = s.get(models.AuthSession, "s1").expires_at
    assert back == when and back.utcoffset() == timezone.utc.utcoffset(None)


# ------------------------------------------------------------------ what the app stopped keeping


def _a_database_of_2026_12_15(eng, admin: bool) -> None:
    """The first revision's tables, with a row of everything the second one drops."""
    from sqlalchemy import text

    now = {"now": "2026-12-15 10:00:00+00"}
    marble = ("insert into marble (id, name, width_mm, height_mm, finish, image, surfaces, source, "
              "session_id, owner_id, thickness_mm, overhang_mm, edge_profile, created_at) values "
              "(:id, 'Slab', 600, 600, 'polished', :image, 'floor', :source, :session, :owner, "
              "20, 20, 'square', :now)")
    session = ("insert into authsession (id, token_hash, user_id, kind, created_at, expires_at, revoked, "
               "user_agent) values (:id, :hash, :user, :kind, :now, :now, false, '')")
    with eng.begin() as c:
        c.execute(text('insert into "user" (id, email, password_hash, role, display_name, shop_name, '
                       "is_active, created_at) values ('seller1', 'seller@example.com', 'x', 'seller', "
                       "'', '', true, :now)"), now)
        if admin:
            c.execute(text('insert into "user" (id, email, password_hash, role, display_name, shop_name, '
                           "is_active, created_at) values ('admin1', 'admin@example.com', 'x', 'admin', "
                           "'', '', true, :now)"), now)
            c.execute(text("insert into appsetting (key, value) values ('admin_owner_id', 'admin1')"))
        for row in ({"id": "theirs", "source": "seller", "session": None, "owner": "seller1"},
                    {"id": "old", "source": "shop", "session": None, "owner": None},
                    {"id": "visitors", "source": "customer", "session": "visit1", "owner": None}):
            c.execute(text(marble), {**row, "image": row["id"] + ".jpg", **now})
        for row in ({"id": "signed-in", "user": "seller1", "kind": "user"},
                    {"id": "visit1", "user": None, "kind": "customer"}):
            c.execute(text(session), {**row, "hash": "hash of " + row["id"], **now})
        c.execute(text("insert into savedtile (id, name, width_mm, height_mm, finish, image, surfaces, "
                       "thickness_mm, overhang_mm, edge_profile, owner_id, created_at) values "
                       "('t1', 'Kept', 600, 600, 'honed', 't1.jpg', 'wall', 20, 20, 'square', 'seller1', :now)"), now)
        c.execute(text("insert into event (id, at, kind, what, details, owner_id) values "
                       "('e1', :now, 'tile_saved', 'Saved', '{}', 'seller1')"), now)
        c.execute(text("insert into roomshare (id, token_hash, room_id, marble_ids, owner_id, created_at) "
                       "values ('sh1', 'share-hash', 'r1', 'theirs', 'seller1', :now)"), now)
        c.execute(text("insert into room (id, image, width, height, focal_px, focal_source, "
                       "exif_head_received, scale, created_at) values "
                       "('r1', 'r1.jpg', 800, 600, 700, 'default', false, 1, :now)"), now)
        c.execute(text("insert into authsession (id, token_hash, user_id, kind, created_at, expires_at, "
                       "revoked, user_agent) values ('left', 'hash of left', 'a-user-who-is-gone', 'user', "
                       ":now, :now, false, '')"), now)


@pytest.mark.parametrize("admin", [True, False])
def test_a_database_of_before_loses_what_the_app_stopped_keeping(database, admin):
    """The saved tiles, the history, the shares, the settings table and everything of
    the visitor without an account go. A seller's product and session stay. A product
    from before the sellers, and a room (no room had an owner), is the admin's, or goes
    when there is no admin to own it. A session of a user who is gone goes too."""
    from sqlalchemy import inspect, text

    from app import models

    eng = models.new_engine()
    try:
        models.upgrade(eng, "0001")
        _a_database_of_2026_12_15(eng, admin)

        models.upgrade(eng)

        look = inspect(eng)
        assert set(look.get_table_names()) == TABLES | {"alembic_version"}
        assert not {"source", "session_id"} & {c["name"] for c in look.get_columns("marble")}
        assert "kind" not in {c["name"] for c in look.get_columns("authsession")}
        with eng.connect() as c:
            owners = dict(c.execute(text("select id, owner_id from marble")).all())
            sessions = [r[0] for r in c.execute(text("select id from authsession"))]
            rooms = dict(c.execute(text("select id, owner_id from room")).all())
        assert owners == ({"theirs": "seller1", "old": "admin1"} if admin else {"theirs": "seller1"})
        assert sessions == ["signed-in"]
        assert rooms == ({"r1": "admin1"} if admin else {})
    finally:
        eng.dispose()


def test_nothing_belongs_to_a_user_who_is_not_there(database):
    """The database holds the links itself: a product, a room and a session name a user."""
    from sqlalchemy.exc import IntegrityError

    from app import models

    when = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    for row in (models.Marble(id="m", name="Slab", width_mm=600, height_mm=600, image="m.jpg", owner_id="nobody"),
                models.Room(id="r", image="r.jpg", width=800, height=600, focal_px=700.0, owner_id="nobody"),
                models.AuthSession(id="s", token_hash="h", user_id="nobody", expires_at=when)):
        with pytest.raises(IntegrityError):
            with models.session() as s:
                s.add(row)
                s.commit()


# ------------------------------------------------------------------ the server's start


def test_the_server_opens_its_database_when_it_starts(database):
    """The tables are there before the first request asks for them."""
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, inspect

    from app import models
    from app.main import app

    with TestClient(app):  # a client used like this runs the server's start
        looking = create_engine(models.database_url())
        try:
            assert TABLES <= set(inspect(looking).get_table_names())
        finally:
            looking.dispose()


def test_the_server_does_not_start_without_its_database(monkeypatch):
    """A missing address is said once, when the server starts, not by every request."""
    from fastapi.testclient import TestClient

    from app import models
    from app.main import app

    monkeypatch.setattr(models, "_engine", None)
    with pytest.raises(RuntimeError, match="MARBLE_DATABASE_URL"):
        with TestClient(app):
            pass
