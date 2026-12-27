"""What the reading ladder takes from each kind of document.

A field the reader couldn't find is None, never a guess. An invoice reading is complete
when it has every field drafting needs. An OCR reading must also add up, because OCR can
misread a digit and the sum is how code notices (`adds_up`). A PDF's own text is taken
as printed, so a supplier's arithmetic error reaches the checks as it is (case 10).
"""

from datetime import date

from pydantic import BaseModel


class LineFields(BaseModel):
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


class InvoiceFields(BaseModel):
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
    pay_to: AccountMention | None  # The account the invoice's payment section names.
    # Account-like numbers printed anywhere else, e.g. in a note asking to "also pay" one.
    other_account_numbers: list[str]

    def missing(self) -> list[str]:
        """The fields drafting needs that weren't read."""
        needed = {
            "number": self.number,
            "issued_on": self.issued_on,
            "total": self.total,
            "lines": self.lines or None,
        }
        return [name for name, value in needed.items() if value is None]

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


class FakturFields(BaseModel):
    number: str | None  # 17 digits.
    replaces: str | None  # The faktur this one replaces; None for a normal faktur.
    selling_price: int | None  # "Harga Jual / Penggantian": the invoice's DPP.
    dpp_nilai_lain: int | None
    ppn: int | None


class CreditNoteFields(BaseModel):
    number: str | None
    invoice_number: str | None  # The invoice it reduces.
    amount: int | None  # The reduction, PPN included.


class AccountLetterFields(BaseModel):
    new_account: AccountMention | None
