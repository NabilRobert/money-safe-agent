"""The public demo's seed (docgen/demo.py): who can sign in, and which packs wait for them.

The seeding test renders documents (WeasyPrint's Pango) and needs the test database.
"""

import json

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_sessionmaker
from app.packs.tables import Pack
from app.payouts.tables import Payout
from app.people.auth import password_matches
from app.people.tables import User
from docgen.demo import (
    DEMO_CASES,
    DemoAccountsRefused,
    SeededPack,
    parse_demo_accounts,
    seed_demo,
)

# Not "sari" and "budi": other tests in the shared test database use those names.
ACCOUNTS = [
    {
        "username": "demo-sari",
        "display_name": "Sari",
        "role": "ap_staff",
        "password": "sari-demo-pw",
    },
    {
        "username": "demo-budi",
        "display_name": "Budi",
        "role": "approver",
        "password": "budi-demo-pw",
    },
]


def test_demo_accounts_name_a_submitter_and_an_approver() -> None:
    accounts = parse_demo_accounts(json.dumps(ACCOUNTS))
    assert [(account.username, account.role) for account in accounts] == [
        ("demo-sari", "ap_staff"),
        ("demo-budi", "approver"),
    ]


def test_demo_accounts_without_an_approver_are_refused() -> None:
    with pytest.raises(DemoAccountsRefused, match="one approver"):
        parse_demo_accounts(json.dumps(ACCOUNTS[:1]))


@pytest.mark.parametrize(
    "change",
    [{"role": "admin"}, {"password": "short"}, {"is_admin": True}],
    ids=["unknown role", "short password", "unknown field"],
)
def test_a_malformed_demo_account_is_refused(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        parse_demo_accounts(json.dumps([{**ACCOUNTS[0], **change}, ACCOUNTS[1]]))


@pytest.fixture(scope="module")
def seeded(
    database_url: str,  # noqa: ARG001 - needs the database.
    tmp_path_factory: pytest.TempPathFactory,
) -> list[SeededPack]:
    """The demo seeded once for this module's tests, since seeding renders every pack."""
    with get_sessionmaker().begin() as seed_session:
        accounts = parse_demo_accounts(json.dumps(ACCOUNTS))
        return seed_demo(seed_session, accounts, tmp_path_factory.mktemp("demo"))


def test_the_seed_leaves_every_demo_pack_waiting_for_the_approver(
    seeded: list[SeededPack], session: Session
) -> None:
    assert [pack.case for pack in seeded] == list(DEMO_CASES)
    assert {pack.result for pack in seeded} <= {"drafted", "flagged"}
    payouts = session.scalars(
        select(Payout).join(Pack, Pack.id == Payout.pack_id).where(Pack.submitted_by == "demo-sari")
    ).all()
    assert len(payouts) == len(DEMO_CASES)


def test_seeded_demo_accounts_sign_in_with_their_listed_passwords(
    seeded: list[SeededPack],  # noqa: ARG001 - needs the seed.
    session: Session,
) -> None:
    budi = session.get(User, "demo-budi")
    assert budi is not None
    assert budi.role == "approver"
    assert password_matches("budi-demo-pw", budi.password_hash)
