"""Loading a generated pack into the app: the buyer's records from its answer key, and its
rendered files as a submitted pack.

The answer key gives what the buyer's systems would hold before the pack arrives: the
supplier record with its account on file, the PO, what the warehouse received and the
payment history. Only those records come from the key. The invoice, faktur and the rest
go in as files, to be read like any submitted pack, so a test can't pass by reading the
answer key.
"""

from pathlib import Path
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checks.amounts import normalised_number
from app.packs.intake import UploadedFile, store_pack
from app.packs.tables import DocumentKind, Pack
from app.purchasing.tables import (
    DeliveryNote,
    DeliveryNoteLine,
    PaidInvoice,
    PurchaseOrder,
    PurchaseOrderLine,
)
from app.suppliers.tables import Supplier
from docgen import keys

# A synthetic number on file for the bank-change call-back (D23); never a real one.
PHONE_ON_FILE: Final = "+62 21 5550 0100"
# The file stem each rendered document has (docgen/render.py), and its kind in the app.
KIND_BY_STEM: Final[dict[str, DocumentKind]] = {
    "invoice": "invoice",
    "faktur": "faktur",
    "purchase_order": "purchase_order",
    "delivery": "delivery_note",
    "credit_note": "credit_note",
    "account_letter": "account_letter",
}
MEDIA_TYPES: Final = {".pdf": "application/pdf", ".png": "image/png"}


def load_records(session: Session, pack: keys.Pack) -> Supplier:
    """The buyer's records for this pack's supplier; the supplier is reused if present."""
    supplier = find_or_add_supplier(session, pack)
    order = PurchaseOrder(
        supplier_id=supplier.id,
        number=pack.purchase_order.number,
        issued_on=pack.purchase_order.issued_on,
        payment_terms_days=pack.purchase_order.payment_terms_days,
        supply_kind=pack.invoice.kind,
    )
    session.add(order)
    session.flush()
    for number, line in enumerate(pack.purchase_order.lines, start=1):
        session.add(
            PurchaseOrderLine(
                purchase_order_id=order.id,
                line_number=number,
                description=line.description,
                quantity=line.quantity,
                unit=line.unit,
                unit_price=line.unit_price,
            )
        )
    add_delivery(session, order, pack.delivery)
    for paid in pack.history:
        session.add(
            PaidInvoice(
                supplier_id=supplier.id,
                number=paid.number,
                normalised_number=normalised_number(paid.number),
                amount=paid.amount,
                paid_on=paid.paid_on,
            )
        )
    session.flush()
    return supplier


def find_or_add_supplier(session: Session, pack: keys.Pack) -> Supplier:
    """The supplier with the pack's NPWP, or a new one with the pack's account on file."""
    party = pack.supplier
    if party.npwp is not None:
        existing = session.scalars(select(Supplier).where(Supplier.npwp == party.npwp)).first()
        if existing is not None:
            return existing
    account = pack.account_on_file
    supplier = Supplier(
        name=party.name,
        npwp=party.npwp,
        is_pkp=party.is_pkp,
        phone=PHONE_ON_FILE,
        bank_name=account.bank_name,
        bank_code=account.bank_code,
        bank_bic=account.bank_bic,
        account_number=account.account_number,
        account_holder_name=account.holder_name,
        street_address=party.street,
        city=party.city,
    )
    session.add(supplier)
    session.flush()
    return supplier


def add_delivery(session: Session, order: PurchaseOrder, delivery: keys.DeliveryNote) -> None:
    note = DeliveryNote(
        purchase_order_id=order.id,
        number=delivery.number,
        kind=delivery.kind,
        received_on=delivery.received_on,
    )
    session.add(note)
    session.flush()
    for number, line in enumerate(delivery.lines, start=1):
        session.add(
            DeliveryNoteLine(
                delivery_note_id=note.id,
                line_number=number,
                description=line.description,
                quantity=line.quantity,
                unit=line.unit,
            )
        )


def uploaded_files(folder: Path) -> list[UploadedFile]:
    """The rendered files of one pack. A noisy invoice's image replaces its clean PDF."""
    paths = [path for path in sorted(folder.iterdir()) if path.suffix in MEDIA_TYPES]
    stems_with_image = {path.stem for path in paths if path.suffix == ".png"}
    chosen = [path for path in paths if path.suffix == ".png" or path.stem not in stems_with_image]
    return [
        UploadedFile(
            kind=KIND_BY_STEM[path.stem],
            filename=path.name,
            media_type=MEDIA_TYPES[path.suffix],
            content=path.read_bytes(),
        )
        for path in chosen
        if path.stem in KIND_BY_STEM
    ]


def submit_folder(session: Session, folder: Path, submitted_by: str) -> Pack:
    return store_pack(session, submitted_by, uploaded_files(folder))
