"""Helpers the tests share: a synthetic approved payout, the fake bank's scenarios, and
reading the ledger back.

All data is made up: "CONTOH" (example) names and account numbers no bank issues.
"""

import time
import uuid
from collections.abc import Mapping, Sequence
from typing import Final
from uuid import UUID

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.main import api
from app.ledger.tables import EntryLine, JournalEntry
from app.payouts.hand_entry import HandEnteredPayout, insert_approved_payout
from app.payouts.tables import Payout
from app.people.auth import create_user
from app.people.tables import Role, User

# The worked example in 02, §2: Rp11.100.000 invoiced, Rp200.000 PPh 23 withheld.
EXAMPLE_AMOUNT = 10_900_000
EXAMPLE_ACCOUNT_NUMBER = "0000123456"
EXAMPLE_HOLDER_NAME = "CV CONTOH SINAR ABADI"
EXAMPLE_STREET = "Jl. Contoh Raya No. 1"
EXAMPLE_CITY = "Jakarta Selatan"
ACCOUNT_NUMBER_DIGITS = 10
TEST_PASSWORD = "test-password-not-a-secret"


def example_payout(
    amount: int = EXAMPLE_AMOUNT, account_number: str = EXAMPLE_ACCOUNT_NUMBER
) -> HandEnteredPayout:
    """The worked example's payout, already drafted by sari and approved by budi."""
    return HandEnteredPayout(
        supplier_name="CV Contoh Sinar Abadi",
        bank_bic="CENAIDJA",
        account_number=account_number,
        account_holder_name=EXAMPLE_HOLDER_NAME,
        street_address=EXAMPLE_STREET,
        city=EXAMPLE_CITY,
        amount=amount,
        description="CONTOH INV-001",
        drafted_by="sari",
        approved_by="budi",
    )


def add_approved_payout(
    session: Session, amount: int = EXAMPLE_AMOUNT, account_number: str = EXAMPLE_ACCOUNT_NUMBER
) -> UUID:
    """Store the example payout as approved and committed; returns its id."""
    payout_id = insert_approved_payout(session, example_payout(amount, account_number))
    session.commit()
    return payout_id


def payout_body(
    reference_id: str,
    amount: int = EXAMPLE_AMOUNT,
    account_number: str = EXAMPLE_ACCOUNT_NUMBER,
    holder_name: str = EXAMPLE_HOLDER_NAME,
    routing_type: str = "SWIFT",
) -> dict[str, object]:
    """A `POST /v3/payouts` body, for talking to the fake bank directly."""
    return {
        "reference_id": reference_id,
        "recipient": {
            "business_name": "CV Contoh Sinar Abadi",
            "account_details": {
                "account_holder_name": holder_name,
                "account_number": account_number,
                "routing_type_1": routing_type,
                "routing_value_1": "CENAIDJA",
            },
            "address": {"city": EXAMPLE_CITY, "street_line_1": EXAMPLE_STREET},
        },
        "payout_details": {"destination_amount": amount},
        "description": "CONTOH INV-001",
    }


def new_account_number() -> str:
    """A fresh made-up account, so each test's fake-bank scenario is its own."""
    return str(uuid.uuid4().int)[:ACCOUNT_NUMBER_DIGITS]


def set_up_account(
    fakebank_url: str,
    account_number: str,
    scenarios: Sequence[Mapping[str, str | int]],
    holder_name: str | None = None,
) -> None:
    """Tell the fake bank how payouts to this account behave (fakebank/scenarios.py)."""
    response = httpx.put(
        f"{fakebank_url}/control/accounts/{account_number}",
        json={"holder_name": holder_name, "scenarios": scenarios},
    )
    response.raise_for_status()


def wait_for_status(session: Session, payout_id: UUID, wanted: str, seconds: float) -> str:
    """Poll the payout's status until it is `wanted` or time runs out; returns the last seen."""
    deadline = time.monotonic() + seconds
    status = ""
    while time.monotonic() < deadline:
        session.expire_all()
        status = session.get_one(Payout, payout_id).status
        if status == wanted:
            break
        time.sleep(0.1)
    return status


def set_outage(fakebank_url: str, seconds: float) -> None:
    """Have the fake bank answer 503 to every API request for this long (fakebank/outage.py).
    0 ends an outage early."""
    response = httpx.put(f"{fakebank_url}/control/outage", json={"seconds": seconds})
    response.raise_for_status()


def account_balances(session: Session, payout_id: UUID) -> dict[str, int]:
    """Debits minus credits per account, for one payout's entries."""
    rows = session.execute(
        select(EntryLine.account_code, func.sum(EntryLine.debit - EntryLine.credit))
        .join(JournalEntry, JournalEntry.id == EntryLine.entry_id)
        .where(JournalEntry.payout_id == payout_id)
        .group_by(EntryLine.account_code)
    ).all()
    return {account: int(balance) for account, balance in rows}


# A paid payout's balances: the debt to the supplier is cleared, the money has left our
# balance at the provider, and nothing is left in clearing.
PAID_BALANCES: Final = {
    "utang_usaha": EXAMPLE_AMOUNT,
    "kliring_payout": 0,
    "saldo_provider": -EXAMPLE_AMOUNT,
}


def posted_events(session: Session, payout_id: UUID) -> list[str]:
    """The events of one payout's journal entries, in the order they were posted."""
    return list(
        session.scalars(
            select(JournalEntry.event)
            .where(JournalEntry.payout_id == payout_id)
            .order_by(JournalEntry.id)
        )
    )


def signed_in_client(session: Session, username: str, role: Role = "approver") -> TestClient:
    """An API client signed in through POST /v1/sessions as this user, made if missing."""
    if session.get(User, username) is None:
        create_user(session, username, username.title(), role, TEST_PASSWORD)
        session.commit()
    client = TestClient(api)
    response = client.post("/v1/sessions", json={"username": username, "password": TEST_PASSWORD})
    response.raise_for_status()
    client.headers["Authorization"] = f"Bearer {response.json()['token']}"
    return client
