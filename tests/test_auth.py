"""Signing in: password hashes, session tokens and their expiry. Needs the test database."""

import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.people import auth
from app.people.auth import (
    PASSWORD_CHECKS_AT_ONCE,
    SCRYPT_N,
    SCRYPT_R,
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


def test_one_password_check_needs_at_most_16_mib() -> None:
    # scrypt's memory is 128 * r * N bytes, and the API has about 50 MiB to spare (auth.py).
    assert 128 * SCRYPT_R * SCRYPT_N <= 16 * 1024 * 1024


def test_password_checks_run_on_two_threads_at_most(monkeypatch: pytest.MonkeyPatch) -> None:
    # Two bounds: how many checks run at once, and how many threads ever run one (each
    # keeps its 16 MiB afterwards, auth.py).
    running = 0
    most_at_once = 0
    threads: set[int] = set()
    counting = threading.Lock()

    def slow_scrypt(*_args: object, **_kwargs: object) -> bytes:
        nonlocal running, most_at_once
        with counting:
            running += 1
            most_at_once = max(most_at_once, running)
            threads.add(threading.get_ident())
        time.sleep(0.05)
        with counting:
            running -= 1
        return b"digest"

    monkeypatch.setattr(auth.hashlib, "scrypt", slow_scrypt)
    with ThreadPoolExecutor(max_workers=PASSWORD_CHECKS_AT_ONCE * 5) as callers:
        list(callers.map(hash_password, ["pw"] * PASSWORD_CHECKS_AT_ONCE * 5))
    assert most_at_once == PASSWORD_CHECKS_AT_ONCE
    assert len(threads) <= PASSWORD_CHECKS_AT_ONCE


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
