"""Entering an approved payout by hand: the only way in until the agent and the approval
screen arrive (slices 4 and 5), and the way to run the stack end to end without AI.

The payout row is written already approved, by two named people. The database's
maker-checker constraint refuses it if they are the same person (D19).
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.payouts.tables import Payout


@dataclass(frozen=True)
class HandEnteredPayout:
    """A payout typed in by hand (`money-safe create-payout`), already approved."""

    supplier_name: str
    bank_bic: str
    account_number: str
    account_holder_name: str
    street_address: str
    city: str
    amount: int  # Whole rupiah.
    description: str
    drafted_by: str
    approved_by: str


def insert_approved_payout(session: Session, entry: HandEnteredPayout) -> UUID:
    payout = Payout(
        supplier_name=entry.supplier_name,
        bank_bic=entry.bank_bic,
        account_number=entry.account_number,
        account_holder_name=entry.account_holder_name,
        street_address=entry.street_address,
        city=entry.city,
        amount=entry.amount,
        description=entry.description,
        status="approved",
        drafted_by=entry.drafted_by,
        approved_by=entry.approved_by,
    )
    session.add(payout)
    session.flush()
    return payout.id
