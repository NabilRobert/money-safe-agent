"""What the reading ladder takes from each kind of document.

A field the reader couldn't find is None, never a guess. An invoice reading is complete
when it has every field drafting needs. An OCR reading must also add up, because OCR can
misread a digit and the sum is how code notices (`adds_up`). A PDF's own text is taken
as printed, so a supplier's arithmetic error reaches the checks as it is (case 10).
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Strict(BaseModel):
    """Refuses keys it doesn't know. The agent sends readings in these shapes through
    `draft_payout`, so an account number slipped into one is refused, not dropped quietly."""

    model_config = ConfigDict(extra="forbid")


class LineFields(Strict):
    """One line item as the invoice prints it."""

    description: str
    quantity: int
    unit: str
    unit_price: int
    amount: int  # As printed; the checks compare it with quantity times unit price.


class AccountMention(BaseModel):
    """A bank account as a document prints it. Never paid: payouts use the account on file."""

    account_number: str
    bank_name: str | None  # None when the document names no bank next to the number.
    holder_name: str | None  # None when no "Atas Nama" or "a.n." follows the number.


class InvoiceDetails(Strict):
    """Everything an invoice prints except bank accounts: what the agent may report.

    `draft_payout` takes this, not `InvoiceFields`, so the model has no field to put an
    account number in (D26). Code reads the accounts from the document text itself.
    """

    number: str | None
    issued_on: date | None
    due_on: date | None  # None on a nota, which prints no due date.
    po_number: str | None  # None on a nota.
    delivery_number: str | None
    npwps: list[str]  # Every NPWP printed: the supplier's and the buyer's.
    lines: list[LineFields]
    dpp: int | None  # None when no subtotal is printed (a nota); the lines then make it.
    ppn: int | None  # None when no PPN line is printed (a supplier that isn't PKP).
    down_payment: int  # 0 when none is deducted.
    total: int | None

    def missing(self) -> list[str]:
        """The fields drafting needs that weren't read."""
        missing: list[str] = []
        if self.number is None:
            missing.append("number")
        if self.issued_on is None:
            missing.append("issued_on")
        if self.total is None:
            missing.append("total")
        if not self.lines:
            missing.append("lines")
        return missing

    def subtotal(self) -> int:
        """The printed DPP, or the sum of the lines when none is printed."""
        if self.dpp is not None:
            return self.dpp
        return sum(line.amount for line in self.lines)

    def adds_up(self) -> bool:
        """Every line, the subtotal and the total agree with each other."""
        if self.missing() or self.total is None:
            return False
        lines_agree = all(line.quantity * line.unit_price == line.amount for line in self.lines)
        lines_make_subtotal = sum(line.amount for line in self.lines) == self.subtotal()
        total_agrees = self.subtotal() + (self.ppn or 0) - self.down_payment == self.total
        return lines_agree and lines_make_subtotal and total_agrees


class InvoiceFields(InvoiceDetails):
    """An invoice as code read it: its details plus the bank accounts it prints, which the
    checks compare with the account on file."""

    pay_to: AccountMention | None  # The account the invoice's payment section names.
    # Account-like numbers printed anywhere else, e.g. in a note asking to "also pay" one.
    other_account_numbers: list[str]


class FakturFields(Strict):
    """What the faktur pajak (the tax invoice) prints."""

    number: str | None  # 17 digits.
    replaces: str | None  # The faktur this one replaces; None for a normal faktur.
    selling_price: int | None  # "Harga Jual / Penggantian": the invoice's DPP.
    dpp_nilai_lain: int | None
    ppn: int | None


class CreditNoteFields(Strict):
    """What a credit note prints."""

    number: str | None
    invoice_number: str | None  # The invoice it reduces.
    amount: int | None  # The reduction, PPN included.


class AccountLetterFields(BaseModel):
    """What a letter asking to change the bank account prints."""

    new_account: AccountMention | None


# The kinds the agent reads, and its readings. An account letter isn't one: code reads it
# even on the agent's path, since the agent never reports accounts (D26).
AgentKind = Literal["invoice", "faktur", "credit_note"]
AgentReading = InvoiceDetails | FakturFields | CreditNoteFields
