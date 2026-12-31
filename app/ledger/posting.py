"""Posting a payout event to the ledger, at most once.

The journal rules for a payout (02, §6) are the table below. `post_payout_entry` writes
one balanced two-line entry inside the caller's transaction. If the same (payout,
attempt, event) is already posted, it writes nothing and says so, which is what lets the
workflow's at-least-once steps run again safely. `post_fee_entry` does the same for the
provider's fee, which the nightly reconciliation reads from the provider's report.
"""

from contextlib import AbstractContextManager
from typing import Final, TypedDict
from uuid import UUID

from opentelemetry.trace import Span, SpanKind
from sqlalchemy import insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.ledger.tables import AccountCode, EntryLine, JournalEntry, LedgerEvent, PayoutEvent
from app.tracing import child_span

# True when the (payout, attempt, event) was posted before: a step ran again.
ALREADY_POSTED: Final = "money_safe.ledger.already_posted"


class EntryLineRow(TypedDict):
    entry_id: int
    account_code: AccountCode
    debit: int
    credit: int


# Event -> (debited account, credited account).
EVENT_ACCOUNTS: Final[dict[PayoutEvent, tuple[AccountCode, AccountCode]]] = {
    "reserved": (AccountCode.UTANG_USAHA, AccountCode.KLIRING_PAYOUT),
    "settled": (AccountCode.KLIRING_PAYOUT, AccountCode.SALDO_PROVIDER),
    "released": (AccountCode.KLIRING_PAYOUT, AccountCode.UTANG_USAHA),
    # The bank returned money it had credited: owed to the supplier again (02, §6). The
    # provider keeps its fee, which `post_fee_entry` books apart.
    "reversed": (AccountCode.SALDO_PROVIDER, AccountCode.UTANG_USAHA),
    # The provider paid more than was owed: the supplier now owes it back (D39).
    "overpaid": (AccountCode.PIUTANG_SUPPLIER, AccountCode.SALDO_PROVIDER),
    "recovered": (AccountCode.BANK, AccountCode.PIUTANG_SUPPLIER),
}

EVENT_DESCRIPTIONS: Final[dict[LedgerEvent, str]] = {
    "reserved": "Payout sent: amount moved to clearing",
    "settled": "Provider reported SUCCEEDED: clearing paid out",
    "released": "Provider reported FAILED: amount owed to the supplier again",
    "reversed": "Provider reported REVERSED: amount owed to the supplier again",
    "fee": "Provider's fee for the payout, from its transaction report",
    "overpaid": "Provider paid beyond the payout: owed back by the supplier",
    "recovered": "Supplier repaid the amount paid beyond the payout",
}


def post_payout_entry(
    session: Session, payout_id: UUID, attempt_number: int, event: PayoutEvent, amount: int
) -> bool:
    """Post the event's entry. Returns False when it was already posted."""
    with ledger_span(event) as span:
        entry_id = _add_entry(session, payout_id, attempt_number, event)
        span.set_attribute(ALREADY_POSTED, entry_id is None)
        if entry_id is None:
            return False
        debited, credited = EVENT_ACCOUNTS[event]
        session.execute(
            insert(EntryLine),
            [_line(entry_id, debited, debit=amount), _line(entry_id, credited, credit=amount)],
        )
    return True


def post_fee_entry(
    session: Session, payout_id: UUID, attempt_number: int, fee: int, vat: int
) -> bool:
    """Book the provider's fee and its VAT, paid out of our balance there (02, §6).
    Returns False when the attempt's fee was already booked."""
    with ledger_span("fee") as span:
        entry_id = _add_entry(session, payout_id, attempt_number, "fee")
        span.set_attribute(ALREADY_POSTED, entry_id is None)
        if entry_id is None:
            return False
        lines = [
            _line(entry_id, AccountCode.BEBAN_ADMINISTRASI_BANK, debit=fee),
            _line(entry_id, AccountCode.SALDO_PROVIDER, credit=fee + vat),
        ]
        if vat > 0:  # A line must move a positive amount.
            lines.append(_line(entry_id, AccountCode.PPN_MASUKAN, debit=vat))
        session.execute(insert(EntryLine), lines)
    return True


def ledger_span(event: LedgerEvent) -> AbstractContextManager[Span]:
    """One span per posting, in the trace of the workflow step that posts it."""
    attributes = {
        "db.system.name": "postgresql",
        "db.operation.name": "INSERT",
        "db.collection.name": JournalEntry.__tablename__,
        "money_safe.ledger.event": event,
    }
    return child_span("post ledger entry", SpanKind.CLIENT, attributes)


def _add_entry(
    session: Session, payout_id: UUID, attempt_number: int, event: LedgerEvent
) -> int | None:
    """The new entry's id; None when this (payout, attempt, event) is already posted."""
    return session.scalar(
        pg_insert(JournalEntry)
        .values(
            payout_id=payout_id,
            attempt_number=attempt_number,
            event=event,
            description=EVENT_DESCRIPTIONS[event],
        )
        .on_conflict_do_nothing(constraint="one_posting_per_attempt_event")
        .returning(JournalEntry.id)
    )


def _line(entry_id: int, account: AccountCode, debit: int = 0, credit: int = 0) -> EntryLineRow:
    return {"entry_id": entry_id, "account_code": account, "debit": debit, "credit": credit}
