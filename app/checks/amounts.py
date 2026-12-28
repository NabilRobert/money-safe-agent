"""The invoice's arithmetic and tax, redone in code (03, step 3).

Every line, the subtotal, PPN and the total are recomputed from what was read, and PPN
from the tax rules the generator also uses (`app/tax.py`). The faktur must carry the
invoice's numbers, and a credit note must name this invoice.
"""

from app.checks.context import CheckContext
from app.checks.flags import Flag, rupiah
from app.tax import dpp_nilai_lain, ppn


def check_lines(context: CheckContext) -> list[Flag]:
    flags: list[Flag] = []
    for line in context.invoice.lines:
        expected = line.quantity * line.unit_price
        if line.amount != expected:
            flags.append(
                Flag(
                    "line_amount_wrong",
                    f"The line '{line.description}' says {rupiah(line.amount)}, but "
                    f"{line.quantity} x {rupiah(line.unit_price)} is {rupiah(expected)}.",
                )
            )
    return flags


def check_totals(context: CheckContext) -> list[Flag]:
    invoice = context.invoice
    flags: list[Flag] = []
    lines_sum = sum(line.amount for line in invoice.lines)
    if invoice.dpp is not None and invoice.dpp != lines_sum:
        flags.append(
            Flag(
                "lines_do_not_make_subtotal",
                f"The lines add up to {rupiah(lines_sum)}, but the subtotal (DPP) printed is "
                f"{rupiah(invoice.dpp)}.",
            )
        )
    expected_total = invoice.subtotal() + (invoice.ppn or 0) - invoice.down_payment
    if invoice.total is not None and invoice.total != expected_total:
        flags.append(
            Flag(
                "total_wrong",
                f"The total printed is {rupiah(invoice.total)}, but DPP plus PPN less any "
                f"down payment is {rupiah(expected_total)}.",
            )
        )
    return flags


def check_ppn(context: CheckContext) -> list[Flag]:
    printed = context.invoice.ppn or 0
    expected = ppn(context.invoice.subtotal(), is_pkp=context.supplier.is_pkp)
    if printed == expected:
        return []
    if not context.supplier.is_pkp:
        reason = f"The invoice charges PPN of {rupiah(printed)}, but the supplier isn't PKP."
    else:
        reason = (
            f"PPN printed is {rupiah(printed)}; 12% of DPP nilai lain (11/12 of "
            f"{rupiah(context.invoice.subtotal())}) is {rupiah(expected)}."
        )
    return [Flag("ppn_wrong", reason)]


def check_faktur(context: CheckContext) -> list[Flag]:
    faktur = context.faktur
    if faktur is None:
        if context.supplier.is_pkp:
            return [Flag("faktur_missing", "The supplier is PKP, but the pack has no faktur.")]
        return []
    dpp = context.invoice.subtotal()
    expected = (dpp, dpp_nilai_lain(dpp), context.invoice.ppn or 0)
    printed = (faktur.selling_price, faktur.dpp_nilai_lain, faktur.ppn)
    if printed == expected:
        return []
    return [
        Flag(
            "faktur_mismatch",
            f"The faktur's selling price, DPP nilai lain and PPN don't match the invoice: "
            f"expected {', '.join(rupiah(amount) for amount in expected)}.",
        )
    ]


def check_credit_note(context: CheckContext) -> list[Flag]:
    note = context.credit_note
    if note is None or note.invoice_number is None:
        return []
    invoice_number = context.invoice.number or ""
    if normalised_number(note.invoice_number) == normalised_number(invoice_number):
        return []
    return [
        Flag(
            "credit_note_mismatch",
            f"The credit note is for invoice {note.invoice_number}, not {invoice_number}.",
        )
    ]


def normalised_number(number: str) -> str:
    """ "INV-001", "inv 001" and "INV001" are one invoice number (D24)."""
    return "".join(character for character in number.upper() if character.isalnum())


def credit_amount(context: CheckContext) -> int:
    """The credit note's reduction when it names this invoice, else 0."""
    note = context.credit_note
    if note is None or note.amount is None:
        return 0
    names_another_invoice = len(check_credit_note(context)) > 0
    if names_another_invoice:
        return 0
    return note.amount
