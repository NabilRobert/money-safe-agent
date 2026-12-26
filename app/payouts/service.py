"""Reading a payout for the API: the payout, its attempts and its ledger entries.

Later slices add the draft, the checks and the trace id here (docs/api.md).
"""

from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ledger.service import EntryView, list_entries
from app.payouts.tables import Payout, PayoutAttempt


class AttemptView(BaseModel):
    attempt_number: int
    reference_id: str
    status: str
    provider_payout_id: str | None  # None until the provider accepted the attempt.


class PayoutView(BaseModel):
    id: UUID
    supplier_name: str
    amount: int  # Whole rupiah.
    description: str
    status: str
    review_reason: str | None  # Why it is in manual_review; None if it never went there.
    drafted_by: str
    approved_by: str | None  # None while it waits for a checker.
    attempts: list[AttemptView]
    ledger_entries: list[EntryView]


def read_payout(session: Session, payout_id: UUID) -> PayoutView | None:
    """The payout as the API shows it; None if there is no such payout."""
    payout = session.get(Payout, payout_id)
    if payout is None:
        return None
    attempts = session.scalars(
        select(PayoutAttempt)
        .where(PayoutAttempt.payout_id == payout_id)
        .order_by(PayoutAttempt.attempt_number)
    ).all()
    return PayoutView(
        id=payout.id,
        supplier_name=payout.supplier_name,
        amount=payout.amount,
        description=payout.description,
        status=payout.status,
        review_reason=payout.review_reason,
        drafted_by=payout.drafted_by,
        approved_by=payout.approved_by,
        attempts=[AttemptView.model_validate(a, from_attributes=True) for a in attempts],
        ledger_entries=list_entries(session, payout_id),
    )
