"""The books' side of the reconciliation: payout attempts with the ledger events posted
for each, and the books' total for the balance check (D33). Read only, inside the
caller's transaction; the fees are posted through `app/ledger/posting.py`.
"""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import Select, func, select, tuple_
from sqlalchemy.orm import Session

from app.ledger.tables import AccountCode, EntryLine, JournalEntry
from app.payouts.tables import Payout, PayoutAttempt
from app.reconcile.matching import MONEY_LEFT, AttemptBooks, books_state
from app.reconcile.period import ReportPeriod


def attempts_named(session: Session, reference_ids: Iterable[str]) -> dict[str, AttemptBooks]:
    """The attempts these references name, whenever they were sent."""
    wanted = set(reference_ids)
    if not wanted:
        return {}
    rows = session.execute(_attempts().where(PayoutAttempt.reference_id.in_(wanted)))
    found = _with_events(session, [_attempt(*row) for row in rows])
    return {books.reference_id: books for books in found}


def attempts_paid_in(session: Session, period: ReportPeriod) -> list[AttemptBooks]:
    """Attempts sent in the period that the books show as paid or reversed."""
    rows = session.execute(
        _attempts().where(
            PayoutAttempt.opened_at >= period.starts_at,
            PayoutAttempt.opened_at < period.ends_before,
        )
    )
    found = _with_events(session, [_attempt(*row) for row in rows])
    return [books for books in found if books_state(books.events) in MONEY_LEFT]


def books_money_out(session: Session, attempts: Iterable[AttemptBooks]) -> int:
    """What the books show as having left our balance at the provider for these
    attempts: the Saldo Provider credits less its debits, fees included."""
    keys = {(books.payout_id, books.attempt_number) for books in attempts}
    if not keys:
        return 0
    total = session.scalar(
        select(func.coalesce(func.sum(EntryLine.credit - EntryLine.debit), 0))
        .join(JournalEntry, JournalEntry.id == EntryLine.entry_id)
        .where(
            EntryLine.account_code == AccountCode.SALDO_PROVIDER,
            tuple_(JournalEntry.payout_id, JournalEntry.attempt_number).in_(keys),
        )
    )
    return int(total or 0)


def _attempts() -> Select[UUID, int, str, int]:
    return select(
        PayoutAttempt.payout_id,
        PayoutAttempt.attempt_number,
        PayoutAttempt.reference_id,
        Payout.amount,
    ).join(Payout, Payout.id == PayoutAttempt.payout_id)


def _attempt(payout_id: UUID, attempt_number: int, reference_id: str, amount: int) -> AttemptBooks:
    return AttemptBooks(payout_id, attempt_number, reference_id, amount, frozenset())


def _with_events(session: Session, attempts: list[AttemptBooks]) -> list[AttemptBooks]:
    """The same attempts, each with the ledger events posted for it."""
    keys = {(books.payout_id, books.attempt_number) for books in attempts}
    if not keys:
        return []
    events: dict[tuple[UUID, int], set[str]] = {key: set() for key in keys}
    rows = session.execute(
        select(JournalEntry.payout_id, JournalEntry.attempt_number, JournalEntry.event).where(
            tuple_(JournalEntry.payout_id, JournalEntry.attempt_number).in_(keys)
        )
    )
    for payout_id, attempt_number, event in rows:
        events[(payout_id, attempt_number)].add(event)
    return [
        AttemptBooks(
            books.payout_id,
            books.attempt_number,
            books.reference_id,
            books.amount,
            frozenset(events[(books.payout_id, books.attempt_number)]),
        )
        for books in attempts
    ]
