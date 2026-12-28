"""The database side of sending a payout: open an attempt and record that the provider
accepted it. What happens after that is in `progress.py`. Each function runs inside the
caller's transaction.

The workflow's steps run at least once (D6), so each function must give the same result
when run again after it already committed. They do this by locking the payout row, then
checking what is already there before writing:
- `open_attempt` returns the open attempt if there is one, and opens one only for an
  approved payout;
- `record_acceptance` keeps the first provider id it was given.
The database constraints are the backstop if this code is ever wrong.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ledger.posting import post_payout_entry
from app.payouts.states import Actor, can_move
from app.payouts.tables import Payout, PayoutAttempt, PayoutStatus


class PayoutNotFoundError(LookupError):
    def __init__(self, payout_id: UUID) -> None:
        super().__init__(f"Payout {payout_id} does not exist: check the id.")


@dataclass(frozen=True)
class OpenAttempt:
    """The attempt the workflow is sending, with what it needs to send it."""

    payout_id: UUID
    attempt_number: int
    reference_id: str  # Also the idempotency key (D22).
    amount: int
    # None until the provider has accepted the attempt.
    provider_payout_id: str | None


def lock_payout(session: Session, payout_id: UUID) -> Payout:
    """The payout, locked for this transaction.

    Raises PayoutNotFoundError: the workflow only runs for payouts that exist."""
    # The row lock makes concurrent workflows for one payout take turns here.
    payout = session.get(Payout, payout_id, with_for_update=True)
    if payout is None:
        raise PayoutNotFoundError(payout_id)
    return payout


def move_payout(payout: Payout, target: PayoutStatus, actor: Actor) -> bool:
    """Make the move if the state machine allows it. Returns False when it was ignored."""
    if not can_move(payout.status, target, actor):
        return False
    payout.status = target
    payout.updated_at = datetime.now(UTC)
    return True


def _as_open_attempt(attempt: PayoutAttempt, payout: Payout) -> OpenAttempt:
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
    payout = lock_payout(session, payout_id)
    existing = session.scalar(
        select(PayoutAttempt).where(
            PayoutAttempt.payout_id == payout_id, PayoutAttempt.status == "open"
        )
    )
    if existing is not None:
        return _as_open_attempt(existing, payout)
    if payout.status != "approved":
        return None
    attempt = PayoutAttempt(
        payout_id=payout_id, attempt_number=_next_attempt_number(session, payout_id), status="open"
    )
    session.add(attempt)
    session.flush()  # Writes the row, so the ledger entry's foreign key finds it.
    post_payout_entry(session, payout_id, attempt.attempt_number, "reserved", payout.amount)
    return _as_open_attempt(attempt, payout)


def _next_attempt_number(session: Session, payout_id: UUID) -> int:
    """1 for the payout's first attempt, else one past its last."""
    last_number = session.scalar(
        select(func.max(PayoutAttempt.attempt_number)).where(PayoutAttempt.payout_id == payout_id)
    )
    if last_number is None:
        return 1
    return last_number + 1


def record_acceptance(
    session: Session, payout_id: UUID, attempt_number: int, provider_payout_id: str
) -> None:
    """Note the provider's id for the attempt and mark the payout submitted."""
    payout = lock_payout(session, payout_id)
    attempt = session.get_one(PayoutAttempt, (payout_id, attempt_number))
    if attempt.provider_payout_id is None:
        attempt.provider_payout_id = provider_payout_id
    move_payout(payout, "submitted", "provider")
