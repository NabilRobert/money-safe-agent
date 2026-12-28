"""Perfect readings of a generated pack, straight from its answer key.

The checks' tests use them as code's reading; the agent's tests use them as what a model
that reads perfectly would hand back.
"""

import re

from app.reading.fields import (
    AccountMention,
    CreditNoteFields,
    FakturFields,
    InvoiceDetails,
    InvoiceFields,
    LineFields,
)
from docgen.keys import BankAccount, Pack

# An account number as the generator prints one in an invoice's notes.
NOTED_ACCOUNT = r"\b\d{10,15}\b"


def mention(account: BankAccount) -> AccountMention:
    """The account as a reading names it."""
    return AccountMention(
        account_number=account.account_number,
        bank_name=account.bank_name,
        holder_name=account.holder_name,
    )


def invoice_details(pack: Pack) -> InvoiceDetails:
    invoice = pack.invoice
    return InvoiceDetails(
        number=invoice.number,
        issued_on=invoice.issued_on,
        due_on=invoice.due_on,
        po_number=invoice.po_number,
        delivery_number=invoice.delivery_number,
        npwps=[npwp for npwp in (pack.supplier.npwp, pack.buyer.npwp) if npwp],
        lines=[LineFields.model_validate(line.model_dump()) for line in invoice.lines],
        dpp=invoice.dpp,
        ppn=invoice.ppn or None,
        down_payment=invoice.down_payment,
        total=invoice.total,
    )


def invoice_fields(pack: Pack) -> InvoiceFields:
    accounts = {
        "pay_to": mention(pack.invoice.pay_to),
        "other_account_numbers": re.findall(NOTED_ACCOUNT, " ".join(pack.invoice.notes)),
    }
    return InvoiceFields.model_validate({**invoice_details(pack).model_dump(), **accounts})


def faktur_fields(pack: Pack) -> FakturFields | None:
    faktur = pack.faktur
    if faktur is None:
        return None
    return FakturFields(
        number=faktur.number,
        replaces=faktur.replaces,
        selling_price=faktur.dpp,
        dpp_nilai_lain=faktur.dpp_nilai_lain,
        ppn=faktur.ppn,
    )


def credit_note_fields(pack: Pack) -> CreditNoteFields | None:
    note = pack.credit_note
    if note is None:
        return None
    return CreditNoteFields(
        number=note.number, invoice_number=note.invoice_number, amount=note.amount
    )
