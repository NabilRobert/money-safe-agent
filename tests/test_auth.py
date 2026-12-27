"""Signing in: password hashes, session tokens and their expiry. Needs the test database."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.people.auth import (
    create_user,
    hash_password,
    password_matches,
    sign_in,
    sign_out,
    token_digest,
    user_for_token,
)
from app.people.tables import UserSession

PASSWORD = "correct horse battery staple"


@pytest.fixture(autouse=True)
def roll_back(session: Session) -> Iterator[None]:
    yield
    session.rollback()


def test_a_password_matches_only_its_own_hash() -> None:
    stored = hash_password(PASSWORD)
    assert password_matches(PASSWORD, stored)
    assert not password_matches("wrong", stored)
    assert stored != hash_password(PASSWORD)  # A fresh salt each time.


def test_signing_in_gives_a_token_that_finds_the_user(session: Session) -> None:
    create_user(session, "auth-a", "A", "approver", PASSWORD)
    signed_in = sign_in(session, "auth-a", PASSWORD)
    assert signed_in is not None
    token, _ = signed_in
    user = user_for_token(session, token)
    assert user is not None
    assert user.username == "auth-a"


def test_the_token_itself_is_never_stored(session: Session) -> None:
    create_user(session, "auth-b", "B", "ap_staff", PASSWORD)
    signed_in = sign_in(session, "auth-b", PASSWORD)
    assert signed_in is not None
    token, _ = signed_in
    assert session.get(UserSession, token) is None
    assert session.get(UserSession, token_digest(token)) is not None


def test_a_wrong_password_or_unknown_name_signs_nobody_in(session: Session) -> None:
    create_user(session, "auth-c", "C", "ap_staff", PASSWORD)
    assert sign_in(session, "auth-c", "wrong") is None
    assert sign_in(session, "nobody", PASSWORD) is None


def test_an_expired_or_signed_out_token_finds_nobody(session: Session) -> None:
    create_user(session, "auth-d", "D", "ap_staff", PASSWORD)
    signed_in = sign_in(session, "auth-d", PASSWORD)
    assert signed_in is not None
    token, _ = signed_in
    stored = session.get_one(UserSession, token_digest(token))
    stored.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert user_for_token(session, token) is None
    stored.expires_at = datetime.now(UTC) + timedelta(hours=1)
    sign_out(session, token)
    session.flush()
    assert user_for_token(session, token) is None
