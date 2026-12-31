"""A reconciliation finding and what it is built from: an attempt as the books record
it, and one constructor per kind that needs its own sentence (D33). `matching.py`
decides which findings there are."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.checks.flags import rupiah
from app.providers.xendit_schemas import Transaction
from app.reconcile.tables import MismatchKind

State = Literal["in_flight", "paid", "reversed", "returned"]


@dataclass(frozen=True)
class AttemptBooks:
    """One payout attempt as the books record it."""

    payout_id: UUID
    attempt_number: int
    reference_id: str
    amount: int  # Whole rupiah.
    events: frozenset[str]  # The ledger events posted for it, e.g. {"reserved", "settled"}.


@dataclass(frozen=True)
class Finding:
    """One disagreement between the report and the books, as a mismatch row stores it."""

    kind: MismatchKind
    reference_id: str
    payout_id: UUID | None  # None when the reference is none of ours.
    provider_transaction_id: str | None  # None when the provider has no transaction.
    detail: str
    # Whole rupiah paid beyond what was owed; None when the finding shows none.
    overpaid: int | None = None


def books_state(events: frozenset[str]) -> State:
    """The attempt's state as its ledger events show it; the latest event wins."""
    if "reversed" in events:
        return "reversed"
    if "settled" in events:
        return "paid"
    if "released" in events:
        return "returned"
    return "in_flight"


def finding(
    kind: MismatchKind,
    transaction: Transaction,
    books: AttemptBooks,
    detail: str,
    overpaid: int | None = None,
) -> Finding:
    """A finding about a transaction matched to an attempt of ours."""
    return Finding(
        kind=kind,
        reference_id=transaction.reference_id,
        payout_id=books.payout_id,
        provider_transaction_id=transaction.id,
        detail=detail,
        overpaid=overpaid,
    )


def duplicate_payout(extra: Transaction, books: AttemptBooks, overpaid: int | None) -> Finding:
    detail = (
        f"The provider paid this payout again: {rupiah(extra.amount)} in transaction "
        f"{extra.id}, status {extra.status}."
    )
    return finding("duplicate_payout", extra, books, detail, overpaid)


def not_in_books(transaction: Transaction) -> Finding:
    detail = (
        f"The provider moved {rupiah(transaction.amount)} out ({transaction.type}, "
        f"{transaction.status}) under a reference this app never sent."
    )
    return Finding(
        kind="not_in_books",
        reference_id=transaction.reference_id,
        payout_id=None,
        provider_transaction_id=transaction.id,
        detail=detail,
    )


def missing_at_provider(books: AttemptBooks) -> Finding:
    detail = (
        f"The books show {rupiah(books.amount)} as {books_state(books.events)}; "
        "the provider has no transaction for the reference."
    )
    return Finding(
        kind="missing_at_provider",
        reference_id=books.reference_id,
        payout_id=books.payout_id,
        provider_transaction_id=None,
        detail=detail,
    )
