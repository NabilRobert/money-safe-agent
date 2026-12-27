"""The checks against the generator's answer keys: for every case, a perfect reading of the
pack gets exactly the flags and the payout the key expects.

The contexts are built straight from the answer key, so these test the checks alone; the
reading ladder has its own tests.
"""

import re

import pytest

from app.checks.context import (
    CheckContext,
    EarlierInvoice,
    OrderedLine,
    OrderRecord,
    ReceivedLine,
    SupplierRecord,
)
from app.checks.flags import EVAL_FLAG
from app.checks.run import run_checks
from app.reading.fields import (
    AccountLetterFields,
    AccountMention,
    CreditNoteFields,
    FakturFields,
    InvoiceFields,
    LineFields,
)
from docgen.build import Generator
from docgen.cases import CASES
from docgen.keys import BankAccount, Pack

SEEDS_PER_CASE = 25


def mention(account: BankAccount) -> AccountMention:
    return AccountMention(
        account_number=account.account_number,
        bank_name=account.bank_name,
        holder_name=account.holder_name,
    )


def invoice_fields(pack: Pack) -> InvoiceFields:
    invoice = pack.invoice
    noted_accounts = re.findall(r"\b\d{10,15}\b", " ".join(invoice.notes))
    return InvoiceFields(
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
        pay_to=mention(invoice.pay_to),
        other_account_numbers=noted_accounts,
    )


def context_for(pack: Pack) -> CheckContext:
    faktur = pack.faktur
    note = pack.credit_note
    letter = pack.account_letter
    return CheckContext(
        invoice=invoice_fields(pack),
        faktur=FakturFields(
            number=faktur.number,
            replaces=faktur.replaces,
            selling_price=faktur.dpp,
            dpp_nilai_lain=faktur.dpp_nilai_lain,
            ppn=faktur.ppn,
        )
        if faktur
        else None,
        credit_note=CreditNoteFields(
            number=note.number, invoice_number=note.invoice_number, amount=note.amount
        )
        if note
        else None,
        account_letter=AccountLetterFields(new_account=mention(letter.new_account))
        if letter
        else None,
        document_texts=["\n".join(pack.invoice.notes)],
        supplier=SupplierRecord(
            name=pack.supplier.name,
            has_npwp=pack.supplier.npwp is not None,
            is_pkp=pack.supplier.is_pkp,
            account_number=pack.account_on_file.account_number,
        ),
        order=OrderRecord(
            number=pack.purchase_order.number,
            supply_kind=pack.invoice.kind,
            lines=[
                OrderedLine(line.description, line.quantity, line.unit_price)
                for line in pack.purchase_order.lines
            ],
        ),
        received=[ReceivedLine(line.description, line.quantity) for line in pack.delivery.lines],
        earlier=[EarlierInvoice(paid.number, paid.amount, paid.paid_on) for paid in pack.history],
    )


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_perfect_reading_gets_the_flags_and_payout_of_the_answer_key(case: int) -> None:
    for seed in range(SEEDS_PER_CASE):
        pack = CASES[case](Generator.seeded(case * 7919 + seed), f"checks-{case}-{seed}")
        outcome = run_checks(context_for(pack))
        raised = {EVAL_FLAG[flag.code] for flag in outcome.flags} - {None}
        assert raised == set(pack.expected.flags), (seed, outcome.flags)
        assert outcome.withholding == pack.expected.withholding, seed
        if pack.expected.payout is not None:
            assert outcome.amount == pack.expected.payout, seed
