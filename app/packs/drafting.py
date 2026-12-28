"""Drafting a payout from a pack: read every document, look up the buyer's records, run
the checks, and write the payout as drafted or flagged.

The payout's account is copied from the supplier record, never from a document (D26).
The person who submitted the pack is its payout's drafter, so the database refuses their
approval (D19). Drafting a pack twice drafts nothing new: the payout's pack id is unique.
"""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checks.amounts import normalised_number
from app.checks.context import CheckContext, OrderRecord, ReceivedLine
from app.checks.run import CheckOutcome, run_checks
from app.packs.records import (
    earlier_invoices,
    find_order,
    find_supplier,
    order_record,
    received_lines,
    supplier_record,
)
from app.packs.tables import Document, DocumentRead, Pack, PackStatus
from app.payouts.tables import Payout, PayoutFlag
from app.reading.fields import AccountLetterFields, CreditNoteFields, FakturFields, InvoiceFields
from app.reading.ladder import UNREAD_KINDS, Reading, read_document
from app.suppliers.tables import Supplier

DraftResult = Literal["drafted", "flagged", "needs_agent", "unreadable", "already_drafted"]


@dataclass(frozen=True)
class PackReadings:
    """The pack's readings by kind; an optional kind is None when the pack hasn't one."""

    invoice: InvoiceFields
    invoice_text: str
    faktur: FakturFields | None
    credit_note: CreditNoteFields | None
    account_letter: AccountLetterFields | None
    texts: list[str]


def draft_pack(session: Session, pack_id: UUID) -> DraftResult:
    """Read the pack, run the checks and write its payout; or say why it stopped."""
    pack = session.get(Pack, pack_id, with_for_update=True)
    if pack is None:
        raise LookupError(f"No pack has id {pack_id}.")
    if pack.status == "drafted":
        return "already_drafted"
    documents = list(session.scalars(select(Document).where(Document.pack_id == pack_id)))
    readings: dict[UUID, Reading] = {}
    unread: list[str] = []
    for document in documents:
        if document.kind in UNREAD_KINDS:
            continue
        reading = read_document(session, document)  # Stores what code could read.
        readings[document.id] = reading
        if reading.fields is None:
            unread.append(document.filename)
    if unread:
        return set_status(pack, "needs_agent", f"Code couldn't fully read: {', '.join(unread)}.")
    collected = readings_by_kind(documents, readings)
    supplier = find_supplier(session, collected.invoice, collected.invoice_text)
    if supplier is None:
        return set_status(pack, "unreadable", "No supplier on record matches this invoice.")
    outcome = run_checks(context_for(session, supplier, collected))
    if outcome.amount <= 0:
        return set_status(pack, "unreadable", "The amount to pay works out at Rp0 or less.")
    payout = write_payout(session, pack, supplier, collected.invoice, outcome)
    set_status(pack, "drafted", None)
    return "flagged" if payout.status == "flagged" else "drafted"


def unread_documents(session: Session, pack_id: UUID) -> list[Document]:
    """The pack's documents that need reading and have no stored reading yet: what the
    agent reads. A document code read fully has its reading stored, so it isn't here."""
    documents = session.scalars(select(Document).where(Document.pack_id == pack_id))
    unread: list[Document] = []
    for document in documents:
        if document.kind in UNREAD_KINDS:
            continue
        if session.get(DocumentRead, document.sha256) is None:
            unread.append(document)
    return unread


def set_status[Status: PackStatus](pack: Pack, status: Status, reason: str | None) -> Status:
    """Record why a pack stopped where it did, and return the status for the caller."""
    pack.status = status
    pack.status_reason = reason
    return status


def readings_by_kind(documents: list[Document], readings: dict[UUID, Reading]) -> PackReadings:
    """The readings by kind. Intake allows one invoice; of the other kinds the first counts."""
    by_kind: dict[str, Reading] = {}
    for document in documents:
        if document.id in readings and document.kind not in by_kind:
            by_kind[document.kind] = readings[document.id]
    invoice = by_kind["invoice"]
    assert isinstance(invoice.fields, InvoiceFields)  # The ladder reads each kind's model.
    return PackReadings(
        invoice=invoice.fields,
        invoice_text=invoice.text,
        faktur=fields_of(by_kind.get("faktur"), FakturFields),
        credit_note=fields_of(by_kind.get("credit_note"), CreditNoteFields),
        account_letter=fields_of(by_kind.get("account_letter"), AccountLetterFields),
        texts=[reading.text for reading in readings.values()],
    )


def fields_of[FieldsType](reading: Reading | None, model: type[FieldsType]) -> FieldsType | None:
    """The reading's fields if they are a `model`; None when there is no such reading."""
    if reading is None or not isinstance(reading.fields, model):
        return None
    return reading.fields


def context_for(session: Session, supplier: Supplier, readings: PackReadings) -> CheckContext:
    """What the checks compare: the readings, and the buyer's records they name."""
    order = find_order(session, supplier.id, readings.invoice.po_number)
    order_on_record: OrderRecord | None = None
    received: list[ReceivedLine] | None = None
    if order is not None:
        order_on_record = order_record(session, order)
        received = received_lines(session, order, readings.invoice.delivery_number)
    return CheckContext(
        invoice=readings.invoice,
        faktur=readings.faktur,
        credit_note=readings.credit_note,
        account_letter=readings.account_letter,
        document_texts=readings.texts,
        supplier=supplier_record(supplier),
        order=order_on_record,
        received=received,
        earlier=earlier_invoices(session, supplier.id),
    )


def write_payout(
    session: Session, pack: Pack, supplier: Supplier, invoice: InvoiceFields, outcome: CheckOutcome
) -> Payout:
    """The drafted payout, with a flag row for each failed check."""
    number = invoice.number or ""
    payout = Payout(
        supplier_name=supplier.name,
        bank_bic=supplier.bank_bic,
        account_number=supplier.account_number,
        account_holder_name=supplier.account_holder_name,
        street_address=supplier.street_address,
        city=supplier.city,
        amount=outcome.amount,
        description=f"Invoice {number}"[:100],
        status="flagged" if outcome.flags else "drafted",
        drafted_by=pack.submitted_by,
        supplier_id=supplier.id,
        pack_id=pack.id,
        invoice_number=number,
        normalised_invoice_number=normalised_number(number),
        invoice_total=invoice.total,
        withholding=outcome.withholding,
    )
    session.add(payout)
    session.flush()
    for flag in outcome.flags:
        session.add(PayoutFlag(payout_id=payout.id, code=flag.code, reason=flag.reason))
    session.flush()
    return payout
