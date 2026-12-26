"""The payout workflow end to end: DBOS in this process, paying the fake bank over HTTP."""

import uuid
from uuid import UUID

import httpx
import pytest
from dbos import DBOS, SetWorkflowID, WorkflowHandle
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.main import api
from app.payouts.attempts import open_attempt
from app.payouts.tables import Payout
from app.payouts.workflow import build_payout_request, pay_payout, submit_attempt_step
from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import Payout as ProviderPayout
from app.settings import get_settings
from tests.support import EXAMPLE_AMOUNT, account_balances, add_approved_payout, posted_events

pytestmark = pytest.mark.usefixtures("dbos_launched")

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
    view = TestClient(api).get(f"/payouts/{payout_id}").json()
    assert view["status"] == "succeeded"
    assert [line["event"] for line in view["ledger"]] == ["reserved"] * 2 + ["settled"] * 2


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
    request = build_payout_request(session.get_one(Payout, payout_id), attempt.reference_id)
    # Sent under another key, as if the provider had already forgotten the first one.
    first_send = XenditClient(get_settings()).create_payout(request, f"lost-{uuid.uuid4()}")

    def refuse_second_send(*_args: object, **_kwargs: object) -> ProviderPayout:
        raise AssertionError("submit sent the attempt again")

    monkeypatch.setattr(XenditClient, "create_payout", refuse_second_send)
    assert submit_attempt_step(attempt) == first_send.payout_id
