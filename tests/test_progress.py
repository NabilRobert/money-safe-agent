"""The state machine at work: provider news applied to an attempt, in any order, any number
of times, with the ledger posted once per event."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.payouts.attempts import open_attempt, record_acceptance
from app.payouts.outcomes import ProviderOutcome, classify
from app.payouts.progress import apply_provider_outcome, send_to_manual_review
from app.payouts.tables import Payout
from tests.support import EXAMPLE_AMOUNT, account_balances, add_approved_payout, posted_events

MAX_ATTEMPTS = 3
PAID = {"utang_usaha": EXAMPLE_AMOUNT, "kliring_payout": 0, "saldo_provider": -EXAMPLE_AMOUNT}
NOTHING_OWED_MOVED = {"utang_usaha": 0, "kliring_payout": 0}


def submitted_payout(session: Session) -> UUID:
    """An approved payout whose first attempt the provider has accepted."""
    payout_id = add_approved_payout(session)
    open_attempt(session, payout_id)
    record_acceptance(session, payout_id, 1, "po-test")
    session.commit()
    return payout_id


def apply(session: Session, payout_id: UUID, status: str, failure_code: str | None = None) -> str:
    outcome = classify(status, failure_code)
    new_status = apply_provider_outcome(session, payout_id, 1, outcome, MAX_ATTEMPTS)
    session.commit()
    return new_status


def test_requested_moves_the_payout_in_flight(session: Session) -> None:
    payout_id = submitted_payout(session)
    assert apply(session, payout_id, "REQUESTED") == "in_flight"


def test_succeeded_settles_the_reserved_amount(session: Session) -> None:
    payout_id = submitted_payout(session)
    assert apply(session, payout_id, "SUCCEEDED") == "succeeded"
    assert account_balances(session, payout_id) == PAID


def test_same_success_applied_twice_posts_once(session: Session) -> None:
    payout_id = submitted_payout(session)
    apply(session, payout_id, "SUCCEEDED")
    apply(session, payout_id, "SUCCEEDED")
    assert posted_events(session, payout_id) == ["reserved", "settled"]


def test_failed_after_succeeded_is_ignored(session: Session) -> None:
    payout_id = submitted_payout(session)
    apply(session, payout_id, "SUCCEEDED")
    assert apply(session, payout_id, "FAILED", "TRANSFER_ERROR") == "succeeded"
    assert account_balances(session, payout_id) == PAID


def test_requested_after_succeeded_is_ignored(session: Session) -> None:
    payout_id = submitted_payout(session)
    apply(session, payout_id, "SUCCEEDED")
    assert apply(session, payout_id, "REQUESTED") == "succeeded"


def test_final_failure_releases_and_is_not_retried(session: Session) -> None:
    payout_id = submitted_payout(session)
    assert apply(session, payout_id, "FAILED", "ACCOUNT_NAME_MISMATCH") == "failed"
    assert account_balances(session, payout_id) == NOTHING_OWED_MOVED
    assert open_attempt(session, payout_id) is None


def test_retryable_failure_reopens_the_payout_for_a_new_attempt(session: Session) -> None:
    payout_id = submitted_payout(session)
    assert apply(session, payout_id, "FAILED", "TEMPORARY_TRANSFER_ERROR") == "approved"
    next_attempt = open_attempt(session, payout_id)
    assert next_attempt is not None
    assert next_attempt.attempt_number == 2
    assert posted_events(session, payout_id) == ["reserved", "released", "reserved"]


def test_retryable_failure_on_the_last_attempt_stays_failed(session: Session) -> None:
    payout_id = submitted_payout(session)
    outcome = ProviderOutcome("failed", is_retryable=True)
    status = apply_provider_outcome(session, payout_id, 1, outcome, max_attempts=1)
    assert status == "failed"


def test_reversed_after_succeeded_posts_the_reversal(session: Session) -> None:
    payout_id = submitted_payout(session)
    apply(session, payout_id, "SUCCEEDED")
    assert apply(session, payout_id, "REVERSED") == "reversed"
    assert posted_events(session, payout_id) == ["reserved", "settled", "reversed"]
    assert account_balances(session, payout_id) == {
        "utang_usaha": 0,
        "kliring_payout": 0,
        "saldo_provider": 0,
    }


def test_reversed_seen_first_posts_the_settlement_then_the_reversal(session: Session) -> None:
    payout_id = submitted_payout(session)
    assert apply(session, payout_id, "REVERSED") == "reversed"
    assert posted_events(session, payout_id) == ["reserved", "settled", "reversed"]


def test_reversed_after_a_failure_is_ignored(session: Session) -> None:
    payout_id = submitted_payout(session)
    apply(session, payout_id, "FAILED", "TRANSFER_ERROR")
    assert apply(session, payout_id, "REVERSED") == "failed"
    assert posted_events(session, payout_id) == ["reserved", "released"]


def test_unknown_status_goes_to_manual_review_with_a_reason(session: Session) -> None:
    payout_id = submitted_payout(session)
    assert apply(session, payout_id, "ON_HOLD") == "manual_review"
    assert session.get_one(Payout, payout_id).review_reason == "unknown provider status ON_HOLD"
    assert posted_events(session, payout_id) == ["reserved"]


def test_manual_review_ignores_later_provider_news(session: Session) -> None:
    payout_id = submitted_payout(session)
    send_to_manual_review(session, payout_id, "checked by hand")
    session.commit()
    assert apply(session, payout_id, "SUCCEEDED") == "manual_review"
    assert posted_events(session, payout_id) == ["reserved"]
