"""Taking a payout out of manual_review: POST /v1/payouts/{id}/reviews (D35).

Each payout here is the worked example, drafted by sari, with its first attempt opened
(its amount reserved) and sent to manual_review, as a provider outage leaves it.
"""

from uuid import UUID

import pytest
from dbos import DBOS, SetWorkflowID
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.payouts.attempts import open_attempt
from app.payouts.progress import send_to_manual_review
from app.payouts.tables import Payout
from app.payouts.workflow import pay_payout, workflow_id_for
from tests.support import (
    PAID_BALANCES,
    account_balances,
    add_approved_payout,
    new_account_number,
    posted_events,
    set_up_account,
    signed_in_client,
    wait_for_status,
)

RELEASED_BALANCES = {"utang_usaha": 0, "kliring_payout": 0}
REASON = "Dashboard: reference not found"
RETRY_SETTLE_SECONDS = 10.0


def payout_in_manual_review(session: Session, account_number: str | None = None) -> UUID:
    payout_id = add_approved_payout(session, account_number=account_number or new_account_number())
    open_attempt(session, payout_id)
    send_to_manual_review(session, payout_id, "sending failed: the provider answered HTTP 503")
    session.commit()
    return payout_id


def post_review(
    client: TestClient, payout_id: UUID, verdict: str, key: str | None = None
) -> dict[str, object]:
    headers = {"Idempotency-Key": key} if key else {}
    response = client.post(
        f"/v1/payouts/{payout_id}/reviews",
        json={"verdict": verdict, "reason": REASON},
        headers=headers,
    )
    return {"status": response.status_code, **response.json()}


def status_of(session: Session, payout_id: UUID) -> str:
    session.expire_all()
    return session.get_one(Payout, payout_id).status


def test_a_succeeded_verdict_settles_the_reserved_amount(session: Session) -> None:
    payout_id = payout_in_manual_review(session)
    answer = post_review(signed_in_client(session, "rina"), payout_id, "succeeded")
    assert answer["status"] == 201
    assert answer["decided_by"] == "rina"
    assert status_of(session, payout_id) == "succeeded"
    assert posted_events(session, payout_id) == ["reserved", "settled"]
    assert account_balances(session, payout_id) == PAID_BALANCES


def test_a_failed_verdict_releases_it_and_the_supplier_is_still_owed(session: Session) -> None:
    payout_id = payout_in_manual_review(session)
    assert post_review(signed_in_client(session, "rina"), payout_id, "failed")["status"] == 201
    assert status_of(session, payout_id) == "failed"
    assert posted_events(session, payout_id) == ["reserved", "released"]
    assert account_balances(session, payout_id) == RELEASED_BALANCES


@pytest.mark.usefixtures("dbos_launched")
def test_a_retry_verdict_sends_a_new_attempt_once(session: Session, fakebank_url: str) -> None:
    """The first attempt reaches manual_review through the payout's own workflow, as in
    real use, so the retry can't reuse that workflow's id."""
    account = new_account_number()
    set_up_account(fakebank_url, account, [{"final_status": "ON_HOLD"}, {}])
    payout_id = add_approved_payout(session, account_number=account)
    with SetWorkflowID(workflow_id_for(payout_id)):
        assert DBOS.start_workflow(pay_payout, str(payout_id)).get_result() == "manual_review"
    assert post_review(signed_in_client(session, "rina"), payout_id, "retry")["status"] == 201
    assert wait_for_status(session, payout_id, "succeeded", RETRY_SETTLE_SECONDS) == "succeeded"
    assert posted_events(session, payout_id) == ["reserved", "released", "reserved", "settled"]
    assert account_balances(session, payout_id) == PAID_BALANCES


def test_a_second_review_is_refused_and_posts_nothing(session: Session) -> None:
    payout_id = payout_in_manual_review(session)
    client = signed_in_client(session, "rina")
    post_review(client, payout_id, "failed")
    second = post_review(client, payout_id, "succeeded")
    assert second["status"] == 409
    assert posted_events(session, payout_id) == ["reserved", "released"]


def test_a_repeated_request_with_its_key_returns_the_first_review(session: Session) -> None:
    payout_id = payout_in_manual_review(session)
    client = signed_in_client(session, "rina")
    key = f"review-{payout_id}"
    first = post_review(client, payout_id, "failed", key)
    again = post_review(client, payout_id, "failed", key)
    assert again["status"] == 201
    assert again["id"] == first["id"]
    assert posted_events(session, payout_id) == ["reserved", "released"]


def test_the_drafter_cant_review_their_own_payout(session: Session) -> None:
    payout_id = payout_in_manual_review(session)
    answer = post_review(signed_in_client(session, "sari"), payout_id, "succeeded")
    assert answer["status"] == 403
    assert status_of(session, payout_id) == "manual_review"


def test_only_an_approver_reviews(session: Session) -> None:
    payout_id = payout_in_manual_review(session)
    answer = post_review(signed_in_client(session, "dewi", role="ap_staff"), payout_id, "failed")
    assert answer["status"] == 403
    assert status_of(session, payout_id) == "manual_review"


def test_a_payout_not_in_manual_review_is_refused(session: Session) -> None:
    payout_id = add_approved_payout(session, account_number=new_account_number())
    answer = post_review(signed_in_client(session, "rina"), payout_id, "succeeded")
    assert answer["status"] == 409
    assert posted_events(session, payout_id) == []


def test_a_payout_still_waiting_on_the_provider_is_refused(session: Session) -> None:
    """An open attempt the workflow is still checking is not the reviewer's to close."""
    payout_id = add_approved_payout(session, account_number=new_account_number())
    open_attempt(session, payout_id)
    session.get_one(Payout, payout_id).status = "submitted"
    session.commit()
    answer = post_review(signed_in_client(session, "rina"), payout_id, "succeeded")
    assert answer["status"] == 409
    assert answer["title"] == "Payout not in manual review"
    assert posted_events(session, payout_id) == ["reserved"]


def test_a_review_without_a_reason_is_refused(session: Session) -> None:
    payout_id = payout_in_manual_review(session)
    response = signed_in_client(session, "rina").post(
        f"/v1/payouts/{payout_id}/reviews", json={"verdict": "failed", "reason": ""}
    )
    assert response.status_code == 422
