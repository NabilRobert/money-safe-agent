"""Slice 2's workflow tests, run against Xendit's test mode instead of the fake bank, for
the cases test mode can produce (slice 6, D32).

DBOS runs in this process against a throwaway database, as in test_payout_workflow.py;
only the provider changes. Test mode sends its webhooks to a URL set in the dashboard,
which a test on this machine can't receive, so every payout here ends by polling.
Skipped without XENDIT_TEST_SECRET_KEY (tests/xendit_test_mode.py says how to run them).
"""

import uuid
from collections.abc import Iterator
from dataclasses import replace
from uuid import UUID

import httpx
import pytest
from dbos import DBOS, SetWorkflowID, WorkflowHandle
from sqlalchemy.orm import Session

from app.payouts.hand_entry import insert_approved_payout
from app.payouts.tables import Payout
from app.payouts.workflow import pay_payout
from app.providers.xendit_schemas import TransactionList
from app.settings import get_settings
from tests.support import account_balances, example_payout, posted_events
from tests.xendit_test_mode import (
    FORCED_FAILURES,
    ORDINARY_ACCOUNT_NUMBER,
    POLL_SECONDS,
    SETTLE_SECONDS,
    TEST_AMOUNT,
    TIMEOUT_SECONDS,
    XENDIT_BASE_URL,
    xendit_key_or_skip,
)

PAID = ["reserved", "settled"]
PAID_BALANCES = {"utang_usaha": TEST_AMOUNT, "kliring_payout": 0, "saldo_provider": -TEST_AMOUNT}
ATTEMPTS = 3  # The default payout_max_attempts.
FAILURES = {forced.failure_code: forced for forced in FORCED_FAILURES}

pytestmark = [
    pytest.mark.usefixtures("xendit_provider"),
    pytest.mark.timeout(ATTEMPTS * SETTLE_SECONDS + 60),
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
        environment.setenv("PAYOUT_MAX_WAIT_SECONDS", str(SETTLE_SECONDS))
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


def add_payout(session: Session, account_number: str, holder_name: str | None = None) -> UUID:
    entry = example_payout(TEST_AMOUNT, account_number)
    if holder_name is not None:
        entry = replace(entry, account_holder_name=holder_name)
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
    payout_id = add_payout(session, ORDINARY_ACCOUNT_NUMBER)
    assert start_payout_workflow(payout_id).get_result() == "succeeded"
    assert posted_events(session, payout_id) == PAID
    assert account_balances(session, payout_id) == PAID_BALANCES


def test_same_payout_run_three_times_is_sent_and_posted_once(
    session: Session, xendit_key: str
) -> None:
    payout_id = add_payout(session, ORDINARY_ACCOUNT_NUMBER)
    handles = [start_payout_workflow(payout_id) for _ in range(3)]
    assert [handle.get_result() for handle in handles] == ["succeeded"] * 3
    assert posted_events(session, payout_id) == PAID
    assert payouts_at_xendit(xendit_key, f"{payout_id}-1") == 1


def test_temporary_error_is_retried_until_the_last_attempt_fails(
    session: Session, xendit_key: str
) -> None:
    """Test mode fails this account every time, so each attempt fails under its own key."""
    forced = FAILURES["TEMPORARY_TRANSFER_ERROR"]
    payout_id = add_payout(session, forced.account_number)
    assert start_payout_workflow(payout_id).get_result() == "failed"
    assert posted_events(session, payout_id) == ["reserved", "released"] * ATTEMPTS
    for attempt_number in range(1, ATTEMPTS + 1):
        assert payouts_at_xendit(xendit_key, f"{payout_id}-{attempt_number}") == 1


@pytest.mark.parametrize("failure_code", ["REJECTED_BY_CHANNEL", "INVALID_DESTINATION"])
def test_final_failure_is_not_retried(session: Session, xendit_key: str, failure_code: str) -> None:
    forced = FAILURES[failure_code]
    payout_id = add_payout(session, forced.account_number)
    assert start_payout_workflow(payout_id).get_result() == "failed"
    assert posted_events(session, payout_id) == ["reserved", "released"]
    assert payouts_at_xendit(xendit_key, f"{payout_id}-2") == 0


def test_sanctions_screening_stop_goes_to_a_person(session: Session) -> None:
    forced = FAILURES["SLS_RECIPIENT"]
    payout_id = add_payout(session, forced.account_number, forced.holder_name)
    assert start_payout_workflow(payout_id).get_result() == "manual_review"
    reason = session.get_one(Payout, payout_id).review_reason
    assert reason is not None
    assert reason.startswith("sanctions screening stopped it (SLS_RECIPIENT)")
    assert posted_events(session, payout_id) == ["reserved"]
