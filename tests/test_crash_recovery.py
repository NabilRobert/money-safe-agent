"""The crash test (slice 2): kill the worker between "submitted" and "settled", start a new
one, and the ledger balances with exactly one payout at the bank.

The workers are real `money-safe worker` processes, killed with SIGKILL, so nothing gets
to clean up. They use their own database, so the DBOS running inside the other tests
never sees this payout.
"""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import IO
from uuid import UUID

import httpx
import pytest
from dbos import DBOS, DBOSClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.payouts.dbos_client import APP_NAME
from app.payouts.workflow import PAYOUT_QUEUE, WORKFLOW_NAME, workflow_id_for
from fakebank.app import FakeBankSettings, create_app
from tests.servers import migrated_database, serve_in_thread
from tests.support import (
    EXAMPLE_AMOUNT,
    account_balances,
    add_approved_payout,
    posted_events,
    wait_for_status,
)

# Long enough to see "submitted" and kill the worker before the bank settles.
SETTLE_SECONDS = 4.0
STATUS_TIMEOUT_SECONDS = 30.0
WORKER_STOP_TIMEOUT_SECONDS = 10.0
MONEY_SAFE_COMMAND = str(Path(sys.executable).parent / "money-safe")


@pytest.fixture
def crash_database_url() -> Iterator[str]:
    with migrated_database() as url:
        yield url


def start_worker(database_url: str, bank_url: str, log: IO[bytes]) -> subprocess.Popen[bytes]:
    environment = {
        **os.environ,
        "DATABASE_URL": database_url,
        "DBOS_SYSTEM_DATABASE_URL": "",
        "PROVIDER_BASE_URL": bank_url,
        "PAYOUT_POLL_INTERVAL_SECONDS": "0.2",
        "PAYOUT_MAX_POLL_INTERVAL_SECONDS": "0.5",
    }
    # A fixed command from this project's own environment; nothing comes from outside.
    return subprocess.Popen(  # noqa: S603
        [MONEY_SAFE_COMMAND, "worker"], env=environment, stdout=log, stderr=subprocess.STDOUT
    )


def stop(worker: subprocess.Popen[bytes]) -> None:
    worker.kill()
    worker.wait(WORKER_STOP_TIMEOUT_SECONDS)


def queue_payout(database_url: str, payout_id: UUID) -> None:
    dbos_url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    DBOS.migrate(dbos_url)
    client = DBOSClient(system_database_url=dbos_url, application_name=APP_NAME)
    try:
        client.enqueue(
            {
                "queue_name": PAYOUT_QUEUE,
                "workflow_name": WORKFLOW_NAME,
                "workflow_id": workflow_id_for(payout_id),
            },
            str(payout_id),
        )
    finally:
        client.destroy()


def test_worker_killed_between_submitted_and_settled_pays_once(
    crash_database_url: str, tmp_path: Path
) -> None:
    engine = create_engine(crash_database_url)
    bank = create_app(FakeBankSettings(settle_after_seconds=SETTLE_SECONDS))
    log_path = tmp_path / "workers.log"
    with serve_in_thread(bank) as bank_url, Session(engine) as session, log_path.open("wb") as log:
        payout_id = add_approved_payout(session)
        first = start_worker(crash_database_url, bank_url, log)
        try:
            queue_payout(crash_database_url, payout_id)
            submitted = wait_for_status(session, payout_id, "submitted", STATUS_TIMEOUT_SECONDS)
            stop(first)
            assert submitted == "submitted", log_path.read_text()
            assert posted_events(session, payout_id) == ["reserved"]
            second = start_worker(crash_database_url, bank_url, log)
            try:
                status = wait_for_status(session, payout_id, "succeeded", STATUS_TIMEOUT_SECONDS)
            finally:
                stop(second)
        finally:
            stop(first)
        assert status == "succeeded", log_path.read_text()
        assert posted_events(session, payout_id) == ["reserved", "settled"]
        assert account_balances(session, payout_id) == {
            "utang_usaha": EXAMPLE_AMOUNT,
            "kliring_payout": 0,
            "saldo_provider": -EXAMPLE_AMOUNT,
        }
        found = httpx.get(f"{bank_url}/transactions", params={"reference_id": f"{payout_id}-1"})
        assert len(found.json()["data"]) == 1
    engine.dispose()
