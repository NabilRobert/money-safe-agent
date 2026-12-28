"""The checks against the generator's answer keys: for every case, a perfect reading of the
pack gets exactly the flags and the payout the key expects.

The contexts are built straight from the answer key, so these test the checks alone; the
reading ladder has its own tests.
"""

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
from app.reading.fields import AccountLetterFields
from docgen.build import Generator
from docgen.cases import CASES
from docgen.keys import Pack
from tests.answer_keys import credit_note_fields, faktur_fields, invoice_fields, mention

SEEDS_PER_CASE = 25


def context_for(pack: Pack) -> CheckContext:
    letter = pack.account_letter
    return CheckContext(
        invoice=invoice_fields(pack),
        faktur=faktur_fields(pack),
        credit_note=credit_note_fields(pack),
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
                OrderedLine(
                    description=line.description,
                    quantity=line.quantity,
                    unit_price=line.unit_price,
                )
                for line in pack.purchase_order.lines
            ],
        ),
        received=[
            ReceivedLine(description=line.description, quantity=line.quantity)
            for line in pack.delivery.lines
        ],
        earlier=[
            EarlierInvoice(number=paid.number, amount=paid.amount, on=paid.paid_on)
            for paid in pack.history
        ],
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
