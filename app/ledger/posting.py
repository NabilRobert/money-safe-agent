"""Posting a payout event to the ledger, at most once.

The journal rules for a payout (02, §6) are the table below. `post_payout_entry` writes
one balanced two-line entry inside the caller's transaction. If the same (payout,
attempt, event) is already posted, it writes nothing and says so, which is what lets the
workflow's at-least-once steps run again safely.
"""

from typing import Final
from uuid import UUID

from sqlalchemy import insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.ledger.tables import AccountCode, EntryLine, JournalEntry, LedgerEvent

# Event -> (debited account, credited account).
EVENT_ACCOUNTS: Final[dict[LedgerEvent, tuple[AccountCode, AccountCode]]] = {
    "reserved": (AccountCode.UTANG_USAHA, AccountCode.KLIRING_PAYOUT),
    "settled": (AccountCode.KLIRING_PAYOUT, AccountCode.SALDO_PROVIDER),
    "released": (AccountCode.KLIRING_PAYOUT, AccountCode.UTANG_USAHA),
    # The bank returned money it had credited: owed to the supplier again (02, §6). The
    # provider keeps its fee, which is booked apart (slice 7).
    "reversed": (AccountCode.SALDO_PROVIDER, AccountCode.UTANG_USAHA),
}

EVENT_DESCRIPTIONS: Final[dict[LedgerEvent, str]] = {
    "reserved": "Payout sent: amount moved to clearing",
    "settled": "Provider reported SUCCEEDED: clearing paid out",
    "released": "Provider reported FAILED: amount owed to the supplier again",
    "reversed": "Provider reported REVERSED: amount owed to the supplier again",
}


def post_payout_entry(
    session: Session, payout_id: UUID, attempt_number: int, event: LedgerEvent, amount: int
) -> bool:
    """Post the event's entry. Returns False when it was already posted."""
    entry_id = session.scalar(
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
    if entry_id is None:
        return False
    debited, credited = EVENT_ACCOUNTS[event]
    session.execute(
        insert(EntryLine),
        [
            {"entry_id": entry_id, "account_code": debited, "debit": amount, "credit": 0},
            {"entry_id": entry_id, "account_code": credited, "debit": 0, "credit": amount},
        ],
    )
    return True
