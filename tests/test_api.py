"""The HTTP API: read routes behind sign-in, health checks, errors and the provider webhook."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.main import api
from app.payouts.attempts import open_attempt
from app.providers.tables import ProviderEvent
from app.providers.xendit_schemas import Payout, PayoutWebhookEvent
from tests.conftest import TEST_CALLBACK_TOKEN
from tests.support import EXAMPLE_AMOUNT, add_approved_payout, signed_in_client

pytestmark = pytest.mark.usefixtures("dbos_launched")

WEBHOOK_PATH = "/webhooks/xendit/payouts"


def webhook_body(reference_id: str, provider_payout_id: str) -> str:
    payout = Payout(
        payout_id=provider_payout_id,
        reference_id=reference_id,
        status="SUCCEEDED",
        destination_currency="IDR",
        destination_amount=EXAMPLE_AMOUNT,
        created="2026-12-26T10:00:00Z",
        updated="2026-12-26T10:00:02Z",
    )
    event = PayoutWebhookEvent(
        event="v3_payout.succeeded",
        business_id="test-business",
        created="2026-12-26T10:00:02Z",
        data=payout,
    )
    return event.model_dump_json()


def stored_events(session: Session, provider_payout_id: str) -> int:
    """How many webhook events are stored for this provider payout."""
    counted = (
        select(func.count())
        .select_from(ProviderEvent)
        .where(ProviderEvent.provider_payout_id == provider_payout_id)
    )
    return session.scalars(counted).one()


def post_webhook(body: str, token: str | None = TEST_CALLBACK_TOKEN) -> int:
    headers = {"content-type": "application/json"}
    if token is not None:
        headers["x-callback-token"] = token
    return TestClient(api).post(WEBHOOK_PATH, content=body, headers=headers).status_code


def open_reference(session: Session) -> tuple[UUID, str]:
    payout_id = add_approved_payout(session)
    attempt = open_attempt(session, payout_id)
    session.commit()
    assert attempt is not None
    return payout_id, attempt.reference_id


@pytest.mark.parametrize("token", [None, "", "wrong-token"])
def test_webhook_with_bad_token_is_refused_and_not_stored(
    session: Session, token: str | None
) -> None:
    provider_payout_id = f"po-{uuid4()}"
    assert post_webhook(webhook_body("unknown-1", provider_payout_id), token) == 401
    assert stored_events(session, provider_payout_id) == 0


def test_duplicate_webhook_is_stored_once(session: Session) -> None:
    _payout_id, reference_id = open_reference(session)
    provider_payout_id = f"po-{uuid4()}"
    body = webhook_body(reference_id, provider_payout_id)
    assert [post_webhook(body) for _ in range(3)] == [200, 200, 200]
    assert stored_events(session, provider_payout_id) == 1


def test_unreadable_webhook_is_refused() -> None:
    assert post_webhook('{"event": "v3_payout.succeeded"}') == 400


def test_unknown_payout_is_a_problem_response(session: Session) -> None:
    response = signed_in_client(session, "reader").get(f"/v1/payouts/{uuid4()}")
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert "check the id" in response.json()["detail"]


def test_ledger_entries_route_lists_entries_with_lines(session: Session) -> None:
    payout_id, _reference_id = open_reference(session)
    client = signed_in_client(session, "reader")
    entries = client.get("/v1/ledger/entries", params={"payout_id": str(payout_id)}).json()
    assert [entry["event"] for entry in entries] == ["reserved"]
    assert [line["account_code"] for line in entries[0]["lines"]] == [
        "utang_usaha",
        "kliring_payout",
    ]


def test_v1_routes_need_a_signed_in_user() -> None:
    response = TestClient(api).get(f"/v1/payouts/{uuid4()}")
    assert response.status_code == 401
    assert "POST /v1/sessions" in response.json()["detail"]


def test_an_unknown_or_expired_token_is_refused() -> None:
    client = TestClient(api, headers={"Authorization": "Bearer made-up-token"})
    response = client.get(f"/v1/payouts/{uuid4()}")
    assert response.status_code == 401
    assert response.json()["title"] == "Session expired"


def test_readyz_checks_the_database() -> None:
    assert TestClient(api).get("/readyz").json() == {"status": "ready"}
