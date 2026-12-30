"""Applying what the provider says about an attempt: the payout state machine at work.

Both the payout workflow (polling) and the provider-event workflow (after a webhook) call
`apply_provider_outcome`, often for the same news, sometimes at the same moment, and in
any order. That is safe because:
- the payout row is locked, so the two take turns;
- a move the state machine doesn't allow is ignored (`states.py`), so a stale FAILED
  after SUCCEEDED changes nothing;
- each ledger event posts at most once per attempt (`app/ledger/posting.py`).
"""

import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.ledger.posting import post_payout_entry
from app.payouts.attempts import lock_payout, move_payout
from app.payouts.outcomes import ProviderOutcome
from app.payouts.tables import AttemptStatus, Payout, PayoutAttempt

logger = logging.getLogger(__name__)


def apply_provider_outcome(
    session: Session,
    payout_id: UUID,
    attempt_number: int,
    outcome: ProviderOutcome,
    max_attempts: int,
) -> str:
    """Move the payout and post to the ledger as the outcome requires. Returns its status."""
    payout = lock_payout(session, payout_id)
    attempt = session.get_one(PayoutAttempt, (payout_id, attempt_number))
    if attempt.status == "succeeded" and outcome.kind == "reversed":
        _reverse(session, payout, attempt)
    elif attempt.status == "open":
        _progress_open_attempt(session, payout, attempt, outcome, max_attempts)
    else:
        logger.info("Ignored %s for closed attempt %s", outcome.kind, attempt.reference_id)
    return payout.status


def send_to_manual_review(session: Session, payout_id: UUID, reason: str) -> str:
    """Stop the payout for a person to check at the provider. Returns its status."""
    payout = lock_payout(session, payout_id)
    if move_payout(payout, "manual_review", "provider"):
        payout.review_reason = reason
    return payout.status


def _progress_open_attempt(
    session: Session,
    payout: Payout,
    attempt: PayoutAttempt,
    outcome: ProviderOutcome,
    max_attempts: int,
) -> None:
    if outcome.kind == "waiting":
        return
    if outcome.kind == "in_flight":
        move_payout(payout, "in_flight", "provider")
    elif outcome.kind == "manual_review":
        send_to_manual_review(session, payout.id, outcome.review_reason)
    elif outcome.kind == "failed":
        _fail(
            session, payout, attempt, is_retryable=outcome.is_retryable, max_attempts=max_attempts
        )
    else:  # succeeded or reversed: either way the money reached the bank.
        has_succeeded = _succeed(session, payout, attempt)
        if has_succeeded and outcome.kind == "reversed":
            # The first news we saw was REVERSED: the money reached the bank and came
            # back, so the ledger records both.
            _reverse(session, payout, attempt)


def _succeed(session: Session, payout: Payout, attempt: PayoutAttempt) -> bool:
    """Settle the attempt. Returns False when the payout can't move to succeeded."""
    if not move_payout(payout, "succeeded", "provider"):
        return False
    close_attempt(attempt, "succeeded")
    post_payout_entry(session, payout.id, attempt.attempt_number, "settled", payout.amount)
    return True


def _fail(
    session: Session,
    payout: Payout,
    attempt: PayoutAttempt,
    *,
    is_retryable: bool,
    max_attempts: int,
) -> None:
    if not move_payout(payout, "failed", "provider"):
        return
    close_attempt(attempt, "failed")
    post_payout_entry(session, payout.id, attempt.attempt_number, "released", payout.amount)
    if is_retryable and attempt.attempt_number < max_attempts:
        # Back to approved, so the workflow opens the next attempt with a new key (D22).
        move_payout(payout, "approved", "workflow")


def close_attempt(attempt: PayoutAttempt, status: AttemptStatus) -> None:
    """Mark the attempt finished with this status, now."""
    attempt.status = status
    attempt.closed_at = datetime.now(UTC)


def _reverse(session: Session, payout: Payout, attempt: PayoutAttempt) -> None:
    if not move_payout(payout, "reversed", "provider"):
        return
    attempt.status = "reversed"
    post_payout_entry(session, payout.id, attempt.attempt_number, "reversed", payout.amount)
