"""The fake bank's transaction list, shaped like what Xendit test mode returned (D33):
fees and VAT on settled payouts, a creation-time filter, and pages of at most 50."""

import time

from fastapi.testclient import TestClient

from app.providers.xendit_schemas import TransactionList
from fakebank.app import FakeBankSettings, create_app
from fakebank.scenarios import Scenario
from fakebank.timeline import Timings, plan_payout
from tests.support import new_account_number, payout_body

SETTLE_SECONDS = 0.1
EARLIEST = "2000-01-01T00:00:00.000Z"
LATEST = "2100-01-01T00:00:00.000Z"


def new_bank() -> TestClient:
    return TestClient(create_app(FakeBankSettings(settle_after_seconds=SETTLE_SECONDS)))


def send(bank: TestClient, account_number: str | None = None) -> str:
    """Send one payout and return its reference."""
    reference_id = f"{time.monotonic_ns()}-1"
    body = payout_body(reference_id, account_number=account_number or new_account_number())
    response = bank.post("/v3/payouts", json=body, headers={"idempotency-key": reference_id})
    response.raise_for_status()
    return reference_id


def listed(bank: TestClient, query: dict[str, str]) -> TransactionList:
    """The bank's transaction list for this query string."""
    response = bank.get("/transactions", params=query)
    response.raise_for_status()
    return TransactionList.model_validate_json(response.content)


def test_settled_payout_carries_the_test_mode_fee_and_vat() -> None:
    bank = new_bank()
    reference_id = send(bank)
    time.sleep(SETTLE_SECONDS * 2)
    settled = listed(bank, {"reference_id": reference_id}).data[0]
    assert (settled.fee.xendit_fee, settled.fee.value_added_tax) == (2_500, 275)
    assert settled.fee.status == "COMPLETED"
    assert settled.net_amount == settled.amount + 2_775


def test_failed_payout_is_charged_no_fee() -> None:
    bank = new_bank()
    account = new_account_number()
    failing = {"final_status": "FAILED", "failure_code": "INVALID_DESTINATION"}
    bank.put(f"/control/accounts/{account}", json={"scenarios": [failing]})
    reference_id = send(bank, account)
    time.sleep(SETTLE_SECONDS * 2)
    failed = listed(bank, {"reference_id": reference_id}).data[0]
    assert failed.status == "FAILED"
    assert failed.fee.xendit_fee == 0
    assert failed.net_amount == failed.amount


def test_transactions_are_listed_by_creation_time_newest_first() -> None:
    bank = new_bank()
    first, second = send(bank), send(bank)
    found = listed(bank, {"created[gte]": EARLIEST, "created[lte]": LATEST}).data
    assert [transaction.reference_id for transaction in found] == [second, first]
    assert listed(bank, {"created[lte]": EARLIEST}).data == []


def test_long_list_comes_in_pages_linked_by_after_id() -> None:
    bank = new_bank()
    references = {send(bank) for _ in range(3)}
    first_page = listed(bank, {"limit": "2"})
    assert first_page.has_more
    next_href = first_page.links[0].href
    assert next_href.startswith("/transactions?after_id=")
    second_page = TransactionList.model_validate_json(bank.get(next_href).content)
    assert not second_page.has_more
    found = {transaction.reference_id for transaction in first_page.data + second_page.data}
    assert found == references


def test_page_larger_than_fifty_is_refused_as_test_mode_does() -> None:
    assert new_bank().get("/transactions", params={"limit": "51"}).status_code == 422


def test_lost_webhooks_are_never_delivered() -> None:
    plan = plan_payout(
        Scenario(webhooks="lost"),
        Timings(settle_after_seconds=0.1, reverse_after_seconds=0.1, late_webhook_seconds=0.1),
    )
    assert plan.deliveries == []
