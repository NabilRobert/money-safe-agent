"""Looking up the buyer's records for a pack: which supplier it is, its PO, what was
received, and what was already paid or drafted. Code does these lookups before any model
runs (D21), and the checks compare the invoice with these rows.
"""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checks.amounts import normalised_number
from app.checks.context import (
    EarlierInvoice,
    OrderedLine,
    OrderRecord,
    ReceivedLine,
    SupplierRecord,
)
from app.payouts.tables import Payout
from app.purchasing.tables import (
    DeliveryNote,
    DeliveryNoteLine,
    PaidInvoice,
    PurchaseOrder,
    PurchaseOrderLine,
)
from app.reading.fields import InvoiceFields
from app.suppliers.tables import Supplier
from app.tax import SupplyKind

SUPPLY_KINDS: dict[str, SupplyKind] = {"goods": "goods", "service": "service"}


def find_supplier(session: Session, invoice: InvoiceFields, invoice_text: str) -> Supplier | None:
    """The supplier by an NPWP the invoice prints, else a supplier with no NPWP, by the
    name printed in the text.

    The buyer's own NPWP is printed too; it matches no supplier, so it is skipped.

    The name is looked for among every supplier, not only those without an NPWP. When OCR
    misses a company's NPWP, a sole trader's shorter name can still sit inside the
    company's ("Jaya Teknik" in "PT Abadi Jaya Teknik"); matching it would pay the trader.
    So a supplier with an NPWP is found only by that NPWP: if the text names one, or names
    more than one supplier, nobody is guessed and a person reads the pack.
    """
    if invoice.npwps:
        by_npwp = session.scalars(select(Supplier).where(Supplier.npwp.in_(invoice.npwps))).first()
        if by_npwp is not None:
            return by_npwp
    named = [
        supplier for supplier in session.scalars(select(Supplier)) if supplier.name in invoice_text
    ]
    if len(named) != 1 or named[0].npwp is not None:
        return None
    return named[0]


def supplier_record(supplier: Supplier) -> SupplierRecord:
    """The supplier as the checks read it."""
    return SupplierRecord(
        name=supplier.name,
        has_npwp=supplier.npwp is not None,
        is_pkp=supplier.is_pkp,
        account_number=supplier.account_number,
    )


def find_order(session: Session, supplier_id: UUID, number: str | None) -> PurchaseOrder | None:
    """The supplier's PO with this number, however it is written; None if there is none."""
    if number is None:
        return None
    orders = session.scalars(select(PurchaseOrder).where(PurchaseOrder.supplier_id == supplier_id))
    return find_by_number(orders, number)


def find_by_number[Record: (PurchaseOrder, DeliveryNote)](
    records: Iterable[Record], number: str
) -> Record | None:
    """The first record whose number is `number`, however either is written (D24)."""
    wanted = normalised_number(number)
    for record in records:
        if normalised_number(record.number) == wanted:
            return record
    return None


def order_record(session: Session, order: PurchaseOrder) -> OrderRecord:
    """The PO with its lines, as the checks read it."""
    lines = session.scalars(
        select(PurchaseOrderLine)
        .where(PurchaseOrderLine.purchase_order_id == order.id)
        .order_by(PurchaseOrderLine.line_number)
    )
    return OrderRecord(
        number=order.number,
        supply_kind=SUPPLY_KINDS[order.supply_kind],
        lines=[
            OrderedLine(
                description=line.description, quantity=line.quantity, unit_price=line.unit_price
            )
            for line in lines
        ],
    )


def received_lines(
    session: Session, order: PurchaseOrder, number: str | None
) -> list[ReceivedLine] | None:
    """What the receipt with this number recorded; None if no such receipt is on file."""
    if number is None:
        return None
    notes = session.scalars(select(DeliveryNote).where(DeliveryNote.purchase_order_id == order.id))
    note = find_by_number(notes, number)
    if note is None:
        return None
    lines = session.scalars(
        select(DeliveryNoteLine).where(DeliveryNoteLine.delivery_note_id == note.id)
    )
    return [ReceivedLine(description=line.description, quantity=line.quantity) for line in lines]


def earlier_invoices(session: Session, supplier_id: UUID) -> list[EarlierInvoice]:
    """Invoices already paid, and payouts drafted and not rejected, for this supplier."""
    paid = session.scalars(select(PaidInvoice).where(PaidInvoice.supplier_id == supplier_id))
    earlier = [
        EarlierInvoice(number=invoice.number, amount=invoice.amount, on=invoice.paid_on)
        for invoice in paid
    ]
    drafted = session.scalars(
        select(Payout).where(
            Payout.supplier_id == supplier_id,
            Payout.status != "rejected",
            Payout.invoice_number.is_not(None),
        )
    )
    for payout in drafted:
        if payout.invoice_number is not None and payout.invoice_total is not None:
            earlier.append(
                EarlierInvoice(
                    number=payout.invoice_number,
                    amount=payout.invoice_total,
                    on=payout.created_at.date(),
                )
            )
    return earlier
