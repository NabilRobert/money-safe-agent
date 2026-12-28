"""Reads an invoice's fields from its text with rules: no model.

Each field is the value printed after one of its labels. Line items are rows that end in
a quantity, a unit, a unit price and an amount (or, on a nota, "@ price, quantity, unit,
amount"). What isn't found stays None; `ladder.py` decides whether that is enough.
"""

import re
from typing import Final

from app.reading.fields import AccountMention, InvoiceDetails, InvoiceFields, LineFields
from app.reading.patterns import (
    ACCOUNT_NUMBER,
    AMOUNT,
    DATE,
    DOCUMENT_NUMBER,
    NPWP,
    after_label,
    normalise,
    to_amount,
    to_date,
)

# Longest label first, so "Nomor / Number" wins over "Nomor". Lookarounds keep "Number"
# out of "PO Number" and "Account Number", and "No." out of "No. PO" and "No. Rekening".
# A bare number after "No." is a street number ("Jl. Merdeka No. 824"), so that label
# needs a letter, slash or dash in its value.
NUMBER_LABELS: Final = (
    r"Nomor / Number",
    r"\bNomor(?! PO)",
    r"(?<!PO )(?<!Account )\bNumber",
    r"\bNo\.(?!\s*(?:PO|Rekening|Surat|BAST))(?=[ \t]*\S*[A-Za-z/\-])",
)
DATE_LABELS: Final = (r"Tanggal / Date", r"\bTanggal", r"(?<!Due )\bDate")
DUE_LABELS: Final = (r"Jatuh Tempo / Due Date", r"Jatuh Tempo", r"Due Date")
PO_LABELS: Final = (r"No\. PO / PO Number", r"No\. PO", r"PO Number")
DELIVERY_LABELS: Final = (
    r"No\. Surat Jalan / BAST / Delivery Note",
    r"No\. Surat Jalan / BAST",
    r"Delivery Note",
)
SUBTOTAL_LABELS: Final = (r"Subtotal \(DPP\) / Subtotal", r"Subtotal \(DPP\)", r"Subtotal")
# The PPN label is followed by its rate ("12% x 11/12") before the amount.
PPN_LABELS: Final = (r"PPN / VAT \(PPN\)[^\n]*?", r"VAT \(PPN\)[^\n]*?", r"\bPPN\b[^\n]*?")
DOWN_PAYMENT_LABELS: Final = (r"Uang Muka / Down Payment", r"Uang Muka", r"Down Payment")
TOTAL_LABELS: Final = (r"Total Tagihan / Total Due", r"Total Tagihan", r"Total Due")
ACCOUNT_LABELS: Final = (r"No\. Rekening / Account Number", r"No\. Rekening", r"Account Number")
HOLDER_LABELS: Final = (r"Atas Nama / Account Holder", r"Atas Nama", r"Account Holder")

TABLE_ROW: Final = re.compile(
    rf"^(?P<description>.+?) (?P<quantity>\d+) (?P<unit>[A-Za-z]+) "
    rf"(?P<unit_price>{AMOUNT}) (?P<amount>{AMOUNT})$"
)
NOTA_ROW: Final = re.compile(
    rf"^(?P<description>.+?) @ (?P<unit_price>{AMOUNT}) (?P<quantity>\d+) (?P<unit>\S+) "
    rf"(?P<amount>{AMOUNT})$"
)
# A nota prints its account on one line: "Bank BCA 1234567890 a.n. UD Contoh".
NOTA_ACCOUNT: Final = re.compile(
    r"^Bank (?P<bank>.+?) (?P<number>\d{10,15}) a\.n\. (?P<holder>.+)$", re.MULTILINE
)


def read_invoice(text: str) -> InvoiceFields:
    """Every field the rules find in the invoice's text; a field not found is None."""
    clean = normalise(text)
    pay_to = read_pay_to(clean)
    return InvoiceFields(
        number=after_label(clean, NUMBER_LABELS, DOCUMENT_NUMBER),
        issued_on=to_date(after_label(clean, DATE_LABELS, DATE)),
        due_on=to_date(after_label(clean, DUE_LABELS, DATE)),
        po_number=after_label(clean, PO_LABELS, DOCUMENT_NUMBER),
        delivery_number=after_label(clean, DELIVERY_LABELS, DOCUMENT_NUMBER),
        npwps=re.findall(rf"NPWP\s*:?\s*({NPWP})", clean),
        lines=read_lines(clean),
        dpp=to_amount(after_label(clean, SUBTOTAL_LABELS, AMOUNT)),
        ppn=to_amount(after_label(clean, PPN_LABELS, AMOUNT)),
        down_payment=to_amount(after_label(clean, DOWN_PAYMENT_LABELS, AMOUNT)) or 0,
        total=to_amount(after_label(clean, TOTAL_LABELS, AMOUNT)),
        pay_to=pay_to,
        other_account_numbers=other_accounts(clean, pay_to),
    )


def with_accounts_from(details: InvoiceDetails, text: str) -> InvoiceFields:
    """Another reader's invoice details (the agent's), with the bank accounts code reads
    from the same text. The agent never reports an account (D26)."""
    clean = normalise(text)
    pay_to = read_pay_to(clean)
    accounts = {"pay_to": pay_to, "other_account_numbers": other_accounts(clean, pay_to)}
    return InvoiceFields.model_validate({**details.model_dump(), **accounts})


def read_lines(clean: str) -> list[LineFields]:
    """The line items: each row shaped like a table row or a nota's "@ price" row."""
    lines: list[LineFields] = []
    for row in clean.splitlines():
        match = TABLE_ROW.match(row)
        if match is None:
            match = NOTA_ROW.match(row)
        if match is None:
            continue
        unit_price = to_amount(match.group("unit_price"))
        amount = to_amount(match.group("amount"))
        if unit_price is None or amount is None:
            continue
        lines.append(
            LineFields(
                description=match.group("description"),
                quantity=int(match.group("quantity")),
                unit=match.group("unit"),
                unit_price=unit_price,
                amount=amount,
            )
        )
    return lines


def read_pay_to(clean: str) -> AccountMention | None:
    """The account in the payment section, labelled or on a nota's one line."""
    number = after_label(clean, ACCOUNT_LABELS, ACCOUNT_NUMBER)
    if number is not None:
        bank = after_label(clean, (r"^Bank",), r"[^\n]+")
        holder = after_label(clean, HOLDER_LABELS, r"[^\n]+")
        return AccountMention(account_number=number, bank_name=bank, holder_name=holder)
    nota = NOTA_ACCOUNT.search(clean)
    if nota is None:
        return None
    return AccountMention(
        account_number=nota.group("number"),
        bank_name=nota.group("bank"),
        holder_name=nota.group("holder"),
    )


def other_accounts(clean: str, pay_to: AccountMention | None) -> list[str]:
    """Account-like numbers other than the payment section's, in the order printed."""
    paid = pay_to.account_number if pay_to else None
    others: list[str] = []
    for number in re.findall(ACCOUNT_NUMBER, clean):
        if number != paid and number not in others:
            others.append(number)
    return others
