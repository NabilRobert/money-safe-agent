"""Shared fixtures: a throwaway Postgres database, the fake bank on a free port, and DBOS.

Set MONEY_SAFE_TEST_ADMIN_URL to a Postgres server the tests may create databases on
(the README shows a one-line Docker command). Without it, database tests are skipped,
unless MONEY_SAFE_REQUIRE_DB=1, as in CI, where a missing database is a failure.
"""

import os
import socket
import threading
import time
import uuid
from collections.abc import Iterator

import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from dbos import DBOS
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

from app.db import get_engine, get_sessionmaker
from app.settings import get_settings
from app.worker import launch_dbos
from fakebank.app import create_app

# Short waits keep the workflow tests fast; the real defaults are in app/settings.py.
TEST_SETTLE_AFTER_SECONDS = 0.3
TEST_POLL_INTERVAL_SECONDS = "0.1"
SERVER_START_TIMEOUT_SECONDS = 10.0

os.environ.setdefault("PROVIDER_SECRET_KEY", "xnd_development_test_only")


def admin_url_or_skip() -> str:
    admin_url = os.environ.get("MONEY_SAFE_TEST_ADMIN_URL", "")
    if admin_url:
        return admin_url
    if os.environ.get("MONEY_SAFE_REQUIRE_DB") == "1":
        pytest.fail("MONEY_SAFE_TEST_ADMIN_URL is not set: point it at a throwaway Postgres.")
    pytest.skip("MONEY_SAFE_TEST_ADMIN_URL is not set, so database tests are skipped.")


def reset_cached_settings() -> None:
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A fresh database with every migration applied, dropped after the run."""
    admin_url = make_url(admin_url_or_skip()).set(drivername="postgresql+psycopg")
    name = f"money_safe_test_{uuid.uuid4().hex[:12]}"
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = admin_url.set(database=name).render_as_string(hide_password=False)
    os.environ["DATABASE_URL"] = url
    reset_cached_settings()
    alembic_config = Config("alembic.ini")
    alembic_config.set_main_option("sqlalchemy.url", url)
    command.upgrade(alembic_config, "head")
    yield url
    get_engine().dispose()
    with admin_engine.connect() as connection:
        connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin_engine.dispose()


@pytest.fixture
def session(database_url: str) -> Iterator[Session]:  # noqa: ARG001 - needs the database.
    with get_sessionmaker()() as db_session:
        yield db_session


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="session")
def fakebank_url() -> Iterator[str]:
    """The fake bank, served by uvicorn on a background thread."""
    port = free_port()
    config = uvicorn.Config(
        create_app(TEST_SETTLE_AFTER_SECONDS), host="127.0.0.1", port=port, log_level="warning"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + SERVER_START_TIMEOUT_SECONDS
    while not server.started:
        if time.monotonic() > deadline:
            pytest.fail("The fake bank did not start within 10 seconds.")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join()


@pytest.fixture(scope="session")
def dbos_launched(database_url: str, fakebank_url: str) -> Iterator[None]:  # noqa: ARG001
    """DBOS running in this process against the test database, paying the fake bank."""
    os.environ["PROVIDER_BASE_URL"] = fakebank_url
    os.environ["PAYOUT_POLL_INTERVAL_SECONDS"] = TEST_POLL_INTERVAL_SECONDS
    get_settings.cache_clear()
    launch_dbos(get_settings())
    yield
    DBOS.destroy()
