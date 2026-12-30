"""The payout state machine (03, "Payout states"): every allowed move, and who makes it.

A move that isn't in the table doesn't happen. That is how late and out-of-order provider
news is ignored: once a payout has succeeded, FAILED or REQUESTED arriving afterwards
finds no move to make. The one move back out of a final state is succeeded -> reversed,
because a bank can return money after crediting it.

Slice 2 makes the provider and workflow moves. The checker's and a person's moves are
listed so the table matches the diagram; the endpoints that make them come in later
slices (approval in slice 4, manual review exits with the review screens).
"""

from typing import Final, Literal

from app.payouts.tables import PayoutStatus

# provider: what the provider reports (polled or after a webhook).
# workflow: the payout workflow's own decision (a new attempt after a retryable failure).
# checker: the approver, who must not be the drafter (D19).
# person: someone in finance, recording who decided and why.
Actor = Literal["provider", "workflow", "checker", "person"]

TRANSITIONS: Final[dict[tuple[PayoutStatus, PayoutStatus], Actor]] = {
    ("drafted", "flagged"): "workflow",  # A deterministic check failed.
    ("flagged", "drafted"): "person",
    ("drafted", "approved"): "checker",
    ("drafted", "rejected"): "checker",
    ("flagged", "rejected"): "person",
    ("approved", "submitted"): "provider",  # Provider ACCEPTED the attempt.
    ("submitted", "in_flight"): "provider",  # REQUESTED: with the bank.
    # Not drawn in 03, but a poll can miss REQUESTED and see SUCCEEDED first.
    ("submitted", "succeeded"): "provider",
    ("submitted", "failed"): "provider",
    ("in_flight", "succeeded"): "provider",
    ("in_flight", "failed"): "provider",
    ("succeeded", "reversed"): "provider",
    ("failed", "approved"): "workflow",  # New attempt, if the failure code allows.
    # The provider refused the attempt, or was down for longer than a payout may wait.
    ("approved", "manual_review"): "provider",
    ("submitted", "manual_review"): "provider",  # Unknown status or code.
    ("in_flight", "manual_review"): "provider",
    ("manual_review", "succeeded"): "person",  # Confirmed at the provider.
    ("manual_review", "failed"): "person",
    ("manual_review", "approved"): "person",  # Opens a new attempt.
}

# States in which the workflow is waiting on the provider for the open attempt.
WAITING_STATES: Final[frozenset[PayoutStatus]] = frozenset({"submitted", "in_flight"})


def can_move(current: str, target: PayoutStatus, actor: Actor) -> bool:
    """Whether `actor` may move a payout from `current` to `target`."""
    # `current` is a str because it comes from the database row; an unknown value is
    # simply not in the table.
    for (source, destination), allowed_actor in TRANSITIONS.items():
        if source == current and destination == target:
            return allowed_actor == actor
    return False
