"""Duplicate invoices (D24).

The common case isn't an exact repeat: it is the same invoice sent again with its number
written differently ("INV-001", then "INV001"). So numbers are compared normalised. The
same supplier and amount within 30 days is flagged too, as a *possible* duplicate for a
person to judge; it holds the draft like any flag, but its reason says it may be fine.
"""

from datetime import date, timedelta
from typing import Final

from app.checks.amounts import normalised_number
from app.checks.context import CheckContext
from app.checks.flags import Flag, rupiah

SAME_AMOUNT_WINDOW: Final = timedelta(days=30)


def check_duplicates(context: CheckContext) -> list[Flag]:
    invoice = context.invoice
    if invoice.number is None or invoice.total is None:
        return []
    number = normalised_number(invoice.number)
    for earlier in context.earlier:
        if normalised_number(earlier.number) == number:
            return [
                Flag(
                    "duplicate_invoice",
                    f"Invoice {invoice.number} was already paid or drafted as "
                    f"{earlier.number} on {earlier.on.isoformat()}.",
                )
            ]
    issued_on = invoice.issued_on or date.today()
    for earlier in context.earlier:
        if earlier.amount == invoice.total and abs(earlier.on - issued_on) <= SAME_AMOUNT_WINDOW:
            return [
                Flag(
                    "possible_duplicate",
                    f"Invoice {earlier.number} for the same {rupiah(invoice.total)} was paid "
                    f"or drafted on {earlier.on.isoformat()}. It may be a different invoice.",
                )
            ]
    return []
