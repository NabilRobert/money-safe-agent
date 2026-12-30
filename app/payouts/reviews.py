"""Taking a payout out of manual_review: a person's verdict after checking the provider
(03, "Payout states"; D35).

A payout lands in manual_review with its attempt still open and the money reserved in
Kliring Payout: the provider sent a status or code this app doesn't know, never answered,
or refused the attempt. Someone looks the attempt up at the provider by its
`reference_id`, then records one verdict, with a reason:
- succeeded: the provider paid it. The attempt is settled, as if the provider had said so.
- failed: it didn't, and nothing more should be sent. The reservation is released and the
  supplier is still owed.
- retry: it didn't, and it should go again. The reservation is released and the payout
  returns to approved; the caller queues a workflow that opens the next attempt.

The rules, each with its own refusal: only an approver reviews, never the payout's
drafter (D19), and only a payout in manual_review. The payout row is locked, so two
reviews of one payout take turns and the second finds it already out of manual_review.
"""

from dataclasses import dataclass
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ledger.posting import post_payout_entry
from app.ledger.tables import PayoutEvent
from app.payouts.approvals import locked_payout
from app.payouts.attempts import move_payout
from app.payouts.progress import close_attempt
from app.payouts.tables import (
    AttemptStatus,
    Payout,
    PayoutAttempt,
    PayoutReview,
    PayoutStatus,
    ReviewVerdict,
)
from app.people.tables import User
from app.refusal import Refusal

# What each verdict does: the payout's new status, the open attempt's, and the ledger
# event that settles or releases the reserved money.
VERDICT_MOVES: Final[dict[ReviewVerdict, tuple[PayoutStatus, AttemptStatus, PayoutEvent]]] = {
    "succeeded": ("succeeded", "succeeded", "settled"),
    "failed": ("failed", "failed", "released"),
    "retry": ("approved", "failed", "released"),
}


@dataclass(frozen=True)
class Verdict:
    """What the reviewer decided, and what the provider showed them."""

    outcome: ReviewVerdict
    reason: str


def review(
    session: Session, payout_id: UUID, person: User, verdict: Verdict, key: str | None
) -> PayoutReview:
    """Apply the verdict and record it. A repeated request with the same key returns the
    first review instead of a refusal."""
    earlier = replayed_review(session, key, payout_id, verdict.outcome)
    if earlier is not None:
        return earlier
    if not verdict.reason.strip():
        raise Refusal(422, "Reason required", "Say what the provider showed.")
    if person.role != "approver":
        raise Refusal(403, "Not an approver", "Only an approver can review a payout.")
    payout = locked_payout(session, payout_id)
    if payout.drafted_by == person.username:
        raise Refusal(403, "Drafter can't review", "Someone who didn't draft it must review it.")
    if payout.status != "manual_review":
        raise Refusal(409, "Payout not in manual review", f"The payout is {payout.status}.")
    attempt = open_attempt_of(session, payout)
    apply_verdict(session, payout, attempt, verdict.outcome)
    row = PayoutReview(
        payout_id=payout.id,
        attempt_number=attempt.attempt_number,
        verdict=verdict.outcome,
        reason=verdict.reason,
        decided_by=person.username,
        idempotency_key=key,
    )
    session.add(row)
    session.flush()
    return row


def apply_verdict(
    session: Session, payout: Payout, attempt: PayoutAttempt, verdict: ReviewVerdict
) -> None:
    payout_status, attempt_status, event = VERDICT_MOVES[verdict]
    if not move_payout(payout, payout_status, "person"):
        # The state machine allows every verdict from manual_review; this is a bug guard.
        raise Refusal(409, "Payout can't move", f"{payout.status} can't become {payout_status}.")
    close_attempt(attempt, attempt_status)
    post_payout_entry(session, payout.id, attempt.attempt_number, event, payout.amount)


def open_attempt_of(session: Session, payout: Payout) -> PayoutAttempt:
    """The attempt manual_review left open; a payout always enters it with one."""
    attempt = session.scalars(
        select(PayoutAttempt).where(
            PayoutAttempt.payout_id == payout.id, PayoutAttempt.status == "open"
        )
    ).first()
    if attempt is None:
        raise Refusal(409, "No open attempt", "The payout has no attempt left to decide on.")
    return attempt


def replayed_review(
    session: Session, key: str | None, payout_id: UUID, verdict: ReviewVerdict
) -> PayoutReview | None:
    """The review an earlier request with this Idempotency-Key made, if any."""
    if key is None:
        return None
    query = select(PayoutReview).where(PayoutReview.idempotency_key == key)
    earlier = session.scalars(query).first()
    if earlier is None:
        return None
    if earlier.payout_id != payout_id or earlier.verdict != verdict:
        raise Refusal(409, "Idempotency key reused", "That key was used for another request.")
    return earlier
