"""The matching rules, one mismatch class per test (D33): no database, no provider."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Final

from app.providers.xendit_schemas import Transaction, TransactionFee
from app.reconcile.findings import AttemptBooks
from app.reconcile.matching import (
    Comparison,
    FeeTariff,
    FeeToBook,
    compare,
    provider_money_out,
)

AMOUNT: Final = 10_900_000
TARIFF: Final = FeeTariff(payout_fee=2_500, vat_percent=11)
FEE_CHARGED: Final = TransactionFee(xendit_fee=2_500, value_added_tax=275, status="COMPLETED")
NO_FEE_YET: Final = TransactionFee(xendit_fee=0, value_added_tax=0, status="PENDING")
SENT_AT: Final = datetime(2026, 12, 27, 3, 0, tzinfo=UTC)
PAID: Final = frozenset({"reserved", "settled"})
RETURNED: Final = frozenset({"reserved", "released"})
IN_FLIGHT: Final = frozenset({"reserved"})
REVERSED: Final = frozenset({"reserved", "settled", "reversed"})


def books(
    events: frozenset[str], attempt_number: int = 1, payout_id: uuid.UUID | None = None
) -> AttemptBooks:
    """One attempt as the books record it; a new payout unless `payout_id` names one."""
    payout = uuid.uuid4() if payout_id is None else payout_id
    return AttemptBooks(
        payout_id=payout,
        attempt_number=attempt_number,
        reference_id=f"{payout}-{attempt_number}",
        amount=AMOUNT,
        events=events,
    )


def transaction(
    reference_id: str,
    status: str = "SUCCESSFUL",
    fee: TransactionFee = FEE_CHARGED,
    amount: int = AMOUNT,
    minutes_later: int = 0,
) -> Transaction:
    charged = fee.xendit_fee + fee.value_added_tax if fee.status == "COMPLETED" else 0
    return Transaction(
        id=f"txn_{uuid.uuid4()}",
        type="DISBURSEMENT",
        product_id=f"po-{uuid.uuid4()}",
        reference_id=reference_id,
        status=status,
        cashflow="MONEY_OUT",
        amount=amount,
        net_amount=amount + charged,
        fee=fee,
        created=SENT_AT + timedelta(minutes=minutes_later),
        updated=SENT_AT + timedelta(minutes=minutes_later + 3),
    )


def compare_one(attempt: AttemptBooks, provider: Transaction) -> Comparison:
    return compare([provider], {attempt.reference_id: attempt}, [], TARIFF)


def kinds(comparison: Comparison) -> list[str]:
    return [found.kind for found in comparison.findings]


def test_paid_payout_booked_as_paid_matches() -> None:
    attempt = books(PAID)
    assert kinds(compare_one(attempt, transaction(attempt.reference_id))) == []


def test_charged_fee_of_a_matched_payout_is_booked() -> None:
    attempt = books(PAID)
    comparison = compare_one(attempt, transaction(attempt.reference_id))
    assert comparison.fees_to_book == [FeeToBook(attempt.payout_id, 1, 2_500, 275)]


def test_fee_not_yet_charged_is_not_booked() -> None:
    attempt = books(IN_FLIGHT)
    comparison = compare_one(attempt, transaction(attempt.reference_id, "PENDING", NO_FEE_YET))
    assert kinds(comparison) == []
    assert comparison.fees_to_book == []


def test_same_reference_paid_twice_is_a_duplicate() -> None:
    attempt = books(PAID)
    first = transaction(attempt.reference_id)
    again = transaction(attempt.reference_id, minutes_later=5)
    comparison = compare([first, again], {attempt.reference_id: attempt}, [], TARIFF)
    assert kinds(comparison) == ["duplicate_payout"]
    assert comparison.findings[0].provider_transaction_id == again.id


def overpaid_of(comparison: Comparison) -> list[int | None]:
    return [found.overpaid for found in comparison.findings]


def test_a_second_payment_is_overpaid_by_its_whole_amount() -> None:
    attempt = books(PAID)
    twice = [transaction(attempt.reference_id), transaction(attempt.reference_id)]
    comparison = compare(twice, {attempt.reference_id: attempt}, [], TARIFF)
    assert overpaid_of(comparison) == [AMOUNT]


def test_only_the_excess_of_a_larger_payment_is_overpaid() -> None:
    attempt = books(PAID)
    comparison = compare_one(attempt, transaction(attempt.reference_id, amount=AMOUNT + 1_000))
    assert overpaid_of(comparison) == [1_000]


def test_a_smaller_payment_has_nothing_to_recover() -> None:
    attempt = books(PAID)
    comparison = compare_one(attempt, transaction(attempt.reference_id, amount=AMOUNT - 1_000))
    assert overpaid_of(comparison) == [None]


def test_a_reversed_second_payment_has_nothing_to_recover() -> None:
    attempt = books(PAID)
    second = transaction(attempt.reference_id, status="REVERSED", minutes_later=5)
    twice = [transaction(attempt.reference_id), second]
    comparison = compare(twice, {attempt.reference_id: attempt}, [], TARIFF)
    assert overpaid_of(comparison) == [None]


def test_failed_attempt_the_provider_paid_after_all_is_a_duplicate_of_the_retry() -> None:
    first = books(RETURNED, attempt_number=1)
    retry = books(PAID, attempt_number=2, payout_id=first.payout_id)
    first_paid = transaction(first.reference_id)
    comparison = compare(
        [first_paid, transaction(retry.reference_id, minutes_later=60)],
        {first.reference_id: first, retry.reference_id: retry},
        [],
        TARIFF,
    )
    assert kinds(comparison) == ["duplicate_payout"]
    assert comparison.findings[0].provider_transaction_id == first_paid.id


def test_reversal_the_books_missed_is_reported() -> None:
    attempt = books(PAID)
    assert kinds(compare_one(attempt, transaction(attempt.reference_id, "REVERSED"))) == [
        "reversal_not_booked"
    ]


def test_booked_reversal_matches_and_its_fee_is_still_booked() -> None:
    attempt = books(REVERSED)
    comparison = compare_one(attempt, transaction(attempt.reference_id, "REVERSED"))
    assert kinds(comparison) == []
    assert len(comparison.fees_to_book) == 1


def test_fee_other_than_the_tariff_is_reported() -> None:
    attempt = books(PAID)
    dearer = TransactionFee(xendit_fee=5_000, value_added_tax=550, status="COMPLETED")
    comparison = compare_one(attempt, transaction(attempt.reference_id, fee=dearer))
    assert kinds(comparison) == ["fee_difference"]
    assert "Rp5.550" in comparison.findings[0].detail
    assert "Rp2.775" in comparison.findings[0].detail


def test_amount_other_than_the_payout_is_reported() -> None:
    attempt = books(PAID)
    comparison = compare_one(attempt, transaction(attempt.reference_id, amount=AMOUNT + 1))
    assert kinds(comparison) == ["amount_difference"]


def test_payout_booked_as_paid_that_failed_is_reported() -> None:
    attempt = books(PAID)
    failed = transaction(attempt.reference_id, "FAILED", NO_FEE_YET)
    assert kinds(compare_one(attempt, failed)) == ["booked_paid_but_failed"]


def test_payout_paid_while_the_books_show_it_failed_is_reported() -> None:
    attempt = books(RETURNED)
    assert kinds(compare_one(attempt, transaction(attempt.reference_id))) == [
        "paid_but_booked_failed"
    ]


def test_final_status_the_books_have_not_caught_up_with_is_late() -> None:
    attempt = books(IN_FLIGHT)
    assert kinds(compare_one(attempt, transaction(attempt.reference_id))) == ["late_status"]


def test_books_paid_while_the_provider_is_still_pending_is_a_status_mismatch() -> None:
    attempt = books(PAID)
    pending = transaction(attempt.reference_id, "PENDING", NO_FEE_YET)
    assert kinds(compare_one(attempt, pending)) == ["status_mismatch"]


def test_status_the_app_does_not_know_is_reported() -> None:
    attempt = books(PAID)
    assert kinds(compare_one(attempt, transaction(attempt.reference_id, "ON_HOLD"))) == [
        "unknown_provider_status"
    ]


def test_money_out_under_a_reference_this_app_never_sent_is_not_in_books() -> None:
    stranger = transaction("dashboard-payout-1")
    comparison = compare([stranger], {}, [], TARIFF)
    assert kinds(comparison) == ["not_in_books"]
    assert comparison.findings[0].payout_id is None
    assert comparison.fees_to_book == []


def test_paid_attempt_the_provider_has_no_record_of_is_missing() -> None:
    attempt = books(PAID)
    comparison = compare([], {}, [attempt], TARIFF)
    assert kinds(comparison) == ["missing_at_provider"]
    assert comparison.findings[0].provider_transaction_id is None


def test_money_out_counts_a_paid_payout_with_its_fee_and_only_the_fee_of_a_reversal() -> None:
    paid = transaction("a-1")
    reversed_payout = transaction("b-1", "REVERSED")
    failed = transaction("c-1", "FAILED", NO_FEE_YET)
    assert provider_money_out([paid, reversed_payout, failed]) == AMOUNT + 2_775 + 2_775
