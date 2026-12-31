"""What the agent's read-only tools return: a document's text and the buyer's records.

Least privilege (D10): each lookup returns only what drafting needs. No view carries a
bank account, so nothing the agent reads tells it where money goes. Documents can be read
only while their pack waits to be drafted; a drafted pack is closed to the agent.
"""

from datetime import date
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.packs.records import find_by_number
from app.packs.tables import Document, Pack
from app.purchasing.tables import (
    DeliveryNote,
    DeliveryNoteLine,
    PaidInvoice,
    PurchaseOrder,
    PurchaseOrderLine,
)
from app.reading.ladder import document_text
from app.refusal import Refusal
from app.suppliers.tables import Supplier

# The pack statuses whose documents the agent may read: not yet drafted.
OPEN_TO_THE_AGENT = frozenset({"received", "needs_agent"})


class SupplierView(BaseModel):
    id: UUID
    name: str
    npwp: str | None  # None for a supplier without an NPWP (a small trader).
    is_pkp: bool


class OrderLineView(BaseModel):
    description: str
    quantity: int
    unit: str
    unit_price: int


class PurchaseOrderView(BaseModel):
    number: str
    supplier_id: UUID
    issued_on: date
    lines: list[OrderLineView]


class ReceivedLineView(BaseModel):
    description: str
    quantity: int
    unit: str


class DeliveryNoteView(BaseModel):
    number: str
    purchase_order_number: str
    received_on: date
    lines: list[ReceivedLineView]


class PaidInvoiceView(BaseModel):
    number: str
    amount: int
    paid_on: date


def text_of_document(session: Session, pack_id: UUID, document_id: UUID) -> str:
    """The document's text as code extracts it: a PDF's own text, else OCR. The document
    must be in the named pack, so an id from another pack reads nothing (D37)."""
    document = session.get(Document, document_id)
    if document is None or document.pack_id != pack_id:
        raise Refusal(404, "Not found", f"Pack {pack_id} has no document with id {document_id}.")
    pack = session.get(Pack, document.pack_id)
    if pack is None or pack.status not in OPEN_TO_THE_AGENT:
        raise Refusal(
            409, "Pack closed", "This document's pack is no longer waiting to be drafted."
        )
    _, text = document_text(document)
    return text


def supplier_by_npwp(session: Session, npwp: str) -> SupplierView | None:
    """The supplier with this NPWP, without its bank account; None if there is none."""
    supplier = session.scalars(select(Supplier).where(Supplier.npwp == npwp)).first()
    if supplier is None:
        return None
    return SupplierView(
        id=supplier.id, name=supplier.name, npwp=supplier.npwp, is_pkp=supplier.is_pkp
    )


def purchase_order_by_number(session: Session, number: str) -> PurchaseOrderView | None:
    """Any supplier's PO with this number, however it is written; None if there is none."""
    order = find_by_number(session.scalars(select(PurchaseOrder)), number)
    if order is None:
        return None
    lines = session.scalars(
        select(PurchaseOrderLine)
        .where(PurchaseOrderLine.purchase_order_id == order.id)
        .order_by(PurchaseOrderLine.line_number)
    )
    return PurchaseOrderView(
        number=order.number,
        supplier_id=order.supplier_id,
        issued_on=order.issued_on,
        lines=[
            OrderLineView(
                description=line.description,
                quantity=line.quantity,
                unit=line.unit,
                unit_price=line.unit_price,
            )
            for line in lines
        ],
    )


def delivery_note_by_number(session: Session, number: str) -> DeliveryNoteView | None:
    """The receipt with this number, however it is written; None if there is none."""
    note = find_by_number(session.scalars(select(DeliveryNote)), number)
    if note is None:
        return None
    order = session.get_one(PurchaseOrder, note.purchase_order_id)
    lines = session.scalars(
        select(DeliveryNoteLine)
        .where(DeliveryNoteLine.delivery_note_id == note.id)
        .order_by(DeliveryNoteLine.line_number)
    )
    return DeliveryNoteView(
        number=note.number,
        purchase_order_number=order.number,
        received_on=note.received_on,
        lines=[
            ReceivedLineView(description=line.description, quantity=line.quantity, unit=line.unit)
            for line in lines
        ],
    )


def paid_invoices_of(session: Session, supplier_id: UUID) -> list[PaidInvoiceView]:
    paid = session.scalars(
        select(PaidInvoice)
        .where(PaidInvoice.supplier_id == supplier_id)
        .order_by(PaidInvoice.paid_on)
    )
    return [
        PaidInvoiceView(number=invoice.number, amount=invoice.amount, paid_on=invoice.paid_on)
        for invoice in paid
    ]
