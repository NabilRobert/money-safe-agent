"""Shared fixtures: a throwaway Postgres database, the API and the fake bank on free
ports, and DBOS. How databases and servers are made is in `tests/servers.py`."""

import os
import time
from collections.abc import Iterator

import pytest
from dbos import DBOS
from sqlalchemy.orm import Session

from app.api.main import api
from app.db import get_engine, get_sessionmaker
from app.payouts.dbos_client import UNFINISHED_STATUSES, get_dbos_client
from app.settings import get_settings
from app.worker import launch_dbos
from fakebank.app import FakeBankSettings, create_app
from tests.servers import migrated_database, serve_in_thread
from tests.tracing_support import SPANS as SPANS  # Imported first: tracing on for every test.

# Short waits keep the workflow tests fast; the real defaults are in app/settings.py and
# fakebank/app.py. The fake bank's reply hang is longer than the client's timeout.
TEST_WORKFLOW_ENVIRONMENT = {
    "PROVIDER_TIMEOUT_SECONDS": "1",
    "PAYOUT_POLL_INTERVAL_SECONDS": "0.1",
    "PAYOUT_MAX_POLL_INTERVAL_SECONDS": "0.2",
    "PAYOUT_RETRY_DELAY_SECONDS": "0.1",
}

TEST_CALLBACK_TOKEN = "test-callback-token-not-a-secret"
DRAIN_TIMEOUT_SECONDS = 10.0

os.environ.setdefault("PROVIDER_SECRET_KEY", "xnd_development_test_only")
os.environ.setdefault("PROVIDER_CALLBACK_TOKEN", TEST_CALLBACK_TOKEN)


def reset_cached_settings() -> None:
    """Forget the cached settings, engine and clients, so a new DATABASE_URL takes hold."""
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
    get_dbos_client.cache_clear()


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A fresh database with every migration applied, dropped after the run."""
    with migrated_database() as url:
        os.environ["DATABASE_URL"] = url
        reset_cached_settings()
        yield url
        get_engine().dispose()


@pytest.fixture
def session(database_url: str) -> Iterator[Session]:  # noqa: ARG001 - needs the database.
    with get_sessionmaker()() as db_session:
        yield db_session


@pytest.fixture(scope="session")
def api_url(database_url: str) -> Iterator[str]:  # noqa: ARG001 - the API needs the database.
    """The real API over HTTP, so the fake bank can deliver webhooks to it."""
    with serve_in_thread(api) as url:
        yield url


def fakebank_settings_for(api_url: str) -> FakeBankSettings:
    return FakeBankSettings(
        settle_after_seconds=0.3,
        queued_settle_seconds=1.0,
        reverse_after_seconds=0.3,
        late_webhook_seconds=1.0,
        accept_timeout_seconds=1.5,
        callback_url=f"{api_url}/webhooks/xendit/payouts",
        callback_token=TEST_CALLBACK_TOKEN,
    )


@pytest.fixture(scope="session")
def fakebank_url(api_url: str) -> Iterator[str]:
    """The fake bank, sending its webhooks to the API above."""
    with serve_in_thread(create_app(fakebank_settings_for(api_url))) as url:
        yield url


@pytest.fixture(scope="session")
def dbos_launched(database_url: str, fakebank_url: str) -> Iterator[None]:  # noqa: ARG001
    """DBOS running in this process against the test database, paying the fake bank."""
    os.environ["PROVIDER_BASE_URL"] = fakebank_url
    os.environ.update(TEST_WORKFLOW_ENVIRONMENT)
    get_settings.cache_clear()
    launch_dbos(get_settings())
    yield
    wait_for_unfinished_workflows()
    DBOS.destroy()


def wait_for_unfinished_workflows() -> None:
    """Let webhook-started workflows end before DBOS stops and the database is dropped."""
    deadline = time.monotonic() + DRAIN_TIMEOUT_SECONDS
    while DBOS.list_workflows(status=UNFINISHED_STATUSES) and time.monotonic() < deadline:
        time.sleep(0.1)
