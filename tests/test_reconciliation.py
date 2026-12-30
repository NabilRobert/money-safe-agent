"""Slice 7's "done when": a seeded duplicate, a seeded reversal and a fee difference each
show up in the reconciliation report (D33).

Payouts are paid by the real workflow (DBOS in this process) through a fake bank of
this module's own, so the period's report holds only these payouts. Then one run
checks them against the ledger.
"""

import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

import httpx
import pytest
from dbos import DBOS
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_sessionmaker
from app.ledger.tables import AccountCode
from app.payouts.attempts import open_attempt
from app.payouts.progress import send_to_manual_review
from app.payouts.workflow import pay_payout
from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import Transaction
from app.reconcile.matching import FeeTariff
from app.reconcile.period import ReportPeriod
from app.reconcile.run import RunResult, reconcile_period
from app.reconcile.tables import ReconciliationMismatch
from app.settings import get_settings
from fakebank.app import create_app
from tests.conftest import fakebank_settings_for
from tests.servers import serve_in_thread
from tests.support import (
    EXAMPLE_AMOUNT,
    account_balances,
    add_approved_payout,
    new_account_number,
    payout_body,
    posted_events,
    set_up_account,
    signed_in_client,
    wait_for_status,
)

pytestmark = pytest.mark.usefixtures("dbos_launched")

TARIFF: Final = FeeTariff(payout_fee=2_500, vat_percent=11)
FEE_WITH_VAT: Final = 2_775
DEARER_FEE: Final = 5_000
DEARER_FEE_WITH_VAT: Final = 5_550
# Long enough for the fake bank (settle 0.3 s) to finish.
SETTLE_WAIT_SECONDS: Final = 1.0
# How long after paying this module's fake bank reverses. The suite's 0.3 s let a busy
# machine's workflow first see "reversed", not "succeeded".
REVERSE_AFTER_SECONDS: Final = 3.0
REVERSAL_WAIT_SECONDS: Final = REVERSE_AFTER_SECONDS + SETTLE_WAIT_SECONDS
RETRY_SETTLE_WAIT: Final = 10.0


@dataclass(frozen=True)
class SeededDay:
    """The four payouts paid for the day, the first run over it, and its period."""

    clean: UUID
    duplicate: UUID
    reversal: UUID
    dearer: UUID
    result: RunResult
    period: ReportPeriod


@pytest.fixture(scope="module")
def own_fakebank(api_url: str) -> Iterator[str]:
    """A fake bank for this module alone, which the workflow pays meanwhile."""
    settings = fakebank_settings_for(api_url)
    slower = settings.model_copy(update={"reverse_after_seconds": REVERSE_AFTER_SECONDS})
    with serve_in_thread(create_app(slower)) as url:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("PROVIDER_BASE_URL", url)
            get_settings.cache_clear()
            yield url
        get_settings.cache_clear()


def pay(session: Session, fakebank_url: str, scenario: dict[str, str | int]) -> tuple[UUID, str]:
    """Pay a new payout to an account with this scenario; returns (id, account number)."""
    account = new_account_number()
    set_up_account(fakebank_url, account, [scenario])
    payout_id = add_approved_payout(session, account_number=account)
    assert DBOS.start_workflow(pay_payout, str(payout_id)).get_result() == "succeeded"
    return payout_id, account


def pay_again_with_a_new_key(fakebank_url: str, payout_id: UUID, account: str) -> None:
    """What a retry without the first idempotency key does: the bank pays it twice."""
    response = httpx.post(
        f"{fakebank_url}/v3/payouts",
        json=payout_body(f"{payout_id}-1", account_number=account),
        headers={"idempotency-key": str(uuid.uuid4())},
    )
    response.raise_for_status()


class ReportListsNothing(XenditClient):
    """As if the period's payouts were all created at the provider after it ended."""

    def list_transactions(self, starts_at: datetime, ends_before: datetime) -> list[Transaction]:  # noqa: ARG002 - the period doesn't matter here.
        return []


class ProviderHasNoRecord(ReportListsNothing):
    def find_transaction(self, reference_id: str) -> Transaction | None:  # noqa: ARG002
        return None


def run(period: ReportPeriod, client_type: type[XenditClient] = XenditClient) -> RunResult:
    client = client_type(get_settings())
    try:
        return reconcile_period(get_sessionmaker(), client, period, TARIFF)
    finally:
        client.close()


@pytest.fixture(scope="module")
def seeded_day(dbos_launched: None, own_fakebank: str) -> SeededDay:  # noqa: ARG001 - DBOS runs the workflows.
    starts_at = datetime.now(UTC) - timedelta(seconds=1)
    with get_sessionmaker()() as session:
        clean, _ = pay(session, own_fakebank, {})
        duplicate, account = pay(session, own_fakebank, {})
        pay_again_with_a_new_key(own_fakebank, duplicate, account)
        # The reversal's webhook never arrives, so only the report shows it.
        reversal, _ = pay(session, own_fakebank, {"final_status": "REVERSED", "webhooks": "lost"})
        dearer, _ = pay(session, own_fakebank, {"payout_fee": DEARER_FEE})
    time.sleep(REVERSAL_WAIT_SECONDS)
    period = ReportPeriod(starts_at=starts_at, ends_before=datetime.now(UTC) + timedelta(seconds=1))
    return SeededDay(
        clean=clean,
        duplicate=duplicate,
        reversal=reversal,
        dearer=dearer,
        result=run(period),
        period=period,
    )


def kinds_by_payout(result: RunResult) -> dict[UUID | None, list[str]]:
    found: dict[UUID | None, list[str]] = {}
    for finding in result.findings:
        found.setdefault(finding.payout_id, []).append(finding.kind)
    return found


def test_seeded_duplicate_reversal_and_fee_difference_each_show_up(seeded_day: SeededDay) -> None:
    assert kinds_by_payout(seeded_day.result) == {
        seeded_day.duplicate: ["duplicate_payout"],
        seeded_day.reversal: ["reversal_not_booked"],
        seeded_day.dearer: ["fee_difference"],
    }


def test_mismatches_are_stored_with_their_run(seeded_day: SeededDay, session: Session) -> None:
    stored = session.scalars(
        select(ReconciliationMismatch.kind).where(
            ReconciliationMismatch.run_id == seeded_day.result.run_id
        )
    ).all()
    assert sorted(stored) == ["duplicate_payout", "fee_difference", "reversal_not_booked"]


def test_balance_check_differs_by_the_duplicate_less_the_unbooked_reversal(
    seeded_day: SeededDay,
) -> None:
    result = seeded_day.result
    paid_once = EXAMPLE_AMOUNT + FEE_WITH_VAT
    # Clean, duplicate twice, the reversal's fee alone, and the dearer payout.
    assert result.provider_money_out == (
        3 * paid_once + FEE_WITH_VAT + EXAMPLE_AMOUNT + DEARER_FEE_WITH_VAT
    )
    # The books count the duplicate once and the reversal as still paid.
    assert result.books_money_out == 3 * paid_once + EXAMPLE_AMOUNT + DEARER_FEE_WITH_VAT
    assert result.provider_money_out - result.books_money_out == paid_once - EXAMPLE_AMOUNT


def test_each_charged_fee_is_booked_with_its_vat(seeded_day: SeededDay, session: Session) -> None:
    assert seeded_day.result.fees_booked == 4
    assert posted_events(session, seeded_day.clean) == ["reserved", "settled", "fee"]
    balances = account_balances(session, seeded_day.clean)
    assert balances[AccountCode.BEBAN_ADMINISTRASI_BANK] == 2_500
    assert balances[AccountCode.PPN_MASUKAN] == 275


def test_running_the_same_period_again_books_no_fee_twice(seeded_day: SeededDay) -> None:
    again = run(seeded_day.period)
    assert again.fees_booked == 0
    assert again.books_money_out == seeded_day.result.books_money_out
    kinds_again = sorted(finding.kind for finding in again.findings)
    assert kinds_again == sorted(finding.kind for finding in seeded_day.result.findings)


def test_paid_payout_listed_in_another_days_report_is_not_missing(seeded_day: SeededDay) -> None:
    assert run(seeded_day.period, ReportListsNothing).findings == []


def test_paid_payout_the_provider_has_no_record_of_is_missing(seeded_day: SeededDay) -> None:
    found = kinds_by_payout(run(seeded_day.period, ProviderHasNoRecord))
    paid_in_books = [seeded_day.clean, seeded_day.duplicate, seeded_day.reversal, seeded_day.dearer]
    assert found == {payout_id: ["missing_at_provider"] for payout_id in paid_in_books}


def test_a_retried_payout_whose_first_attempt_paid_on_an_earlier_day_is_a_duplicate(
    session: Session, own_fakebank: str
) -> None:
    """A reviewer says "retry" of an attempt the provider had paid. The period checked
    holds only the second payment, so the first is found by looking it up (D38)."""
    account = new_account_number()
    set_up_account(own_fakebank, account, [{}])
    payout_id = add_approved_payout(session, account_number=account)
    open_attempt(session, payout_id)
    send_to_manual_review(session, payout_id, "sending failed: the provider answered HTTP 503")
    session.commit()
    pay_again_with_a_new_key(own_fakebank, payout_id, account)  # Attempt 1 did arrive.
    time.sleep(SETTLE_WAIT_SECONDS)
    starts_at = datetime.now(UTC)
    client = signed_in_client(session, "rina")
    verdict = {"verdict": "retry", "reason": "Dashboard: reference not found"}
    client.post(f"/v1/payouts/{payout_id}/reviews", json=verdict).raise_for_status()
    assert wait_for_status(session, payout_id, "succeeded", RETRY_SETTLE_WAIT) == "succeeded"
    time.sleep(SETTLE_WAIT_SECONDS)
    period = ReportPeriod(starts_at=starts_at, ends_before=datetime.now(UTC) + timedelta(seconds=1))
    assert kinds_by_payout(run(period)) == {payout_id: ["duplicate_payout"]}
