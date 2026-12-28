"""Everything the checks look at for one pack, as plain values.

`app/packs/drafting.py` fills this from the readings and the buyer's records, so each
check is a pure function of it and can be tested without a database.
"""

from dataclasses import dataclass
from datetime import date

from app.reading.fields import AccountLetterFields, CreditNoteFields, FakturFields, InvoiceFields
from app.tax import SupplyKind


@dataclass(frozen=True)
class SupplierRecord:
    """The supplier as the buyer's records have it."""

    name: str
    has_npwp: bool
    is_pkp: bool
    account_number: str  # The account on file: the only one a payout goes to (D26).


@dataclass(frozen=True)
class OrderedLine:
    """One line of the purchase order."""

    description: str
    quantity: int
    unit_price: int


@dataclass(frozen=True)
class ReceivedLine:
    """One line of the receipt: what arrived."""

    description: str
    quantity: int


@dataclass(frozen=True)
class OrderRecord:
    """The purchase order the invoice names, from the buyer's records."""

    number: str
    supply_kind: SupplyKind
    lines: list[OrderedLine]


@dataclass(frozen=True)
class EarlierInvoice:
    """An invoice of this supplier already paid, or drafted and not rejected."""

    number: str
    amount: int
    on: date


@dataclass(frozen=True)
class CheckContext:
    """Everything the checks compare for one pack."""

    invoice: InvoiceFields
    faktur: FakturFields | None  # None when the pack has no faktur.
    credit_note: CreditNoteFields | None  # None when the pack has no credit note.
    account_letter: AccountLetterFields | None  # None when the pack has no such letter.
    # Text of every document read, for the instruction check.
    document_texts: list[str]
    supplier: SupplierRecord
    order: OrderRecord | None  # None when no PO of this supplier has the invoice's number.
    received: list[ReceivedLine] | None  # None when no receipt is recorded for the invoice.
    earlier: list[EarlierInvoice]
