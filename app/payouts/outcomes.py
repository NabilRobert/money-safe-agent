"""What a provider status means for a payout: keep waiting, succeeded, failed, reversed,
or a person must look (02, §5).

The rule that matters most: anything this table doesn't know goes to manual_review,
never to success. A new status or failure code from Xendit stops the payout until a
person has checked it at the provider.
"""

from dataclasses import dataclass
from typing import Final, Literal

from app.providers.xendit_schemas import FailureCode, ProviderStatus

OutcomeKind = Literal["waiting", "in_flight", "succeeded", "failed", "reversed", "manual_review"]

# Every status except FAILED, whose failure code decides. A status missing here is
# unknown and goes to manual_review.
KIND_BY_STATUS: Final[dict[ProviderStatus, OutcomeKind]] = {
    # Accepted but not yet with the bank: the payout stays submitted.
    "ACCEPTED": "waiting",
    "PENDING_COMPLIANCE_ASSESSMENT": "waiting",
    "ROUTING": "waiting",
    "READY": "waiting",
    "LOCKED": "waiting",
    "REQUESTED": "in_flight",
    "SUCCEEDED": "succeeded",
    "REVERSED": "reversed",
    # Ended without money moving.
    "REJECTED": "failed",
    "COMPLIANCE_REJECTED": "failed",
    "EXPIRED": "failed",
    "CANCELLED": "failed",
}
# Xendit's advice (02, §5): retry these later, as a new attempt.
RETRYABLE_CODES: Final[frozenset[FailureCode]] = frozenset(
    {"TEMPORARY_TRANSFER_ERROR", "INSUFFICIENT_BALANCE"}
)
# Never retried automatically: the next attempt would fail the same way, or pay someone
# it shouldn't.
FINAL_CODES: Final[frozenset[FailureCode]] = frozenset(
    {
        "INVALID_DESTINATION",
        "ACCOUNT_NAME_MISMATCH",
        "DESTINATION_MAXIMUM_LIMIT",
        "TRANSFER_ERROR",
        "REJECTED_BY_CHANNEL",
    }
)

# Sanctions screening stopped the payout, at the sender's side or the recipient's. Xendit
# doesn't describe these codes; a retry can't clear them, and a person must find out why.
SCREENING_CODES: Final[frozenset[FailureCode]] = frozenset({"SLS_SENDER", "SLS_RECIPIENT"})


@dataclass(frozen=True)
class ProviderOutcome:
    """What one provider status means for the attempt it is about."""

    kind: OutcomeKind
    is_retryable: bool = False  # Only for "failed": may a new attempt be opened?
    # Why a person must look, for "manual_review"; empty otherwise.
    review_reason: str = ""


def classify(status: str, failure_code: str | None) -> ProviderOutcome:
    """Read one provider status (and failure code) as an outcome for the attempt."""
    if status == "FAILED":
        return _classify_failure(failure_code)
    # A loop rather than `KIND_BY_STATUS.get(status)`: `status` is any text the provider
    # sent, and the table's keys are typed as the statuses we know.
    for known_status, kind in KIND_BY_STATUS.items():
        if known_status == status:
            return ProviderOutcome(kind)
    return ProviderOutcome("manual_review", review_reason=f"unknown provider status {status}")


def _classify_failure(failure_code: str | None) -> ProviderOutcome:
    if failure_code in RETRYABLE_CODES:
        return ProviderOutcome("failed", is_retryable=True)
    if failure_code in FINAL_CODES:
        return ProviderOutcome("failed")
    if failure_code in SCREENING_CODES:
        reason = f"sanctions screening stopped it ({failure_code}): check at the provider"
        return ProviderOutcome("manual_review", review_reason=reason)
    return ProviderOutcome("manual_review", review_reason=f"unknown failure code {failure_code}")
