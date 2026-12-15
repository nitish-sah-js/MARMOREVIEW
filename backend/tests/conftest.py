"""Shared test settings.

The tests hash a lot of passwords (every account is signed in and out), and
they share one client address, so the rate limits are lifted here: they are
tested on their own.

The database is Postgres. A test that uses it asks for the `database` fixture and
gets an empty one of its own: a schema in the database `MARBLE_TEST_DATABASE_URL`
names, dropped when the test ends. A test that asks for nothing needs no Postgres.
"""
import itertools
import os

import pytest

import app  # noqa: F401  (reads the settings file now, so nothing read later can bring the developer's database in)

# A TestClient used as a context manager runs the startup hooks: the tests never
# preload the GPU models.
os.environ["MARBLE_PRELOAD"] = "off"

# The database the tests may fill and empty.
TEST_DATABASE_URL = os.environ.get("MARBLE_TEST_DATABASE_URL", "").strip()
# The app's own database holds the developer's rows: it is taken away for the whole
# run, so a test can reach a database through the `database` fixture only.
os.environ.pop("MARBLE_DATABASE_URL", None)
# The same for a bucket: a test writes to one only through the `bucket` fixture.
for _name in [n for n in os.environ if n.startswith("MARBLE_S3_")]:
    del os.environ[_name]

BUCKET = "marble-test"

# The schemas of this run are `test_<pid>_<n>`: two runs at once do not meet.
_SCHEMAS = (f"test_{os.getpid()}_{n}" for n in itertools.count(1))


@pytest.fixture(autouse=True)
def _fast_accounts(monkeypatch):
    monkeypatch.setenv("MARBLE_PBKDF2_ROUNDS", "10000")
    # The lighting model is on by default in the code (Marigold); a test never loads
    # it - the ones about it set MARBLE_INTRINSIC themselves and stub the model.
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    # The band is off by default; a test must not read the developer's own setting of it.
    monkeypatch.delenv("MARBLE_BAND", raising=False)
    monkeypatch.setenv("MARBLE_PRELOAD", "off")
    monkeypatch.setenv("MARBLE_LOGIN_LIMIT", "10000")
    monkeypatch.setenv("MARBLE_LOGIN_ACCOUNT_LIMIT", "10000")
    monkeypatch.setenv("MARBLE_SIGNUP_LIMIT", "10000")


@pytest.fixture(scope="session")
def _test_database():
    """One connection to the test database, for making and dropping the tests' schemas."""
    if not TEST_DATABASE_URL:
        pytest.fail("MARBLE_TEST_DATABASE_URL is not set: name a Postgres database the tests may "
                    "fill and empty, in .env.local or the shell "
                    "(postgresql://user:password@localhost:5432/marble_test).", pytrace=False)
    from sqlalchemy import create_engine

    from app import models

    eng = create_engine(models.database_url(TEST_DATABASE_URL), isolation_level="AUTOCOMMIT")
    try:
        conn = eng.connect()
    except Exception as e:
        pytest.fail(f"the test database does not answer (MARBLE_TEST_DATABASE_URL): {e}", pytrace=False)
    # A test that left a transaction open must fail its clean-up, not hang the run.
    conn.exec_driver_sql("SET lock_timeout = '15s'")
    made: list[str] = []
    try:
        yield conn, made
    finally:
        for schema in made:  # what a test that died left behind
            conn.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        conn.close()
        eng.dispose()


@pytest.fixture()
def database(_test_database, monkeypatch):
    """An empty database of the test's own: the app's address (`MARBLE_DATABASE_URL`)
    points into a new schema of the test database, also for a process the test starts.
    Returns that address."""
    from app import models

    conn, made = _test_database
    schema = next(_SCHEMAS)
    conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    made.append(schema)
    url = models.in_schema(TEST_DATABASE_URL, schema)
    monkeypatch.setenv("MARBLE_DATABASE_URL", url)
    monkeypatch.setattr(models, "_engine", None)
    yield url
    if models._engine is not None:
        models._engine.dispose()
    conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
    made.remove(schema)


@pytest.fixture()
def bucket(monkeypatch):
    """A bucket the app is told about (S3's protocol, answered in memory). Gives the
    client to look inside it with; its name is `BUCKET`."""
    import boto3
    from moto import mock_aws

    from app.services import room_files

    with mock_aws():
        monkeypatch.setenv("MARBLE_S3_BUCKET", BUCKET)
        monkeypatch.setenv("MARBLE_S3_ACCESS_KEY", "a-key")
        monkeypatch.setenv("MARBLE_S3_SECRET_KEY", "a-secret")
        client = boto3.client("s3", region_name="us-east-1", aws_access_key_id="a-key",
                              aws_secret_access_key="a-secret")
        client.create_bucket(Bucket=BUCKET)
        yield client
        room_files.wait()  # nothing is still on its way to a bucket that is about to go
