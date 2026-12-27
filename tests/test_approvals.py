"""Maker-checker approval and the bank-change flow, called as services (no HTTP).

These need the test database.
"""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.payouts.approvals import approve, reject, resolve_flag
from app.payouts.tables import Payout, PayoutFlag
from app.people.tables import Role, User
from app.refusal import Refusal
from app.suppliers.bank_changes import NewAccount, approve_change, propose, record_call
from app.suppliers.tables import Supplier
from tests.support import EXAMPLE_CITY, EXAMPLE_STREET

PHONE = "+62 21 5550 0100"
NEW_ACCOUNT = NewAccount("BRI", "002", "BRINIDJA", "0099887766", "CV CONTOH")


def person(session: Session, username: str, role: Role) -> User:
    user = session.get(User, username)
    if user is None:
        user = User(username=username, display_name=username, role=role, password_hash="-")
        session.add(user)
        session.flush()
    return user


@pytest.fixture
def sari(session: Session) -> User:
    return person(session, "sari", "ap_staff")


@pytest.fixture
def budi(session: Session) -> User:
    return person(session, "budi", "approver")


@pytest.fixture
def dewi(session: Session) -> User:
    return person(session, "dewi", "approver")


def drafted_payout(session: Session, drafter: User, status: str = "drafted") -> Payout:
    supplier = Supplier(
        name="CV Contoh",
        is_pkp=False,
        phone=PHONE,
        bank_name="BCA",
        bank_code="014",
        bank_bic="CENAIDJA",
        account_number="1234567890",
        account_holder_name="CV CONTOH",
        street_address=EXAMPLE_STREET,
        city=EXAMPLE_CITY,
    )
    session.add(supplier)
    session.flush()
    payout = Payout(
        supplier_name=supplier.name,
        bank_bic=supplier.bank_bic,
        account_number=supplier.account_number,
        account_holder_name=supplier.account_holder_name,
        street_address=supplier.street_address,
        city=supplier.city,
        amount=1_000_000,
        description="Invoice INV-1",
        status=status,
        drafted_by=drafter.username,
        supplier_id=supplier.id,
    )
    session.add(payout)
    session.flush()
    return payout


def refusal_status(call: Callable[[], object]) -> int:
    with pytest.raises(Refusal) as refused:
        call()
    return refused.value.status


@pytest.fixture(autouse=True)
def roll_back(session: Session) -> Iterator[None]:
    yield
    session.rollback()


def test_a_second_person_approves_and_the_decision_is_recorded(
    session: Session, sari: User, budi: User
) -> None:
    payout = drafted_payout(session, sari)
    decision = approve(session, payout.id, budi, "key-1", draft_version=1)
    assert (payout.status, payout.approved_by) == ("approved", "budi")
    assert (decision.decision, decision.draft_version) == ("approved", 1)


def test_the_drafter_cannot_approve_even_as_an_approver(session: Session, budi: User) -> None:
    payout = drafted_payout(session, budi)
    assert refusal_status(lambda: approve(session, payout.id, budi, None, 1)) == 403


def test_ap_staff_cannot_approve(session: Session, sari: User) -> None:
    other = person(session, "eko", "ap_staff")
    payout = drafted_payout(session, other)
    assert refusal_status(lambda: approve(session, payout.id, sari, None, 1)) == 403


def test_the_same_idempotency_key_returns_the_first_decision(
    session: Session, sari: User, budi: User
) -> None:
    payout = drafted_payout(session, sari)
    first = approve(session, payout.id, budi, "key-2", 1)
    assert approve(session, payout.id, budi, "key-2", 1).id == first.id


def test_a_key_reused_for_another_payout_is_refused(
    session: Session, sari: User, budi: User
) -> None:
    approve(session, drafted_payout(session, sari).id, budi, "key-3", 1)
    other = drafted_payout(session, sari)
    assert refusal_status(lambda: approve(session, other.id, budi, "key-3", 1)) == 409


def test_a_flagged_payout_is_approved_only_after_every_flag_is_resolved(
    session: Session, sari: User, budi: User
) -> None:
    payout = drafted_payout(session, sari, status="flagged")
    flag = PayoutFlag(payout_id=payout.id, code="price_over_po", reason="Over the PO.")
    session.add(flag)
    session.flush()
    assert refusal_status(lambda: approve(session, payout.id, budi, None, 1)) == 409
    resolve_flag(session, payout.id, flag.id, sari, "Price agreed by phone.")
    assert (payout.status, payout.draft_version) == ("drafted", 2)
    assert refusal_status(lambda: approve(session, payout.id, budi, None, 1)) == 409
    approve(session, payout.id, budi, None, 2)
    assert payout.status == "approved"


def test_a_supplier_whose_account_just_changed_is_on_hold(
    session: Session, sari: User, budi: User
) -> None:
    payout = drafted_payout(session, sari)
    supplier = session.get_one(Supplier, payout.supplier_id)
    supplier.account_changed_at = datetime.now(UTC) - timedelta(hours=23)
    assert refusal_status(lambda: approve(session, payout.id, budi, None, 1)) == 409
    supplier.account_changed_at = datetime.now(UTC) - timedelta(hours=25)
    approve(session, payout.id, budi, None, 1)


def test_a_rejection_needs_a_reason_and_an_approver(
    session: Session, sari: User, budi: User
) -> None:
    payout = drafted_payout(session, person(session, "eko", "ap_staff"))
    assert refusal_status(lambda: reject(session, payout.id, budi, "  ", None)) == 422
    assert refusal_status(lambda: reject(session, payout.id, sari, "Wrong PO.", None)) == 403
    reject(session, payout.id, budi, "Wrong PO.", None)
    assert payout.status == "rejected"


def test_a_bank_change_needs_a_call_to_the_number_on_file_and_a_second_person(
    session: Session, sari: User, budi: User, dewi: User
) -> None:
    payout = drafted_payout(session, sari)
    assert payout.supplier_id is not None  # Set by drafted_payout.
    change = propose(session, payout.supplier_id, NEW_ACCOUNT, "letter in pack 1", budi)
    assert refusal_status(lambda: approve_change(session, change.id, dewi)) == 409
    wrong = "+62 812 0000 0000"
    assert refusal_status(lambda: record_call(session, change.id, wrong, "ok", sari)) == 409
    record_call(session, change.id, PHONE, "Confirmed with the owner.", sari)
    assert refusal_status(lambda: approve_change(session, change.id, budi)) == 403
    approve_change(session, change.id, dewi)
    supplier = session.get_one(Supplier, payout.supplier_id)
    assert supplier.account_number == NEW_ACCOUNT.account_number
    assert supplier.account_changed_at is not None


def test_a_draft_made_before_a_bank_change_cannot_be_approved(
    session: Session, sari: User, budi: User
) -> None:
    payout = drafted_payout(session, sari)
    supplier = session.get_one(Supplier, payout.supplier_id)
    supplier.account_number = "5555555555"
    supplier.account_changed_at = datetime.now(UTC) - timedelta(days=3)
    assert refusal_status(lambda: approve(session, payout.id, budi, None, 1)) == 409
