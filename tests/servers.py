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
from collections.abc import Generator
from contextlib import contextmanager

import pytest
import uvicorn
from starlette.applications import Starlette

from evals.database import migrated_database as throwaway_database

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
    with throwaway_database(admin_url_or_skip(), "money_safe_test") as url:
        yield url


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
