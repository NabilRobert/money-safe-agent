"""The database side of paying out: open an attempt, record that the provider accepted
it, and finish it. Each function runs inside the caller's transaction.

The workflow's steps run at least once (D6), so each function must give the same result
when run again after it already committed. They do this by locking the payout row, then
checking what is already there before writing:
- `open_attempt` returns the open attempt if there is one, and opens one only for an
  approved payout;
- `finish_attempt` does nothing to an attempt that is already closed.
The database constraints are the backstop if this code is ever wrong.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ledger.posting import post_payout_entry
from app.payouts.tables import Payout, PayoutAttempt

# The provider results that end an attempt in slice 1. The others go to manual_review
# in slice 2; they never count as success.
FinalOutcome = Literal["SUCCEEDED", "FAILED"]


class PayoutNotFoundError(LookupError):
    def __init__(self, payout_id: UUID) -> None:
        super().__init__(f"Payout {payout_id} does not exist: check the id.")


@dataclass(frozen=True)
class OpenAttempt:
    payout_id: UUID
    attempt_number: int
    reference_id: str  # Also the idempotency key (D22).
    amount: int
    # None until the provider has accepted the attempt.
    provider_payout_id: str | None


def _lock_payout(session: Session, payout_id: UUID) -> Payout:
    # The row lock makes concurrent workflows for one payout take turns here.
    payout = session.get(Payout, payout_id, with_for_update=True)
    if payout is None:
        raise PayoutNotFoundError(payout_id)
    return payout


def _describe(attempt: PayoutAttempt, payout: Payout) -> OpenAttempt:
    return OpenAttempt(
        payout_id=attempt.payout_id,
        attempt_number=attempt.attempt_number,
        reference_id=attempt.reference_id,
        amount=payout.amount,
        provider_payout_id=attempt.provider_payout_id,
    )


def open_attempt(session: Session, payout_id: UUID) -> OpenAttempt | None:
    """The payout's open attempt, opening one and reserving its amount if needed.

    Returns None when the payout can't be paid now: it already succeeded or failed, or
    it isn't approved.
    """
    payout = _lock_payout(session, payout_id)
    existing = session.scalar(
        select(PayoutAttempt).where(
            PayoutAttempt.payout_id == payout_id, PayoutAttempt.status == "open"
        )
    )
    if existing is not None:
        return _describe(existing, payout)
    if payout.status != "approved":
        return None
    last_number = session.scalar(
        select(func.max(PayoutAttempt.attempt_number)).where(PayoutAttempt.payout_id == payout_id)
    )
    attempt = PayoutAttempt(
        payout_id=payout_id, attempt_number=(last_number or 0) + 1, status="open"
    )
    session.add(attempt)
    session.flush()  # Writes the row, so the ledger entry's foreign key finds it.
    post_payout_entry(session, payout_id, attempt.attempt_number, "reserved", payout.amount)
    return _describe(attempt, payout)


def record_acceptance(
    session: Session, payout_id: UUID, attempt_number: int, provider_payout_id: str
) -> None:
    """Note the provider's id for the attempt and mark the payout submitted."""
    payout = _lock_payout(session, payout_id)
    attempt = session.get_one(PayoutAttempt, (payout_id, attempt_number))
    if attempt.provider_payout_id is None:
        attempt.provider_payout_id = provider_payout_id
    if payout.status == "approved":
        payout.status = "submitted"
        payout.updated_at = datetime.now(UTC)


def finish_attempt(
    session: Session, payout_id: UUID, attempt_number: int, outcome: FinalOutcome
) -> str:
    """Settle or release the attempt's amount and close it. Returns the payout's status."""
    payout = _lock_payout(session, payout_id)
    attempt = session.get_one(PayoutAttempt, (payout_id, attempt_number))
    if attempt.status != "open":
        return payout.status
    succeeded = outcome == "SUCCEEDED"
    event = "settled" if succeeded else "released"
    post_payout_entry(session, payout_id, attempt_number, event, payout.amount)
    attempt.status = "succeeded" if succeeded else "failed"
    attempt.closed_at = datetime.now(UTC)
    payout.status = attempt.status
    payout.updated_at = datetime.now(UTC)
    return payout.status
