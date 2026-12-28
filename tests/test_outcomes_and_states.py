"""Reading provider statuses (02, §5) and the allowed payout moves (03), without a database."""

import pytest

from app.payouts.outcomes import OutcomeKind, classify
from app.payouts.states import TRANSITIONS, can_move


@pytest.mark.parametrize(
    ("status", "failure_code", "kind", "is_retryable"),
    [
        ("ACCEPTED", None, "waiting", False),
        ("PENDING_COMPLIANCE_ASSESSMENT", None, "waiting", False),
        ("REQUESTED", None, "in_flight", False),
        ("SUCCEEDED", None, "succeeded", False),
        ("REVERSED", None, "reversed", False),
        ("REJECTED", None, "failed", False),
        ("FAILED", "TEMPORARY_TRANSFER_ERROR", "failed", True),
        ("FAILED", "INSUFFICIENT_BALANCE", "failed", True),
        ("FAILED", "INVALID_DESTINATION", "failed", False),
        ("FAILED", "ACCOUNT_NAME_MISMATCH", "failed", False),
        ("FAILED", "DESTINATION_MAXIMUM_LIMIT", "failed", False),
        ("FAILED", "TRANSFER_ERROR", "failed", False),
        ("FAILED", "A_CODE_XENDIT_ADDS_LATER", "manual_review", False),
        ("FAILED", None, "manual_review", False),
        ("ON_HOLD", None, "manual_review", False),
    ],
)
def test_provider_status_is_read_as(
    status: str, failure_code: str | None, kind: OutcomeKind, is_retryable: bool
) -> None:
    outcome = classify(status, failure_code)
    assert (outcome.kind, outcome.is_retryable) == (kind, is_retryable)


@pytest.mark.parametrize("failure_code", ["SLS_SENDER", "SLS_RECIPIENT"])
def test_sanctions_screening_stop_goes_to_a_person_with_its_reason(failure_code: str) -> None:
    outcome = classify("FAILED", failure_code)
    assert outcome.kind == "manual_review"
    assert outcome.review_reason.startswith(f"sanctions screening stopped it ({failure_code})")


def test_reversed_is_the_only_move_out_of_succeeded() -> None:
    moves_out = [target for (source, target) in TRANSITIONS if source == "succeeded"]
    assert moves_out == ["reversed"]


def test_rejected_and_reversed_are_final() -> None:
    sources = {source for (source, _target) in TRANSITIONS}
    assert "rejected" not in sources
    assert "reversed" not in sources


def test_only_a_person_leaves_manual_review() -> None:
    assert can_move("manual_review", "succeeded", "person")
    assert not can_move("manual_review", "succeeded", "provider")
    assert not can_move("manual_review", "approved", "workflow")


def test_the_provider_cannot_approve_a_draft() -> None:
    assert can_move("drafted", "approved", "checker")
    assert not can_move("drafted", "approved", "provider")
