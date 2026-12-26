"""The database itself keeps the books right, even when app code is bypassed (D7, D20).

These tests write with plain SQL, never through `app.ledger.posting`, so they prove the
rules live in Postgres.
"""

from collections.abc import Sequence
from uuid import UUID

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.db import get_engine, get_sessionmaker
from app.payouts.tables import PayoutAttempt
from tests.support import add_approved_payout

# (account code, debit, credit)
Line = tuple[str, int, int]

BALANCED: list[Line] = [("utang_usaha", 500, 0), ("kliring_payout", 0, 500)]


@pytest.fixture(scope="module")
def attempt_key(database_url: str) -> tuple[UUID, int]:  # noqa: ARG001 - needs the database.
    """A payout with one open attempt, for entries to point at."""
    with get_sessionmaker()() as session:
        payout_id = add_approved_payout(session)
        session.add(PayoutAttempt(payout_id=payout_id, attempt_number=1, status="open"))
        session.commit()
    return payout_id, 1


def insert_entry(
    connection: Connection, key: tuple[UUID, int], event: str, lines: Sequence[Line]
) -> int:
    entry_id = connection.execute(
        text(
            "INSERT INTO journal_entries (payout_id, attempt_number, event, description) "
            "VALUES (:payout_id, :attempt, :event, 'test') RETURNING id"
        ),
        {"payout_id": key[0], "attempt": key[1], "event": event},
    ).scalar_one()
    for account, debit, credit in lines:
        connection.execute(
            text(
                "INSERT INTO entry_lines (entry_id, account_code, debit, credit) "
                "VALUES (:entry_id, :account, :debit, :credit)"
            ),
            {"entry_id": entry_id, "account": account, "debit": debit, "credit": credit},
        )
    return entry_id


amounts = st.lists(st.integers(min_value=1, max_value=10**12), min_size=1, max_size=3)


@settings(max_examples=30, deadline=None)
@given(debits=amounts, credits=amounts)
def test_unbalanced_entry_is_rejected_by_database(
    attempt_key: tuple[UUID, int], debits: list[int], credits: list[int]
) -> None:
    lines = [("utang_usaha", amount, 0) for amount in debits]
    lines += [("kliring_payout", 0, amount) for amount in credits]
    if sum(debits) == sum(credits):
        lines.append(("saldo_provider", 1, 0))  # Tip a balanced draw out of balance.
    with pytest.raises(IntegrityError, match="unbalanced"), get_engine().begin() as connection:
        insert_entry(connection, attempt_key, "reserved", lines)


def test_entry_without_lines_is_rejected_by_database(attempt_key: tuple[UUID, int]) -> None:
    with pytest.raises(IntegrityError, match="unbalanced"), get_engine().begin() as connection:
        insert_entry(connection, attempt_key, "reserved", [])


def test_balanced_entry_is_accepted_and_second_posting_is_rejected(
    attempt_key: tuple[UUID, int],
) -> None:
    with get_engine().begin() as connection:
        insert_entry(connection, attempt_key, "settled", BALANCED)
    with pytest.raises(IntegrityError, match="one_posting_per_attempt_event"):
        with get_engine().begin() as connection:
            insert_entry(connection, attempt_key, "settled", BALANCED)


@pytest.fixture(scope="module")
def posted_entry_id(attempt_key: tuple[UUID, int]) -> int:
    with get_engine().begin() as connection:
        return insert_entry(connection, attempt_key, "released", BALANCED)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE entry_lines SET debit = debit + 1 WHERE debit > 0",
        "DELETE FROM entry_lines",
        "UPDATE journal_entries SET event = 'released'",
        "DELETE FROM journal_entries",
        "TRUNCATE entry_lines, journal_entries",
    ],
)
def test_posted_entries_cannot_be_changed(
    posted_entry_id: int,  # noqa: ARG001 - makes sure there is a posted entry.
    statement: str,
) -> None:
    with pytest.raises(ProgrammingError, match="append-only"):
        with get_engine().begin() as connection:
            connection.execute(text(statement))
