"""Test infrastructure the fixtures and the crash test share: throwaway databases and
servers on background threads.

Set MONEY_SAFE_TEST_ADMIN_URL to a Postgres server the tests may create databases on
(the README shows a one-line Docker command). Without it, database tests are skipped,
unless MONEY_SAFE_REQUIRE_DB=1, as in CI, where a missing database is a failure.
"""

import os
import socket
import threading
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager

import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text
from starlette.applications import Starlette

SERVER_START_TIMEOUT_SECONDS = 10.0


def admin_url_or_skip() -> str:
    admin_url = os.environ.get("MONEY_SAFE_TEST_ADMIN_URL", "")
    if admin_url:
        return admin_url
    if os.environ.get("MONEY_SAFE_REQUIRE_DB") == "1":
        pytest.fail("MONEY_SAFE_TEST_ADMIN_URL is not set: point it at a throwaway Postgres.")
    pytest.skip("MONEY_SAFE_TEST_ADMIN_URL is not set, so database tests are skipped.")


@contextmanager
def migrated_database() -> Generator[str]:
    """A fresh database with every migration applied, dropped afterwards. Yields its URL."""
    admin_url = make_url(admin_url_or_skip()).set(drivername="postgresql+psycopg")
    name = f"money_safe_test_{uuid.uuid4().hex[:12]}"
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = admin_url.set(database=name).render_as_string(hide_password=False)
    alembic_config = Config("alembic.ini")
    alembic_config.set_main_option("sqlalchemy.url", url)
    command.upgrade(alembic_config, "head")
    try:
        yield url
    finally:
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin_engine.dispose()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def serve_in_thread(app: Starlette) -> Generator[str]:
    """Serve an ASGI app with uvicorn on a background thread; yields its base URL."""
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + SERVER_START_TIMEOUT_SECONDS
    while not server.started:
        if time.monotonic() > deadline:
            pytest.fail(f"The test server on port {port} did not start within 10 seconds.")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join()
