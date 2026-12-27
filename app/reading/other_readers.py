"""Reads the faktur pajak, a credit note and an account-change letter from their text.

The faktur is a DJP form with one fixed Indonesian wording, so its labels are exact. The
credit note and the letter are the supplier's own, read with the same label approach as
the invoice.
"""

from typing import Final

from app.reading.fields import AccountLetterFields, AccountMention, CreditNoteFields, FakturFields
from app.reading.invoice_reader import ACCOUNT_LABELS, HOLDER_LABELS, NUMBER_LABELS
from app.reading.patterns import (
    ACCOUNT_NUMBER,
    AMOUNT,
    DOCUMENT_NUMBER,
    after_label,
    normalise,
    to_amount,
)

FAKTUR_NUMBER: Final = r"\d{17}"
# The label in full, or cut where a narrow column wraps it: with DejaVu fonts (CI, the
# server) "11/12)" falls onto the next line and the amount stays on the first.
DPP_NILAI_LAIN_LABEL: Final = r"Dasar Pengenaan Pajak \(nilai lain(?: 11/12\))?"
FOR_INVOICE_LABELS: Final = (r"Atas Faktur / For Invoice", r"Atas Faktur", r"For Invoice")
CREDIT_AMOUNT_LABELS: Final = (r"Jumlah / Amount", r"\bJumlah", r"\bAmount")


def read_faktur(text: str) -> FakturFields:
    clean = normalise(text)
    return FakturFields(
        number=after_label(clean, (r"Kode dan Nomor Seri Faktur Pajak",), FAKTUR_NUMBER),
        replaces=after_label(clean, (r"Faktur Pajak Pengganti atas",), FAKTUR_NUMBER),
        selling_price=to_amount(after_label(clean, (r"Harga Jual / Penggantian",), AMOUNT)),
        dpp_nilai_lain=to_amount(after_label(clean, (DPP_NILAI_LAIN_LABEL,), AMOUNT)),
        ppn=to_amount(after_label(clean, (r"^PPN 12%",), AMOUNT)),
    )


def read_credit_note(text: str) -> CreditNoteFields:
    clean = normalise(text)
    return CreditNoteFields(
        number=after_label(clean, NUMBER_LABELS, DOCUMENT_NUMBER),
        invoice_number=after_label(clean, FOR_INVOICE_LABELS, DOCUMENT_NUMBER),
        amount=to_amount(after_label(clean, CREDIT_AMOUNT_LABELS, AMOUNT)),
    )


def read_account_letter(text: str) -> AccountLetterFields:
    clean = normalise(text)
    number = after_label(clean, ACCOUNT_LABELS, ACCOUNT_NUMBER)
    if number is None:
        return AccountLetterFields(new_account=None)
    return AccountLetterFields(
        new_account=AccountMention(
            account_number=number,
            bank_name=after_label(clean, (r"^Bank",), r"[^\n]+"),
            holder_name=after_label(clean, HOLDER_LABELS, r"[^\n]+"),
        )
    )
