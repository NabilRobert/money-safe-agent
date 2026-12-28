"""The fake bank's happy path and its idempotency rules, which follow Xendit's docs.
Its failure modes are in test_fakebank_failures.py."""

import time

from fastapi.testclient import TestClient

from app.providers.xendit_schemas import TransactionList
from fakebank.app import FakeBankSettings, create_app
from tests.support import payout_body

REFERENCE_ID = "11111111-2222-3333-4444-555555555555-1"
PAYOUT_BODY = payout_body(REFERENCE_ID)


def test_payout_is_accepted_then_reports_succeeded() -> None:
    bank = TestClient(create_app(FakeBankSettings(settle_after_seconds=0.2)))
    accepted = bank.post("/v3/payouts", json=PAYOUT_BODY, headers={"idempotency-key": "k1"})
    assert accepted.json()["status"] == "ACCEPTED"
    time.sleep(0.3)
    later = bank.get(f"/v3/payouts/{accepted.json()['payout_id']}")
    assert later.json()["status"] == "SUCCEEDED"


def test_same_key_and_body_returns_the_first_payout() -> None:
    bank = TestClient(create_app(FakeBankSettings(settle_after_seconds=0)))
    first = bank.post("/v3/payouts", json=PAYOUT_BODY, headers={"idempotency-key": "k1"})
    again = bank.post("/v3/payouts", json=PAYOUT_BODY, headers={"idempotency-key": "k1"})
    assert again.json()["payout_id"] == first.json()["payout_id"]


def test_same_key_with_different_body_is_refused() -> None:
    bank = TestClient(create_app(FakeBankSettings(settle_after_seconds=0)))
    bank.post("/v3/payouts", json=PAYOUT_BODY, headers={"idempotency-key": "k1"})
    changed = {**PAYOUT_BODY, "description": "CONTOH INV-002"}
    response = bank.post("/v3/payouts", json=changed, headers={"idempotency-key": "k1"})
    assert response.status_code == 409
    assert response.json()["error_code"] == "DUPLICATE_ERROR"


def test_payout_is_found_by_reference_id() -> None:
    bank = TestClient(create_app(FakeBankSettings(settle_after_seconds=0)))
    created = bank.post("/v3/payouts", json=PAYOUT_BODY).json()
    found = bank.get("/transactions", params={"reference_id": REFERENCE_ID})
    assert [transaction["product_id"] for transaction in found.json()["data"]] == [
        created["payout_id"]
    ]


def test_routing_type_xendit_does_not_have_is_refused() -> None:
    """Xendit names a domestic bank by routing type SWIFT; "SWIFT_BIC" is not one of its
    values, and the fake bank refuses it as real test mode would."""
    bank = TestClient(create_app(FakeBankSettings(settle_after_seconds=0)))
    body = payout_body(REFERENCE_ID, routing_type="SWIFT_BIC")
    assert bank.post("/v3/payouts", json=body).status_code == 422


def test_settled_payout_is_still_found_by_reference_id() -> None:
    """Test mode reports a settled payout's transaction as SUCCESSFUL, a status Xendit's
    docs don't list; the lookup before a retry must still read it."""
    bank = TestClient(create_app(FakeBankSettings(settle_after_seconds=0)))
    created = bank.post("/v3/payouts", json=PAYOUT_BODY).json()
    found = bank.get("/transactions", params={"reference_id": REFERENCE_ID})
    transactions = TransactionList.model_validate_json(found.content).data
    assert [(transaction.product_id, transaction.status) for transaction in transactions] == [
        (created["payout_id"], "SUCCESSFUL")
    ]
