"""Booking money owed back by a supplier, and its return (D39).

A recovery starts from a reconciliation finding, so the amount is the provider's report's,
never typed in: a second payment of a payout, or more than the payout's amount. It posts
Dr Piutang Supplier, Cr Saldo Provider. When the supplier sends the money back, a
repayment posts Dr Bank, Cr Piutang Supplier. Only an approver does either.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ledger.posting import post_payout_entry
from app.ledger.tables import PayoutEvent
from app.payouts.approvals import locked_payout
from app.payouts.tables import PayoutAttempt
from app.payouts.trace import trace_context_of_payout
from app.people.tables import User
from app.reconcile.tables import ReconciliationMismatch
from app.recovery.tables import Recovery, RecoveryRepayment
from app.refusal import Refusal
from app.tracing import PAYOUT_ID, span_under


class RecoveryView(BaseModel):
    id: int
    payout_id: UUID
    attempt_number: int
    mismatch_id: int
    amount: int  # Whole rupiah.
    reason: str
    opened_by: str
    opened_at: datetime
    # The three below are None while the money is still owed.
    repayment_note: str | None
    received_by: str | None
    received_at: datetime | None


def open_recovery(session: Session, mismatch_id: int, person: User, reason: str) -> RecoveryView:
    """Book what the finding shows as paid beyond the payout as owed back."""
    require_approver_and_words(person, reason)
    found = session.get(ReconciliationMismatch, mismatch_id)
    if found is None:
        raise Refusal(404, "Not found", f"No mismatch has id {mismatch_id}.")
    if found.overpaid is None or found.payout_id is None:
        raise Refusal(409, "Nothing to recover", f"A {found.kind} shows no money paid twice.")
    locked_payout(session, found.payout_id)  # Two requests for one payout take turns.
    attempt = session.scalars(
        select(PayoutAttempt).where(PayoutAttempt.reference_id == found.reference_id)
    ).one()
    refuse_a_second_recovery(session, attempt)
    recovery = Recovery(
        payout_id=attempt.payout_id,
        attempt_number=attempt.attempt_number,
        mismatch_id=found.id,
        amount=overpaid_under_reference(session, found),
        reason=reason,
        opened_by=person.username,
    )
    session.add(recovery)
    session.flush()
    post(session, recovery, "overpaid")
    return view_of(recovery, None)


def record_repayment(session: Session, recovery_id: int, person: User, note: str) -> RecoveryView:
    """The supplier sent the whole amount back to our bank account."""
    require_approver_and_words(person, note)
    recovery = session.get(Recovery, recovery_id, with_for_update=True)
    if recovery is None:
        raise Refusal(404, "Not found", f"No recovery has id {recovery_id}.")
    if session.get(RecoveryRepayment, recovery_id) is not None:
        raise Refusal(409, "Already repaid", "This recovery's money is already booked as back.")
    repayment = RecoveryRepayment(recovery_id=recovery.id, note=note, received_by=person.username)
    session.add(repayment)
    session.flush()
    post(session, recovery, "recovered")
    return view_of(recovery, repayment)


def list_recoveries(session: Session) -> list[RecoveryView]:
    """Every recovery, newest first."""
    rows = session.execute(
        select(Recovery, RecoveryRepayment)
        .outerjoin(RecoveryRepayment, RecoveryRepayment.recovery_id == Recovery.id)
        .order_by(Recovery.id.desc())
    )
    return [view_of(recovery, repayment) for recovery, repayment in rows]


def require_approver_and_words(person: User, words: str) -> None:
    if not words.strip():
        raise Refusal(422, "Reason required", "Say what you saw.")
    if person.role != "approver":
        raise Refusal(403, "Not an approver", "Only an approver can book a recovery.")


def refuse_a_second_recovery(session: Session, attempt: PayoutAttempt) -> None:
    earlier = session.scalar(
        select(Recovery.id).where(
            Recovery.payout_id == attempt.payout_id,
            Recovery.attempt_number == attempt.attempt_number,
        )
    )
    if earlier is not None:
        raise Refusal(409, "Already booked", f"Recovery {earlier} already covers this attempt.")


def overpaid_under_reference(session: Session, found: ReconciliationMismatch) -> int:
    """Everything the finding's run saw paid beyond the payout under its reference: three
    payments of one reference are two findings and one recovery."""
    total = session.scalar(
        select(func.sum(ReconciliationMismatch.overpaid)).where(
            ReconciliationMismatch.run_id == found.run_id,
            ReconciliationMismatch.reference_id == found.reference_id,
        )
    )
    # `found.overpaid` is set, so the sum has a row. Postgres sums a bigint into a numeric.
    return int(total or 0)


def post(session: Session, recovery: Recovery, event: PayoutEvent) -> None:
    """The recovery's ledger entry, in the payout's trace."""
    traceparent = trace_context_of_payout(session, recovery.payout_id)
    attributes = {PAYOUT_ID: str(recovery.payout_id)}
    with span_under(f"book {event}", traceparent, attributes=attributes):
        post_payout_entry(
            session, recovery.payout_id, recovery.attempt_number, event, recovery.amount
        )


def view_of(recovery: Recovery, repayment: RecoveryRepayment | None) -> RecoveryView:
    return RecoveryView(
        id=recovery.id,
        payout_id=recovery.payout_id,
        attempt_number=recovery.attempt_number,
        mismatch_id=recovery.mismatch_id,
        amount=recovery.amount,
        reason=recovery.reason,
        opened_by=recovery.opened_by,
        opened_at=recovery.opened_at,
        repayment_note=repayment.note if repayment else None,
        received_by=repayment.received_by if repayment else None,
        received_at=repayment.received_at if repayment else None,
    )
