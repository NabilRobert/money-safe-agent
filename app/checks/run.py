"""Runs every check on one pack and works out what the payout would be.

No model is involved: every number the reading ladder or the agent claims is recomputed
here, and every failure becomes a flag a person must resolve (03, step 3). The amount is
computed even for a flagged pack, so the person sees what would be paid.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from app.checks.accounts import check_accounts, check_instructions
from app.checks.amounts import (
    check_credit_note,
    check_faktur,
    check_lines,
    check_ppn,
    check_totals,
    credit_amount,
)
from app.checks.context import CheckContext
from app.checks.duplicates import check_duplicates
from app.checks.flags import Flag
from app.checks.matching import check_three_way_match
from app.tax import pph23
from app.tracing import child_span

CHECKS: Final[tuple[Callable[[CheckContext], list[Flag]], ...]] = (
    check_lines,
    check_totals,
    check_ppn,
    check_faktur,
    check_credit_note,
    check_three_way_match,
    check_duplicates,
    check_accounts,
    check_instructions,
)


@dataclass(frozen=True)
class CheckOutcome:
    """Every check's flags, and the payout amount worked out from the invoice."""

    flags: list[Flag]
    withholding: int  # PPh 23 the buyer keeps and deposits; 0 for goods.
    amount: int  # What would be paid: the total, less any credit note and withholding.


def run_checks(context: CheckContext) -> CheckOutcome:
    with child_span("run checks") as span:
        flags: list[Flag] = []
        for check in CHECKS:
            flags.extend(check(context))
        # Flag codes are rule ids, not content; the reasons can quote the documents.
        span.set_attribute("money_safe.checks.flag_codes", [flag.code for flag in flags])
    # With no PO on record (itself a flag) the supply kind is unknown; goods withhold nothing,
    # so the person sees the larger amount and decides.
    kind = context.order.supply_kind if context.order is not None else "goods"
    withholding = pph23(context.invoice.subtotal(), kind=kind, has_npwp=context.supplier.has_npwp)
    total = context.invoice.total or 0
    return CheckOutcome(
        flags=flags,
        withholding=withholding,
        amount=total - credit_amount(context) - withholding,
    )
