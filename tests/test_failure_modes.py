"""Every fake-bank failure mode, end to end: DBOS in this process, the API taking the fake
bank's webhooks, and the ledger checked after each one."""

import time
from collections.abc import Generator
from contextlib import contextmanager
from datetime import date, datetime
from uuid import UUID

import httpx
import pytest
from dbos import DBOS, SetWorkflowID
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.payouts.event_workflow import event_workflow_id
from app.payouts.tables import Payout
from app.payouts.workflow import pay_payout, workflow_id_for
from app.providers.tables import ProviderEvent
from app.settings import get_settings
from fakebank.app import create_app
from fakebank.timeline import WIB
from tests.conftest import fakebank_settings_for
from tests.servers import serve_in_thread
from tests.support import (
    EXAMPLE_AMOUNT,
    PAID_BALANCES,
    account_balances,
    add_approved_payout,
    new_account_number,
    posted_events,
    set_outage,
    set_up_account,
    wait_for_status,
)

pytestmark = pytest.mark.usefixtures("dbos_launched")

PAID = ["reserved", "settled"]
REVERSED = ["reserved", "settled", "reversed"]
RTGS_AMOUNT = 300_000_000
MONDAY_AFTER_CUTOFF = datetime(2026, 12, 28, 15, 0, tzinfo=WIB)
NEW_YEAR = date(2027, 1, 1)  # A Friday, and a holiday.
WEBHOOK_WAIT_SECONDS = 10.0
QUEUED_SETTLE_SECONDS = 1.0  # As fakebank_settings_for sets it.
OUTAGE_SECONDS = 1.5
Scenarios = list[dict[str, str]]


def pay(
    session: Session,
    fakebank_url: str,
    scenarios: Scenarios,
    holder_name: str | None = None,
    amount: int = EXAMPLE_AMOUNT,
) -> tuple[UUID, str]:
    """Pay a new payout to an account set up with these scenarios; returns (id, status)."""
    account = new_account_number()
    set_up_account(fakebank_url, account, scenarios, holder_name)
    payout_id = add_approved_payout(session, amount, account)
    # The real workflow id, so the provider-event workflow can wake it.
    with SetWorkflowID(workflow_id_for(payout_id)):
        status = DBOS.start_workflow(pay_payout, str(payout_id)).get_result()
    return payout_id, status


def payouts_at_bank(fakebank_url: str, reference_id: str) -> int:
    response = httpx.get(f"{fakebank_url}/transactions", params={"reference_id": reference_id})
    return len(response.json()["data"])


def stored_events(session: Session, payout_id: UUID) -> list[ProviderEvent]:
    session.expire_all()
    return list(
        session.scalars(
            select(ProviderEvent).where(ProviderEvent.reference_id.startswith(str(payout_id)))
        )
    )


def finish_event_workflows(session: Session, payout_id: UUID, count: int) -> list[ProviderEvent]:
    """Wait for `count` stored events and for each one's workflow to end."""
    deadline = time.monotonic() + WEBHOOK_WAIT_SECONDS
    events = stored_events(session, payout_id)
    while len(events) < count and time.monotonic() < deadline:
        time.sleep(0.1)
        events = stored_events(session, payout_id)
    for event in events:
        workflow_id = event_workflow_id(event.id)
        while DBOS.get_workflow_status(workflow_id) is None and time.monotonic() < deadline:
            time.sleep(0.05)
        DBOS.retrieve_workflow(workflow_id).get_result()
    return events


@contextmanager
def fakebank_at(
    api_url: str, moment: datetime, monkeypatch: pytest.MonkeyPatch, holidays: list[date]
) -> Generator[str]:
    """A second fake bank whose clock reads `moment`, used by the workflow meanwhile."""
    settings = fakebank_settings_for(api_url).model_copy(update={"holidays": holidays})
    with serve_in_thread(create_app(settings, clock=lambda: moment)) as url:
        monkeypatch.setenv("PROVIDER_BASE_URL", url)
        get_settings.cache_clear()
        try:
            yield url
        finally:
            monkeypatch.undo()
            get_settings.cache_clear()


def test_timeout_after_accept_sends_the_payout_once(session: Session, fakebank_url: str) -> None:
    payout_id, status = pay(session, fakebank_url, [{"accept_fault": "timeout_after_accept"}])
    assert status == "succeeded"
    assert payouts_at_bank(fakebank_url, f"{payout_id}-1") == 1
    assert posted_events(session, payout_id) == PAID


def test_server_error_is_retried_and_paid_once(session: Session, fakebank_url: str) -> None:
    payout_id, status = pay(session, fakebank_url, [{"accept_fault": "server_error"}])
    assert status == "succeeded"
    assert payouts_at_bank(fakebank_url, f"{payout_id}-1") == 1
    assert posted_events(session, payout_id) == PAID


def test_late_webhook_after_polling_settled_changes_nothing(
    session: Session, fakebank_url: str
) -> None:
    payout_id, status = pay(session, fakebank_url, [{"webhooks": "late"}])
    assert status == "succeeded"
    assert stored_events(session, payout_id) == []  # Settled by polling, before the webhook.
    finish_event_workflows(session, payout_id, count=1)
    assert posted_events(session, payout_id) == PAID


def test_duplicate_webhook_is_applied_once(session: Session, fakebank_url: str) -> None:
    payout_id, status = pay(session, fakebank_url, [{"webhooks": "duplicate"}])
    assert status == "succeeded"
    time.sleep(1.0)  # All three deliveries are in by now.
    events = finish_event_workflows(session, payout_id, count=1)
    assert [event.status for event in events] == ["SUCCEEDED"]
    assert posted_events(session, payout_id) == PAID


def test_reversal_after_success_posts_the_reversal(session: Session, fakebank_url: str) -> None:
    payout_id, _ = pay(session, fakebank_url, [{"final_status": "REVERSED"}])
    finish_event_workflows(session, payout_id, count=2)
    assert wait_for_status(session, payout_id, "reversed", WEBHOOK_WAIT_SECONDS) == "reversed"
    assert posted_events(session, payout_id) == REVERSED


def test_out_of_order_webhooks_still_end_reversed(session: Session, fakebank_url: str) -> None:
    scenario = {"final_status": "REVERSED", "webhooks": "out_of_order"}
    payout_id, _ = pay(session, fakebank_url, [scenario])
    finish_event_workflows(session, payout_id, count=2)
    assert wait_for_status(session, payout_id, "reversed", WEBHOOK_WAIT_SECONDS) == "reversed"
    assert posted_events(session, payout_id) == REVERSED


def test_account_name_mismatch_fails_without_retry(session: Session, fakebank_url: str) -> None:
    payout_id, status = pay(session, fakebank_url, [{}], holder_name="PT CONTOH LAIN")
    assert status == "failed"
    assert posted_events(session, payout_id) == ["reserved", "released"]
    assert payouts_at_bank(fakebank_url, f"{payout_id}-2") == 0


def test_temporary_error_is_retried_as_a_new_attempt(session: Session, fakebank_url: str) -> None:
    failing = {"final_status": "FAILED", "failure_code": "TEMPORARY_TRANSFER_ERROR"}
    payout_id, status = pay(session, fakebank_url, [failing, {}])
    assert status == "succeeded"
    assert posted_events(session, payout_id) == ["reserved", "released", "reserved", "settled"]


def test_an_outage_past_the_step_retries_is_waited_out_and_paid_once(
    session: Session, fakebank_url: str
) -> None:
    """The provider answers 503 to everything for 1.5 seconds, a dozen polling intervals in
    the tests: once DBOS's step retries would have run out and errored the workflow."""
    set_outage(fakebank_url, OUTAGE_SECONDS)
    try:
        payout_id, status = pay(session, fakebank_url, [{}])
    finally:
        set_outage(fakebank_url, 0)
    assert status == "succeeded"
    assert payouts_at_bank(fakebank_url, f"{payout_id}-1") == 1
    assert posted_events(session, payout_id) == PAID
    assert account_balances(session, payout_id) == PAID_BALANCES


def test_an_outage_past_the_wait_budget_goes_to_manual_review_unsent(
    session: Session, fakebank_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAYOUT_MAX_WAIT_SECONDS", "0.5")
    get_settings.cache_clear()
    set_outage(fakebank_url, OUTAGE_SECONDS)
    try:
        payout_id, status = pay(session, fakebank_url, [{}])
    finally:
        set_outage(fakebank_url, 0)
        monkeypatch.undo()
        get_settings.cache_clear()
    assert status == "manual_review"
    reason = session.get_one(Payout, payout_id).review_reason
    assert reason == "sending failed: the provider answered HTTP 503"
    assert payouts_at_bank(fakebank_url, f"{payout_id}-1") == 0
    assert posted_events(session, payout_id) == ["reserved"]


def test_a_refused_send_goes_to_manual_review_without_waiting(
    session: Session, fakebank_url: str
) -> None:
    payout_id, status = pay(session, fakebank_url, [{"accept_fault": "refused"}])
    assert status == "manual_review"
    reason = session.get_one(Payout, payout_id).review_reason
    assert reason == "sending failed: the provider answered HTTP 400"
    assert payouts_at_bank(fakebank_url, f"{payout_id}-1") == 0
    assert posted_events(session, payout_id) == ["reserved"]


def test_unknown_status_goes_to_manual_review(session: Session, fakebank_url: str) -> None:
    payout_id, status = pay(session, fakebank_url, [{"final_status": "ON_HOLD"}])
    assert status == "manual_review"
    assert session.get_one(Payout, payout_id).review_reason == "unknown provider status ON_HOLD"
    assert posted_events(session, payout_id) == ["reserved"]


def test_payout_stuck_past_the_wait_budget_goes_to_manual_review(
    session: Session, fakebank_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAYOUT_MAX_WAIT_SECONDS", "0.5")
    get_settings.cache_clear()
    try:
        payout_id, status = pay(session, fakebank_url, [{"final_status": "REQUESTED"}])
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    assert status == "manual_review"
    reason = session.get_one(Payout, payout_id).review_reason
    assert reason is not None
    assert reason.startswith("no final status")


def test_rtgs_payout_after_cutoff_waits_then_settles(
    session: Session, api_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with fakebank_at(api_url, MONDAY_AFTER_CUTOFF, monkeypatch, holidays=[]) as bank_url:
        started = time.monotonic()
        payout_id, status = pay(session, bank_url, [{}], amount=RTGS_AMOUNT)
        elapsed = time.monotonic() - started
        # Its webhook's workflow reads this bank, so it must end before the bank stops.
        finish_event_workflows(session, payout_id, count=1)
    assert status == "succeeded"
    assert elapsed >= QUEUED_SETTLE_SECONDS
    assert posted_events(session, payout_id) == PAID


def test_rtgs_payout_on_a_holiday_waits_then_settles(
    session: Session, api_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    holiday_morning = datetime(2027, 1, 1, 9, 0, tzinfo=WIB)
    with fakebank_at(api_url, holiday_morning, monkeypatch, holidays=[NEW_YEAR]) as bank_url:
        started = time.monotonic()
        payout_id, status = pay(session, bank_url, [{}], amount=RTGS_AMOUNT)
        elapsed = time.monotonic() - started
        # Its webhook's workflow reads this bank, so it must end before the bank stops.
        finish_event_workflows(session, payout_id, count=1)
    assert status == "succeeded"
    assert elapsed >= QUEUED_SETTLE_SECONDS
    assert posted_events(session, payout_id) == PAID
