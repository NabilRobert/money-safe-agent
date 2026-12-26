"""Reading the ledger back, for the API and for tests. Read only: posting is in posting.py."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ledger.tables import EntryLine, JournalEntry


class LineView(BaseModel):
    account_code: str
    debit: int  # Whole rupiah.
    credit: int


class EntryView(BaseModel):
    id: int
    payout_id: UUID
    attempt_number: int
    event: str
    description: str
    posted_at: datetime
    lines: list[LineView]


def list_entries(session: Session, payout_id: UUID) -> list[EntryView]:
    """One payout's entries, oldest first, each with its lines."""
    entries = session.scalars(
        select(JournalEntry).where(JournalEntry.payout_id == payout_id).order_by(JournalEntry.id)
    ).all()
    lines = session.scalars(
        select(EntryLine)
        .where(EntryLine.entry_id.in_([entry.id for entry in entries]))
        .order_by(EntryLine.id)
    ).all()
    lines_by_entry: dict[int, list[LineView]] = {entry.id: [] for entry in entries}
    for line in lines:
        lines_by_entry[line.entry_id].append(
            LineView(account_code=line.account_code, debit=line.debit, credit=line.credit)
        )
    return [
        EntryView(
            id=entry.id,
            payout_id=entry.payout_id,
            attempt_number=entry.attempt_number,
            event=entry.event,
            description=entry.description,
            posted_at=entry.posted_at,
            lines=lines_by_entry[entry.id],
        )
        for entry in entries
    ]
