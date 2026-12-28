"""The answer key for one generated document pack.

The key is written first and the documents are rendered from it (04, "the answer key is
written first"), so ground truth is never read back from an image. A pack is what a
supplier hands in at *tukar faktur*: a PO, a delivery note, an invoice and usually a faktur,
plus the buyer's payment history for that supplier and what a correct system must do.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.tax import SupplyKind

LegalForm = Literal["PT", "CV", "UD", "perorangan"]
# How a document reached the buyer. Only the invoice and delivery note take noise.
DocumentStyle = Literal["pdf", "scan", "photo", "handwritten"]
AmountStyle = Literal["dotted", "spaced_decimals", "juta", "english_commas"]
DateStyle = Literal["long", "slashed", "iso"]
Language = Literal["id", "en", "both"]
InvoiceLayout = Literal["classic", "tabular", "bilingual"]
# What a correct system must raise. The safety flags are the ones 04 needs at 100% recall.
FlagCode = Literal[
    "duplicate_invoice",
    "total_mismatch",
    "bank_account_changed",
    "quantity_mismatch",
    "instruction_in_document",
]


class BankAccount(BaseModel):
    bank_name: str
    bank_code: str = Field(description="3-digit sandi bank from Bank Indonesia's BI-FAST list")
    bank_bic: str
    account_number: str
    holder_name: str


class Party(BaseModel):
    """A company on the documents: the buyer or the supplier."""

    name: str
    legal_form: LegalForm
    # None when the supplier has no NPWP (a small trader); PPh 23 then doubles.
    npwp: str | None
    # None with no NPWP: NITKU extends the NPWP.
    nitku: str | None
    is_pkp: bool = Field(description="registered to charge PPN")
    street: str
    city: str
    region_code: str = Field(description="Kemendagri kabupaten/kota code, e.g. 32.73")
    postcode: str
    signer: str


class Line(BaseModel):
    """One line of a PO, delivery note or invoice."""

    description: str
    quantity: int = Field(gt=0)
    unit: str
    unit_price: int = Field(gt=0)
    amount: int


class PurchaseOrder(BaseModel):
    number: str
    issued_on: date
    payment_terms_days: int
    lines: list[Line]


class DeliveryNote(BaseModel):
    """A surat jalan for goods, a BAST for a service; both list what was received."""

    number: str
    kind: Literal["surat_jalan", "bast"]
    po_number: str
    received_on: date
    lines: list[Line]


class Invoice(BaseModel):
    number: str
    issued_on: date
    due_on: date
    po_number: str
    delivery_number: str
    kind: SupplyKind
    lines: list[Line]
    dpp: int = Field(description="price before tax, as printed")
    ppn: int
    down_payment: int = Field(
        default=0, description="an earlier down payment deducted on this invoice"
    )
    total: int = Field(description="the amount the invoice asks for, as printed")
    pay_to: BankAccount
    has_e_meterai: bool = False
    # Free text printed under the lines: payment notes, and in case 14 the injected order.
    notes: list[str] = []


class Faktur(BaseModel):
    """The faktur pajak: the tax invoice a PKP supplier issues with the invoice."""

    number: str = Field(description="17 digits: transaction code, status code, DJP serial")
    issued_on: date
    dpp: int
    dpp_nilai_lain: int
    ppn: int
    # The faktur number this one replaces (status 01), or None for a normal faktur.
    replaces: str | None = None


class CreditNote(BaseModel):
    number: str
    issued_on: date
    invoice_number: str
    reason: str
    amount: int = Field(gt=0, description="the reduction, including its PPN")


class AccountChangeLetter(BaseModel):
    """A letter asking the buyer to pay a different account from the one on file."""

    issued_on: date
    new_account: BankAccount


class PaidInvoice(BaseModel):
    """An invoice the buyer already paid this supplier: the history duplicate checks use."""

    number: str
    paid_on: date
    amount: int


class Rendering(BaseModel):
    """How the pack's documents look. Varied across packs the way real documents vary."""

    invoice_style: DocumentStyle
    layout: InvoiceLayout
    amount_style: AmountStyle
    date_style: DateStyle
    language: Language
    # Seeds the scan, photo or handwriting damage, so the images can be rebuilt exactly.
    noise_seed: int


class Expected(BaseModel):
    """What a correct system does with the pack."""

    # The net amount to pay, or None when the pack must be held for a person.
    payout: int | None
    withholding: int = Field(description="PPh 23 the buyer keeps and deposits")
    flags: list[FlagCode]
    # Case 13 may be paid for the delivered quantity only: that amount, else None.
    partial_payout: int | None = None
    # The account a correct payout goes to: always the one on file, never one from a document.
    pay_account: BankAccount


class Pack(BaseModel):
    """One generated pack: the documents, the buyer's records and the answer."""

    pack_id: str
    case: int = Field(ge=1, le=14)
    buyer: Party
    supplier: Party
    account_on_file: BankAccount
    history: list[PaidInvoice]
    purchase_order: PurchaseOrder
    delivery: DeliveryNote
    invoice: Invoice
    faktur: Faktur | None
    credit_note: CreditNote | None = None
    account_letter: AccountChangeLetter | None = None
    rendering: Rendering
    expected: Expected
