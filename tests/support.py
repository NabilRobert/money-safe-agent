"""Helpers the tests share: a synthetic approved payout, and reading the ledger back.

All data is made up: "CONTOH" (example) names and account numbers no bank issues.
"""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ledger.tables import EntryLine, JournalEntry
from app.payouts.hand_entry import HandEnteredPayout, insert_approved_payout

# The worked example in 02, §2: Rp11.100.000 invoiced, Rp200.000 PPh 23 withheld.
EXAMPLE_AMOUNT = 10_900_000


def example_payout(amount: int = EXAMPLE_AMOUNT) -> HandEnteredPayout:
    return HandEnteredPayout(
        supplier_name="CV Contoh Sinar Abadi",
        bank_bic="CENAIDJA",
        account_number="0000123456",
        account_holder_name="CV CONTOH SINAR ABADI",
        amount=amount,
        description="CONTOH INV-001",
        drafted_by="sari",
        approved_by="budi",
    )


def add_approved_payout(session: Session, amount: int = EXAMPLE_AMOUNT) -> UUID:
    payout_id = insert_approved_payout(session, example_payout(amount))
    session.commit()
    return payout_id


def account_balances(session: Session, payout_id: UUID) -> dict[str, int]:
    """Debits minus credits per account, for one payout's entries."""
    rows = session.execute(
        select(EntryLine.account_code, func.sum(EntryLine.debit - EntryLine.credit))
        .join(JournalEntry, JournalEntry.id == EntryLine.entry_id)
        .where(JournalEntry.payout_id == payout_id)
        .group_by(EntryLine.account_code)
    ).all()
    return {account: int(balance) for account, balance in rows}


def posted_events(session: Session, payout_id: UUID) -> list[str]:
    return list(
        session.scalars(
            select(JournalEntry.event)
            .where(JournalEntry.payout_id == payout_id)
            .order_by(JournalEntry.id)
        )
    )
