"""Payout attempts (D22): keys, the one-open-attempt rule, and settling or releasing once."""

from dataclasses import replace
from uuid import UUID

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.payouts.attempts import finish_attempt, open_attempt
from app.payouts.hand_entry import insert_approved_payout
from app.payouts.tables import PayoutAttempt
from tests.support import EXAMPLE_AMOUNT, account_balances, add_approved_payout, example_payout


def open_first_attempt(session: Session) -> UUID:
    payout_id = add_approved_payout(session)
    open_attempt(session, payout_id)
    session.commit()
    return payout_id


def test_attempt_reference_id_is_payout_id_and_attempt_number(session: Session) -> None:
    payout_id = add_approved_payout(session)
    attempt = open_attempt(session, payout_id)
    assert attempt is not None
    assert attempt.reference_id == f"{payout_id}-1"


def test_opening_an_attempt_reserves_the_amount(session: Session) -> None:
    payout_id = open_first_attempt(session)
    assert account_balances(session, payout_id) == {
        "utang_usaha": EXAMPLE_AMOUNT,
        "kliring_payout": -EXAMPLE_AMOUNT,
    }


def test_opening_again_returns_the_open_attempt(session: Session) -> None:
    payout_id = open_first_attempt(session)
    again = open_attempt(session, payout_id)
    assert again is not None
    assert again.attempt_number == 1


def test_second_open_attempt_is_refused_by_database(session: Session) -> None:
    payout_id = open_first_attempt(session)
    session.add(PayoutAttempt(payout_id=payout_id, attempt_number=2, status="open"))
    with pytest.raises(IntegrityError, match="one_open_attempt_per_payout"):
        session.commit()


def test_drafter_cannot_approve_own_payout(session: Session) -> None:
    own_approval = replace(example_payout(), drafted_by="sari", approved_by="sari")
    with pytest.raises(IntegrityError, match="maker_checker"):
        insert_approved_payout(session, own_approval)


def test_failed_attempt_releases_the_reserved_amount(session: Session) -> None:
    payout_id = open_first_attempt(session)
    status = finish_attempt(session, payout_id, 1, "FAILED")
    session.commit()
    assert status == "failed"
    assert account_balances(session, payout_id) == {"utang_usaha": 0, "kliring_payout": 0}


def test_finishing_an_attempt_twice_posts_once(session: Session) -> None:
    payout_id = open_first_attempt(session)
    finish_attempt(session, payout_id, 1, "SUCCEEDED")
    second = finish_attempt(session, payout_id, 1, "FAILED")
    session.commit()
    assert second == "succeeded"
    assert account_balances(session, payout_id) == {
        "utang_usaha": EXAMPLE_AMOUNT,
        "kliring_payout": 0,
        "saldo_provider": -EXAMPLE_AMOUNT,
    }


def test_succeeded_payout_opens_no_new_attempt(session: Session) -> None:
    payout_id = open_first_attempt(session)
    finish_attempt(session, payout_id, 1, "SUCCEEDED")
    session.commit()
    assert open_attempt(session, payout_id) is None
