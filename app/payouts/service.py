"""Reading payouts for the API: one payout with its flags, attempts and ledger entries;
the queue; and a payout's decisions. The trace id comes in a later slice (docs/api.md).
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ledger.service import EntryView, list_entries
from app.payouts.tables import Payout, PayoutAttempt, PayoutDecision, PayoutFlag, ReviewVerdict

QUEUE_LIMIT: Final = 200  # A day's packs at the volumes in 01; older ones by status filter.


class AttemptView(BaseModel):
    attempt_number: int
    reference_id: str
    status: str
    provider_payout_id: str | None  # None until the provider accepted the attempt.


class FlagView(BaseModel):
    id: int
    code: str
    reason: str
    resolved_by: str | None  # The three resolution fields are None while the flag is open.
    resolution_note: str | None
    resolved_at: datetime | None


class DecisionView(BaseModel):
    decision: str
    decided_by: str
    reason: str | None  # Always set for a rejection; optional for an approval.
    draft_version: int
    decided_at: datetime


class ReviewView(BaseModel):
    """A verdict that took the payout out of manual_review (D35)."""

    id: int
    attempt_number: int  # The attempt the verdict closed.
    verdict: ReviewVerdict
    reason: str
    decided_by: str
    decided_at: datetime


class PayoutSummary(BaseModel):
    id: UUID
    supplier_name: str
    amount: int  # Whole rupiah.
    invoice_number: str | None  # None for a payout entered by hand, with no invoice.
    pack_id: UUID | None  # The pack it was drafted from; None for one entered by hand.
    status: str
    drafted_by: str
    draft_version: int


class PayoutView(BaseModel):
    id: UUID
    supplier_name: str
    account_number: str  # Always the supplier record's account (D26).
    amount: int  # Whole rupiah.
    withholding: int  # PPh 23 kept back from the invoice total.
    description: str
    invoice_number: str | None  # None for a payout entered by hand.
    pack_id: UUID | None  # The pack it was drafted from; None for one entered by hand.
    draft_version: int
    status: str
    review_reason: str | None  # Why it is in manual_review; None if it never went there.
    drafted_by: str
    approved_by: str | None  # None while it waits for a checker.
    flags: list[FlagView]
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
    flags = session.scalars(
        select(PayoutFlag).where(PayoutFlag.payout_id == payout_id).order_by(PayoutFlag.id)
    ).all()
    return PayoutView(
        id=payout.id,
        supplier_name=payout.supplier_name,
        account_number=payout.account_number,
        amount=payout.amount,
        withholding=payout.withholding,
        description=payout.description,
        invoice_number=payout.invoice_number,
        pack_id=payout.pack_id,
        draft_version=payout.draft_version,
        status=payout.status,
        review_reason=payout.review_reason,
        drafted_by=payout.drafted_by,
        approved_by=payout.approved_by,
        flags=[FlagView.model_validate(flag, from_attributes=True) for flag in flags],
        attempts=[
            AttemptView.model_validate(attempt, from_attributes=True) for attempt in attempts
        ],
        ledger_entries=list_entries(session, payout_id),
    )


def list_payouts(session: Session, status: str | None) -> list[PayoutSummary]:
    """The queue, oldest first, so the longest-waiting payout is seen first."""
    query = select(Payout).order_by(Payout.created_at).limit(QUEUE_LIMIT)
    if status is not None:
        query = query.where(Payout.status == status)
    return [
        PayoutSummary.model_validate(payout, from_attributes=True)
        for payout in session.scalars(query)
    ]


def list_decisions(session: Session, payout_id: UUID) -> list[DecisionView]:
    query = (
        select(PayoutDecision)
        .where(PayoutDecision.payout_id == payout_id)
        .order_by(PayoutDecision.decided_at)
    )
    return [
        DecisionView.model_validate(decision, from_attributes=True)
        for decision in session.scalars(query)
    ]
