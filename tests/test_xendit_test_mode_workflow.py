"""Slice 2's workflow tests, run against Xendit's test mode instead of the fake bank, for
the cases test mode can produce (slice 6, D32): a payout paid, the same payout run three
times sent and posted once, a temporary error retried under a new key each time, and a
final failure not retried. Then a reconciliation of a test-mode payout (D33).

DBOS runs in this process against a throwaway database, as in test_payout_workflow.py;
only the provider changes. Test mode sends its webhooks to a URL set in the dashboard,
which a test on this machine can't receive, so every payout here ends by polling.
Skipped without XENDIT_TEST_SECRET_KEY (tests/xendit_test_mode.py says how to run them).
"""

import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
from dbos import DBOS, SetWorkflowID, WorkflowHandle
from sqlalchemy.orm import Session

from app.db import get_sessionmaker
from app.payouts.hand_entry import insert_approved_payout
from app.payouts.workflow import pay_payout
from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import TransactionList
from app.reconcile.period import ReportPeriod
from app.reconcile.run import reconcile_period, tariff_from
from app.settings import get_settings
from tests.support import account_balances, example_payout, posted_events
from tests.xendit_test_mode import (
    FAILURE_SETTLE_SECONDS,
    FORCED_FAILURES,
    ORDINARY_ACCOUNT_NUMBER,
    POLL_SECONDS,
    TEST_AMOUNT,
    TEST_BANK_BIC,
    TIMEOUT_SECONDS,
    XENDIT_BASE_URL,
    xendit_key_or_skip,
)

PAID = ["reserved", "settled"]
PAID_BALANCES = {"utang_usaha": TEST_AMOUNT, "kliring_payout": 0, "saldo_provider": -TEST_AMOUNT}
ATTEMPTS = 3  # The default payout_max_attempts.
FAILING_ACCOUNTS = {forced.failure_code: forced.account_number for forced in FORCED_FAILURES}
CLOCK_SLACK = timedelta(minutes=1)

pytestmark = [
    pytest.mark.usefixtures("xendit_provider"),
    # Each attempt may wait FAILURE_SETTLE_SECONDS; one more covers replies and retries.
    pytest.mark.timeout((ATTEMPTS + 1) * FAILURE_SETTLE_SECONDS),
]


@pytest.fixture(scope="module")
def xendit_key() -> str:
    return xendit_key_or_skip()


@pytest.fixture(scope="module")
def xendit_provider(dbos_launched: None, xendit_key: str) -> Iterator[None]:  # noqa: ARG001
    """Point the workflow at test mode, with waits sized for a real network, then put the
    fake bank back for the modules after this one."""
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("PROVIDER_BASE_URL", XENDIT_BASE_URL)
        environment.setenv("PROVIDER_SECRET_KEY", xendit_key)
        environment.setenv("PROVIDER_TIMEOUT_SECONDS", str(TIMEOUT_SECONDS))
        environment.setenv("PAYOUT_POLL_INTERVAL_SECONDS", str(POLL_SECONDS))
        environment.setenv("PAYOUT_MAX_POLL_INTERVAL_SECONDS", str(POLL_SECONDS))
        # A forced failure can take longer than a success to end (D33).
        environment.setenv("PAYOUT_MAX_WAIT_SECONDS", str(FAILURE_SETTLE_SECONDS))
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


def add_payout(session: Session, account_number: str = ORDINARY_ACCOUNT_NUMBER) -> UUID:
    entry = replace(example_payout(TEST_AMOUNT, account_number), bank_bic=TEST_BANK_BIC)
    payout_id = insert_approved_payout(session, entry)
    session.commit()
    return payout_id


def start_payout_workflow(payout_id: UUID) -> WorkflowHandle[str]:
    with SetWorkflowID(f"test-{uuid.uuid4()}"):
        return DBOS.start_workflow(pay_payout, str(payout_id))


def payouts_at_xendit(xendit_key: str, reference_id: str) -> int:
    """How many payouts test mode holds for this reference (its transactions)."""
    response = httpx.get(
        f"{XENDIT_BASE_URL}/transactions",
        params={"reference_id": reference_id},
        auth=(xendit_key, ""),
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return len(TransactionList.model_validate_json(response.content).data)


def test_approved_payout_is_paid_through_test_mode(session: Session) -> None:
    payout_id = add_payout(session)
    assert start_payout_workflow(payout_id).get_result() == "succeeded"
    assert posted_events(session, payout_id) == PAID
    assert account_balances(session, payout_id) == PAID_BALANCES


def test_same_payout_run_three_times_is_sent_and_posted_once(
    session: Session, xendit_key: str
) -> None:
    payout_id = add_payout(session)
    handles = [start_payout_workflow(payout_id) for _ in range(3)]
    assert [handle.get_result() for handle in handles] == ["succeeded"] * 3
    assert posted_events(session, payout_id) == PAID
    assert payouts_at_xendit(xendit_key, f"{payout_id}-1") == 1


def test_temporary_error_is_retried_until_the_last_attempt_fails(
    session: Session, xendit_key: str
) -> None:
    """Test mode fails this account every time, so each attempt fails under its own key."""
    payout_id = add_payout(session, FAILING_ACCOUNTS["TEMPORARY_TRANSFER_ERROR"])
    assert start_payout_workflow(payout_id).get_result() == "failed"
    assert posted_events(session, payout_id) == ["reserved", "released"] * ATTEMPTS
    for attempt_number in range(1, ATTEMPTS + 1):
        assert payouts_at_xendit(xendit_key, f"{payout_id}-{attempt_number}") == 1


def test_final_failure_is_not_retried(session: Session, xendit_key: str) -> None:
    payout_id = add_payout(session, FAILING_ACCOUNTS["INVALID_DESTINATION"])
    assert start_payout_workflow(payout_id).get_result() == "failed"
    assert posted_events(session, payout_id) == ["reserved", "released"]
    assert payouts_at_xendit(xendit_key, f"{payout_id}-2") == 0


def test_paid_payout_reconciles_against_the_test_mode_report(session: Session) -> None:
    """The period also holds other tests' payouts, which this database never sent; only
    this payout's findings count here."""
    starts_at = datetime.now(UTC) - CLOCK_SLACK
    payout_id = add_payout(session)
    assert start_payout_workflow(payout_id).get_result() == "succeeded"
    settings = get_settings()
    client = XenditClient(settings)
    try:
        period = ReportPeriod(starts_at, datetime.now(UTC) + CLOCK_SLACK)
        result = reconcile_period(get_sessionmaker(), client, period, tariff_from(settings))
    finally:
        client.close()
    assert [found for found in result.findings if found.payout_id == payout_id] == []
    assert posted_events(session, payout_id) == [*PAID, "fee"]
