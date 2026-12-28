"""Matching the provider's transactions to the books, and naming each disagreement (D33).

Only comparison happens here: `run.py` reads both sides and writes the results, so each
mismatch class has a plain unit test. A transaction is matched to a payout attempt on
`reference_id`, which is `<payout id>-<attempt number>` (D22). Each side's view of the
attempt is boiled down to one state:
- the books, from the ledger events posted for the attempt;
- the provider, from the transaction's status.
"""

from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

from app.checks.flags import rupiah
from app.providers.xendit_schemas import Transaction
from app.reconcile.tables import MismatchKind

State = Literal["in_flight", "paid", "reversed", "returned"]

PROVIDER_STATES: Final[dict[str, State]] = {
    "PENDING": "in_flight",
    "SUCCESSFUL": "paid",  # What test mode reports (D32).
    "SUCCESS": "paid",  # What the docs say.
    "REVERSED": "reversed",
    "FAILED": "returned",
    "VOIDED": "returned",
}
# (books, provider) -> the class of 02, §7 that disagreement is. Books still in flight
# while the provider is final are `late_status`; any other pair is `status_mismatch`.
STATE_MISMATCHES: Final[dict[tuple[State, State], MismatchKind]] = {
    ("paid", "returned"): "booked_paid_but_failed",
    ("returned", "paid"): "paid_but_booked_failed",
    ("paid", "reversed"): "reversal_not_booked",
}
# The money has left our balance, so the fee is due (02, §5) and a second one is a
# duplicate payment.
MONEY_LEFT: Final = frozenset({"paid", "reversed"})
FEE_CHARGED = "COMPLETED"


@dataclass(frozen=True)
class AttemptBooks:
    """One payout attempt as the books record it."""

    payout_id: UUID
    attempt_number: int
    reference_id: str
    amount: int  # Whole rupiah.
    events: frozenset[str]  # The ledger events posted for it, e.g. {"reserved", "settled"}.


@dataclass(frozen=True)
class FeeTariff:
    """The fee agreed with the provider for one payout, and the VAT rate on it."""

    payout_fee: int
    vat_percent: int

    def vat(self) -> int:
        return self.payout_fee * self.vat_percent // 100


@dataclass(frozen=True)
class Finding:
    kind: MismatchKind
    reference_id: str
    payout_id: UUID | None  # None when the reference is none of ours.
    provider_transaction_id: str | None  # None when the provider has no transaction.
    detail: str


@dataclass(frozen=True)
class FeeToBook:
    payout_id: UUID
    attempt_number: int
    fee: int
    vat: int


@dataclass(frozen=True)
class Comparison:
    findings: list[Finding]
    fees_to_book: list[FeeToBook]


def books_state(events: frozenset[str]) -> State:
    if "reversed" in events:
        return "reversed"
    if "settled" in events:
        return "paid"
    if "released" in events:
        return "returned"
    return "in_flight"


def compare(
    transactions: list[Transaction],
    books_by_reference: dict[str, AttemptBooks],
    unreported: list[AttemptBooks],
    tariff: FeeTariff,
) -> Comparison:
    """Compare the period's money-out transactions with the books.

    `books_by_reference` holds every attempt that a transaction names. `unreported` are
    attempts the books show as paid that the provider has no transaction for at all.
    """
    findings = [missing_at_provider(books) for books in unreported]
    extras = duplicate_extras(transactions, books_by_reference)
    findings.extend(
        duplicate_payout(extra, books_by_reference[extra.reference_id]) for extra in extras
    )
    extra_ids = {extra.id for extra in extras}
    fees: list[FeeToBook] = []
    for transaction in transactions:
        if transaction.id in extra_ids:
            continue  # A person recovers the money; its fee is part of that case.
        books = books_by_reference.get(transaction.reference_id)
        if books is None:
            findings.append(not_in_books(transaction))
            continue
        findings.extend(compare_attempt(transaction, books, tariff))
        if is_fee_charged(transaction):
            fees.append(
                FeeToBook(
                    books.payout_id,
                    books.attempt_number,
                    transaction.fee.xendit_fee,
                    transaction.fee.value_added_tax,
                )
            )
    return Comparison(findings, fees)


def compare_attempt(
    transaction: Transaction, books: AttemptBooks, tariff: FeeTariff
) -> list[Finding]:
    """What is wrong with one matched pair; empty when they agree."""
    found: list[Finding] = []
    if transaction.amount != books.amount:
        found.append(
            finding(
                "amount_difference",
                transaction,
                books,
                f"The provider sent {rupiah(transaction.amount)}; "
                f"the payout is {rupiah(books.amount)}.",
            )
        )
    status = compare_status(transaction, books)
    if status is not None:
        found.append(status)
    if is_fee_charged(transaction) and not is_tariff(transaction, tariff):
        charged = transaction.fee.xendit_fee + transaction.fee.value_added_tax
        agreed = tariff.payout_fee + tariff.vat()
        found.append(
            finding(
                "fee_difference",
                transaction,
                books,
                f"The provider charged {rupiah(charged)} with VAT; the tariff is {rupiah(agreed)}.",
            )
        )
    return found


def compare_status(transaction: Transaction, books: AttemptBooks) -> Finding | None:
    provider = PROVIDER_STATES.get(transaction.status)
    if provider is None:
        detail = f"The provider reports {transaction.status}, a status this app doesn't know."
        return finding("unknown_provider_status", transaction, books, detail)
    ours = books_state(books.events)
    if ours == provider:
        return None
    detail = f"The books show {ours}; the provider reports {transaction.status}."
    if ours == "in_flight":
        return finding("late_status", transaction, books, detail)
    return finding(
        STATE_MISMATCHES.get((ours, provider), "status_mismatch"), transaction, books, detail
    )


def duplicate_extras(
    transactions: list[Transaction], books_by_reference: dict[str, AttemptBooks]
) -> list[Transaction]:
    """Transactions that paid a payout again. The one the books record as paid is kept;
    when none is, the earliest one is."""
    paid_by_payout: dict[UUID, list[Transaction]] = {}
    for transaction in transactions:
        books = books_by_reference.get(transaction.reference_id)
        if books is not None and PROVIDER_STATES.get(transaction.status) in MONEY_LEFT:
            paid_by_payout.setdefault(books.payout_id, []).append(transaction)
    extras: list[Transaction] = []
    for paid in paid_by_payout.values():
        paid.sort(
            key=lambda transaction: (
                not is_booked_as_paid(transaction, books_by_reference),
                transaction.created,
            )
        )
        extras.extend(paid[1:])
    return extras


def is_booked_as_paid(
    transaction: Transaction, books_by_reference: dict[str, AttemptBooks]
) -> bool:
    return books_state(books_by_reference[transaction.reference_id].events) in MONEY_LEFT


def is_fee_charged(transaction: Transaction) -> bool:
    return transaction.fee.status == FEE_CHARGED and transaction.fee.xendit_fee > 0


def is_tariff(transaction: Transaction, tariff: FeeTariff) -> bool:
    fee = transaction.fee
    return fee.xendit_fee == tariff.payout_fee and fee.value_added_tax == tariff.vat()


def finding(
    kind: MismatchKind, transaction: Transaction, books: AttemptBooks, detail: str
) -> Finding:
    return Finding(kind, transaction.reference_id, books.payout_id, transaction.id, detail)


def duplicate_payout(extra: Transaction, books: AttemptBooks) -> Finding:
    detail = (
        f"The provider paid this payout again: {rupiah(extra.amount)} in transaction "
        f"{extra.id}, status {extra.status}."
    )
    return finding("duplicate_payout", extra, books, detail)


def not_in_books(transaction: Transaction) -> Finding:
    detail = (
        f"The provider moved {rupiah(transaction.amount)} out ({transaction.type}, "
        f"{transaction.status}) under a reference this app never sent."
    )
    return Finding("not_in_books", transaction.reference_id, None, transaction.id, detail)


def missing_at_provider(books: AttemptBooks) -> Finding:
    detail = (
        f"The books show {rupiah(books.amount)} as {books_state(books.events)}; "
        "the provider has no transaction for the reference."
    )
    return Finding("missing_at_provider", books.reference_id, books.payout_id, None, detail)


def provider_money_out(transactions: list[Transaction]) -> int:
    """What the provider took out of our balance for these transactions: a paid one's
    amount and fee; only the fee for a reversed one, whose amount came back."""
    total = 0
    for transaction in transactions:
        state = PROVIDER_STATES.get(transaction.status)
        if state == "paid":
            total += transaction.net_amount
        elif state == "reversed":
            total += transaction.fee.xendit_fee + transaction.fee.value_added_tax
    return total
