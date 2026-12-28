"""The fake bank's failure modes (slice 2), each chosen per account through its control route."""

import time
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from fakebank.app import FakeBankSettings, create_app
from fakebank.scenarios import Scenario, is_same_name
from fakebank.timeline import (
    WIB,
    StatusChange,
    plan_deliveries,
    waits_for_next_business_day,
)
from tests.support import new_account_number, payout_body

SETTLE_SECONDS = 0.2
QUEUED_SECONDS = 5.0
RTGS_AMOUNT = 300_000_000  # Above Rp250 juta, so it goes by RTGS.
BIFAST_AMOUNT = 10_900_000
CHRISTMAS = date(2026, 12, 25)  # A Friday.
CHANGES = [
    StatusChange(0.0, "ACCEPTED"),
    StatusChange(1.0, "SUCCEEDED"),
    StatusChange(2.0, "REVERSED"),
]


def bank_with(account: str, *scenarios: Scenario, holder_name: str | None = None) -> TestClient:
    settings = FakeBankSettings(
        settle_after_seconds=SETTLE_SECONDS,
        reverse_after_seconds=SETTLE_SECONDS,
        queued_settle_seconds=QUEUED_SECONDS,
        accept_timeout_seconds=0.3,
    )
    bank = TestClient(create_app(settings))
    setup = {
        "holder_name": holder_name,
        "scenarios": [scenario.model_dump() for scenario in scenarios],
    }
    bank.put(f"/control/accounts/{account}", json=setup).raise_for_status()
    return bank


def status_after(bank: TestClient, payout_id: str, seconds: float) -> str:
    time.sleep(seconds)
    return bank.get(f"/v3/payouts/{payout_id}").json()["status"]


def test_server_error_comes_first_then_the_payout_is_accepted() -> None:
    account = new_account_number()
    bank = bank_with(account, Scenario(accept_fault="server_error"))
    body = payout_body("ref-500-1", account_number=account)
    assert bank.post("/v3/payouts", json=body).status_code == 500
    assert bank.get("/transactions", params={"reference_id": "ref-500-1"}).json()["data"] == []
    assert bank.post("/v3/payouts", json=body).json()["status"] == "ACCEPTED"


def test_timeout_after_accept_replies_late_but_has_accepted() -> None:
    account = new_account_number()
    bank = bank_with(account, Scenario(accept_fault="timeout_after_accept"))
    started = time.monotonic()
    bank.post("/v3/payouts", json=payout_body("ref-slow-1", account_number=account))
    assert time.monotonic() - started >= 0.3
    found = bank.get("/transactions", params={"reference_id": "ref-slow-1"}).json()["data"]
    assert len(found) == 1


def test_wrong_holder_name_fails_with_account_name_mismatch() -> None:
    account = new_account_number()
    bank = bank_with(account, Scenario(), holder_name="PT CONTOH LAIN")
    created = bank.post("/v3/payouts", json=payout_body("ref-name-1", account_number=account))
    time.sleep(SETTLE_SECONDS + 0.1)
    payout = bank.get(f"/v3/payouts/{created.json()['payout_id']}").json()
    assert (payout["status"], payout["failure_code"]) == ("FAILED", "ACCOUNT_NAME_MISMATCH")


def test_name_check_ignores_case_and_spacing() -> None:
    assert is_same_name("CV Contoh  Sinar ABADI", "cv CONTOH sinar abadi")
    assert not is_same_name("CV CONTOH SINAR ABADI", "CV CONTOH SINAR")


def test_scenarios_are_taken_in_order_and_the_last_repeats() -> None:
    account = new_account_number()
    failing = Scenario(final_status="FAILED", failure_code="TEMPORARY_TRANSFER_ERROR")
    bank = bank_with(account, failing, Scenario())
    ids: list[str] = []
    for number in range(3):
        body = payout_body(f"ref-order-{number}", account_number=account)
        ids.append(bank.post("/v3/payouts", json=body).json()["payout_id"])
    time.sleep(SETTLE_SECONDS + 0.1)
    statuses = [bank.get(f"/v3/payouts/{payout_id}").json()["status"] for payout_id in ids]
    assert statuses == ["FAILED", "SUCCEEDED", "SUCCEEDED"]


def test_reversal_reports_succeeded_then_reversed() -> None:
    account = new_account_number()
    bank = bank_with(account, Scenario(final_status="REVERSED"))
    created = bank.post("/v3/payouts", json=payout_body("ref-rev-1", account_number=account))
    payout_id = created.json()["payout_id"]
    assert status_after(bank, payout_id, SETTLE_SECONDS + 0.05) == "SUCCEEDED"
    assert status_after(bank, payout_id, SETTLE_SECONDS) == "REVERSED"


@pytest.mark.parametrize(
    ("amount", "accepted_at", "is_queued"),
    [
        (RTGS_AMOUNT, datetime(2026, 12, 28, 15, 0, tzinfo=WIB), True),  # After 14:00.
        (RTGS_AMOUNT, datetime(2026, 12, 28, 13, 59, tzinfo=WIB), False),
        (RTGS_AMOUNT, datetime(2026, 12, 25, 9, 0, tzinfo=WIB), True),  # Holiday.
        (RTGS_AMOUNT, datetime(2026, 12, 26, 9, 0, tzinfo=WIB), True),  # Saturday.
        (BIFAST_AMOUNT, datetime(2026, 12, 25, 15, 0, tzinfo=WIB), False),  # BI-FAST: 24/7.
    ],
)
def test_rtgs_payout_waits_for_the_next_business_day(
    amount: int, accepted_at: datetime, is_queued: bool
) -> None:
    assert waits_for_next_business_day(amount, accepted_at, {CHRISTMAS}) is is_queued


def test_rtgs_payout_after_cutoff_stays_accepted_past_the_normal_settle_time() -> None:
    after_cutoff = datetime(2026, 12, 28, 15, 0, tzinfo=WIB)
    settings = FakeBankSettings(
        settle_after_seconds=SETTLE_SECONDS, queued_settle_seconds=QUEUED_SECONDS
    )
    bank = TestClient(create_app(settings, clock=lambda: after_cutoff))
    created = bank.post("/v3/payouts", json=payout_body("ref-rtgs-1", amount=RTGS_AMOUNT))
    assert status_after(bank, created.json()["payout_id"], SETTLE_SECONDS + 0.1) == "ACCEPTED"


def test_duplicate_delivery_sends_each_webhook_three_times() -> None:
    deliveries = plan_deliveries(CHANGES, "duplicate", late_seconds=0)
    assert [delivery.event for delivery in deliveries] == ["v3_payout.succeeded"] * 3 + [
        "v3_payout.reversed"
    ] * 3


def test_out_of_order_delivery_sends_the_newest_first() -> None:
    deliveries = plan_deliveries(CHANGES, "out_of_order", late_seconds=0)
    assert [delivery.event for delivery in deliveries] == [
        "v3_payout.reversed",
        "v3_payout.succeeded",
    ]
    assert deliveries[0].after_seconds >= CHANGES[-1].after_seconds


def test_late_delivery_comes_after_the_status_changed() -> None:
    deliveries = plan_deliveries(CHANGES, "late", late_seconds=10)
    assert [delivery.after_seconds for delivery in deliveries] == [11.0, 12.0]
