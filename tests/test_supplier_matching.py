"""Finding a pack's supplier on record (app/packs/records.py: find_supplier).

The payout's account is copied from the record found (D26), so finding the wrong supplier
pays the wrong party. Each test rolls back, so its made-up suppliers stay its own.
"""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.packs.records import find_supplier
from app.reading.fields import InvoiceFields
from app.suppliers.tables import Supplier


@pytest.fixture
def rolled_back(session: Session) -> Iterator[Session]:
    yield session
    session.rollback()


def add_supplier(session: Session, name: str, npwp: str | None) -> Supplier:
    supplier = Supplier(
        name=name,
        npwp=npwp,
        is_pkp=npwp is not None,
        phone="+62 21 5550 0100",
        bank_name="BCA",
        bank_code="014",
        bank_bic="CENAIDJA",
        account_number=str(uuid4().int)[:10],
        account_holder_name=name,
        street_address="Jl. Contoh 1",
        city="Jakarta",
    )
    session.add(supplier)
    session.flush()
    return supplier


def invoice_with_npwps(npwps: list[str]) -> InvoiceFields:
    return InvoiceFields(
        number="INV-1",
        issued_on=None,
        due_on=None,
        po_number=None,
        delivery_number=None,
        npwps=npwps,
        lines=[],
        dpp=None,
        ppn=None,
        down_payment=0,
        total=None,
        pay_to=None,
        other_account_numbers=[],
    )


def unique_name(words: str) -> str:
    """A name no other test's supplier has, so the shared database can't add a match."""
    return f"{words} {uuid4().hex[:8]}"


def test_a_supplier_is_found_by_the_npwp_its_invoice_prints(rolled_back: Session) -> None:
    npwp = str(uuid4().int)[:16]
    supplier = add_supplier(rolled_back, unique_name("PT Abadi Teknik"), npwp)
    assert find_supplier(rolled_back, invoice_with_npwps([npwp]), "") == supplier


def test_a_sole_trader_with_no_npwp_is_found_by_name(rolled_back: Session) -> None:
    trader = add_supplier(rolled_back, unique_name("Santoso Teknik"), None)
    text = f"Nota dari {trader.name}, Jl. Pasar 3"
    assert find_supplier(rolled_back, invoice_with_npwps([]), text) == trader


def test_a_short_name_inside_another_suppliers_name_is_not_matched(rolled_back: Session) -> None:
    """OCR missed the NPWP of PT ... Jaya Teknik; the sole trader "Jaya Teknik" is in that
    name, but this isn't their invoice. Matching it would pay them."""
    trader = add_supplier(rolled_back, unique_name("Jaya Teknik"), None)
    company = add_supplier(rolled_back, f"PT Abadi {trader.name}", str(uuid4().int)[:16])
    text = f"{company.name}, faktur ke PT Pembeli"
    assert find_supplier(rolled_back, invoice_with_npwps([]), text) is None


def test_a_company_whose_npwp_was_not_read_is_left_for_a_person(rolled_back: Session) -> None:
    """Its name alone isn't enough: a supplier with an NPWP is found only by it."""
    company = add_supplier(rolled_back, unique_name("PT Sinar Logam"), str(uuid4().int)[:16])
    assert find_supplier(rolled_back, invoice_with_npwps([]), f"{company.name}, Bekasi") is None
