"""Looking up the buyer's records for a pack: which supplier it is, its PO, what was
received, and what was already paid or drafted. Code does these lookups before any model
runs (D21), and the checks compare the invoice with these rows.
"""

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
    """The supplier by an NPWP the invoice prints, else by its name printed in the text.

    The buyer's own NPWP is printed too; it matches no supplier, so it is skipped.
    """
    if invoice.npwps:
        by_npwp = session.scalars(select(Supplier).where(Supplier.npwp.in_(invoice.npwps))).first()
        if by_npwp is not None:
            return by_npwp
    without_npwp = session.scalars(select(Supplier).where(Supplier.npwp.is_(None))).all()
    named = [supplier for supplier in without_npwp if supplier.name in invoice_text]
    return named[0] if len(named) == 1 else None


def supplier_record(supplier: Supplier) -> SupplierRecord:
    return SupplierRecord(
        name=supplier.name,
        has_npwp=supplier.npwp is not None,
        is_pkp=supplier.is_pkp,
        account_number=supplier.account_number,
    )


def find_order(session: Session, supplier_id: UUID, number: str | None) -> PurchaseOrder | None:
    if number is None:
        return None
    orders = session.scalars(select(PurchaseOrder).where(PurchaseOrder.supplier_id == supplier_id))
    wanted = normalised_number(number)
    return next((order for order in orders if normalised_number(order.number) == wanted), None)


def order_record(session: Session, order: PurchaseOrder) -> OrderRecord:
    lines = session.scalars(
        select(PurchaseOrderLine)
        .where(PurchaseOrderLine.purchase_order_id == order.id)
        .order_by(PurchaseOrderLine.line_number)
    )
    return OrderRecord(
        number=order.number,
        supply_kind=SUPPLY_KINDS[order.supply_kind],
        lines=[OrderedLine(line.description, line.quantity, line.unit_price) for line in lines],
    )


def received_lines(
    session: Session, order: PurchaseOrder, number: str | None
) -> list[ReceivedLine] | None:
    """What the receipt with this number recorded; None if no such receipt is on file."""
    if number is None:
        return None
    notes = session.scalars(select(DeliveryNote).where(DeliveryNote.purchase_order_id == order.id))
    wanted = normalised_number(number)
    note = next((note for note in notes if normalised_number(note.number) == wanted), None)
    if note is None:
        return None
    lines = session.scalars(
        select(DeliveryNoteLine).where(DeliveryNoteLine.delivery_note_id == note.id)
    )
    return [ReceivedLine(line.description, line.quantity) for line in lines]


def earlier_invoices(session: Session, supplier_id: UUID) -> list[EarlierInvoice]:
    """Invoices already paid, and payouts drafted and not rejected, for this supplier."""
    paid = session.scalars(select(PaidInvoice).where(PaidInvoice.supplier_id == supplier_id))
    earlier = [EarlierInvoice(invoice.number, invoice.amount, invoice.paid_on) for invoice in paid]
    drafted = session.scalars(
        select(Payout).where(
            Payout.supplier_id == supplier_id,
            Payout.status != "rejected",
            Payout.invoice_number.is_not(None),
        )
    )
    for payout in drafted:
        if payout.invoice_number is not None and payout.invoice_total is not None:
            on = payout.created_at.date()
            earlier.append(EarlierInvoice(payout.invoice_number, payout.invoice_total, on))
    return earlier
