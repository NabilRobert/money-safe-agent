"""The payout workflow end to end: DBOS in this process, paying the fake bank over HTTP."""

import time
import uuid
from uuid import UUID

import httpx
import pytest
from dbos import DBOS, SetWorkflowID, WorkflowHandle
from sqlalchemy.orm import Session

from app.payouts.attempts import open_attempt
from app.payouts.tables import Payout
from app.payouts.workflow import (
    PROVIDER_EVENT_TOPIC,
    build_payout_request,
    pay_payout,
    submit_attempt_step,
    workflow_id_for,
)
from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import Payout as ProviderPayout
from app.settings import get_settings
from tests.support import (
    EXAMPLE_AMOUNT,
    account_balances,
    add_approved_payout,
    posted_events,
    signed_in_client,
)

pytestmark = pytest.mark.usefixtures("dbos_launched")

SLOW_POLL_SECONDS = 60
WAKE_DEADLINE_SECONDS = 10

PAID_BALANCES = {
    "utang_usaha": EXAMPLE_AMOUNT,
    "kliring_payout": 0,
    "saldo_provider": -EXAMPLE_AMOUNT,
}


def start_payout_workflow(payout_id: UUID) -> WorkflowHandle[str]:
    # A new workflow id each time, so DBOS's own de-duplication by id can't hide a bug.
    with SetWorkflowID(f"test-{uuid.uuid4()}"):
        return DBOS.start_workflow(pay_payout, str(payout_id))


def payouts_at_bank(fakebank_url: str, reference_id: str) -> int:
    response = httpx.get(f"{fakebank_url}/transactions", params={"reference_id": reference_id})
    response.raise_for_status()
    return len(response.json()["data"])


def test_approved_payout_is_paid_end_to_end(session: Session) -> None:
    payout_id = add_approved_payout(session)
    assert start_payout_workflow(payout_id).get_result() == "succeeded"
    assert posted_events(session, payout_id) == ["reserved", "settled"]
    assert account_balances(session, payout_id) == PAID_BALANCES
    view = signed_in_client(session, "reader").get(f"/v1/payouts/{payout_id}").json()
    assert view["status"] == "succeeded"
    assert [entry["event"] for entry in view["ledger_entries"]] == ["reserved", "settled"]


def test_same_payout_retried_three_times_posts_once(session: Session, fakebank_url: str) -> None:
    payout_id = add_approved_payout(session)
    handles = [start_payout_workflow(payout_id) for _ in range(3)]
    assert [handle.get_result() for handle in handles] == ["succeeded"] * 3
    assert posted_events(session, payout_id) == ["reserved", "settled"]
    assert account_balances(session, payout_id) == PAID_BALANCES
    assert payouts_at_bank(fakebank_url, f"{payout_id}-1") == 1


def test_submit_finds_an_attempt_the_provider_already_has(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A submit that crashed after sending must not send again when it runs a second time."""
    payout_id = add_approved_payout(session)
    attempt = open_attempt(session, payout_id)
    session.commit()
    assert attempt is not None
    request = build_payout_request(
        session.get_one(Payout, payout_id), attempt.reference_id, traceparent=None
    )
    # Sent under another key, as if the provider had already forgotten the first one.
    first_send = XenditClient(get_settings()).create_payout(request, f"lost-{uuid.uuid4()}")

    def refuse_second_send(*_args: object, **_kwargs: object) -> ProviderPayout:
        raise AssertionError("submit sent the attempt again")

    monkeypatch.setattr(XenditClient, "create_payout", refuse_second_send)
    assert submit_attempt_step(attempt) == first_send.payout_id


def wait_for_workflow_end(workflow_id: str, seconds: float) -> str:
    """Poll the workflow's DBOS status until it ends or time runs out; returns the last seen."""
    deadline = time.monotonic() + seconds
    status = ""
    while time.monotonic() < deadline:
        workflow = DBOS.get_workflow_status(workflow_id)
        status = workflow.status if workflow is not None else ""
        if status in ("SUCCESS", "ERROR"):
            break
        time.sleep(0.1)
    return status


def test_webhook_wakes_the_waiting_workflow(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With polling slowed to a minute, only the webhook's wake-up can end it quickly.

    The provider-event workflow would settle the payout's row without the wake-up, so the
    test watches the payout workflow itself end, not the row.
    """
    monkeypatch.setenv("PAYOUT_POLL_INTERVAL_SECONDS", str(SLOW_POLL_SECONDS))
    get_settings.cache_clear()
    payout_id = add_approved_payout(session)
    with SetWorkflowID(workflow_id_for(payout_id)):
        handle = DBOS.start_workflow(pay_payout, str(payout_id))
    try:
        ended = wait_for_workflow_end(workflow_id_for(payout_id), WAKE_DEADLINE_SECONDS)
        assert ended == "SUCCESS"
        assert handle.get_result() == "succeeded"
    finally:
        # If the webhook didn't wake it, the workflow is still waiting out its minute, and
        # DBOS.cancel_workflow doesn't interrupt a recv in progress: wake it by hand so it
        # ends now, before the test database is dropped.
        DBOS.send(workflow_id_for(payout_id), "test-cleanup", PROVIDER_EVENT_TOPIC)
        handle.get_result()
        monkeypatch.undo()
        get_settings.cache_clear()
