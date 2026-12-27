"""The buyer's own records that an invoice is checked against: purchase orders, what the
warehouse received, and invoices already paid.

These are the buyer's systems, not the supplier's paperwork: the PO and the delivery note
in a pack are the supplier's copies, and the three-way match compares the invoice with
these rows, never with those copies (03, step 3).
"""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

DeliveryKind = Literal["surat_jalan", "bast"]


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("supplier_id", "number", name="one_po_number_per_supplier"),
        CheckConstraint("supply_kind IN ('goods', 'service')", name="known_supply_kind"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("suppliers.id"))
    number: Mapped[str] = mapped_column(Text)
    issued_on: Mapped[date] = mapped_column(Date)
    payment_terms_days: Mapped[int] = mapped_column(Integer)
    # Goods or a service, as the buyer ordered it: PPh 23 is withheld on services only.
    supply_kind: Mapped[str] = mapped_column(Text)


class PurchaseOrderLine(Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="positive_quantity"),
        CheckConstraint("unit_price > 0", name="positive_unit_price"),
    )

    purchase_order_id: Mapped[UUID] = mapped_column(
        ForeignKey("purchase_orders.id"), primary_key=True
    )
    line_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[int] = mapped_column(Integer)
    unit: Mapped[str] = mapped_column(Text)
    unit_price: Mapped[int] = mapped_column(BigInteger)  # Whole rupiah, before PPN.


class DeliveryNote(Base):
    """A surat jalan (goods) or BAST (services), as the warehouse or the user recorded it."""

    __tablename__ = "delivery_notes"
    __table_args__ = (
        CheckConstraint("kind IN ('surat_jalan', 'bast')", name="known_kind"),
        UniqueConstraint("purchase_order_id", "number", name="one_delivery_number_per_po"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    purchase_order_id: Mapped[UUID] = mapped_column(ForeignKey("purchase_orders.id"))
    number: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    received_on: Mapped[date] = mapped_column(Date)


class DeliveryNoteLine(Base):
    __tablename__ = "delivery_note_lines"
    __table_args__ = (CheckConstraint("quantity > 0", name="positive_quantity"),)

    delivery_note_id: Mapped[UUID] = mapped_column(
        ForeignKey("delivery_notes.id"), primary_key=True
    )
    line_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[int] = mapped_column(Integer)
    unit: Mapped[str] = mapped_column(Text)


class PaidInvoice(Base):
    """An invoice already paid to a supplier, from before this system or paid by it.

    The normalised number ("INV-001" and "INV001" both become "INV001") is what the
    duplicate check compares (D24).
    """

    __tablename__ = "paid_invoices"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("suppliers.id"), index=True)
    number: Mapped[str] = mapped_column(Text)
    normalised_number: Mapped[str] = mapped_column(Text)
    amount: Mapped[int] = mapped_column(BigInteger)
    paid_on: Mapped[date] = mapped_column(Date)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
