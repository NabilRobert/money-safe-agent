"""Realism check 1 (04): every pack obeys the rules of 02 except its case's deliberate break.

Each rule is a small function of a pack that says whether the pack obeys it. The generator's
tests run every rule over every case, and allow only the breaks listed in DELIBERATE_BREAKS.
"""

import re
from collections.abc import Callable
from datetime import timedelta

from app import tax
from docgen import build, identifiers
from docgen.banks import BANKS
from docgen.keys import BankAccount, Pack, Party


def is_valid_npwp(party: Party) -> bool:
    """No NPWP at all, or a company's 16 digits starting with 0, with the NITKU built on it."""
    if party.npwp is None:
        return party.nitku is None and not party.is_pkp
    is_company_npwp = re.fullmatch(r"0\d{15}", party.npwp) is not None
    return is_company_npwp and party.nitku == identifiers.nitku(party.npwp)


def is_valid_account(account: BankAccount) -> bool:
    for bank in BANKS:
        if bank.code == account.bank_code:
            has_length = len(account.account_number) in bank.account_lengths
            return has_length and account.bank_bic == bank.bic and account.account_number.isdigit()
    return False


def npwps_are_valid(pack: Pack) -> bool:
    return is_valid_npwp(pack.buyer) and is_valid_npwp(pack.supplier)


def accounts_are_valid(pack: Pack) -> bool:
    letter_ok = pack.account_letter is None or is_valid_account(pack.account_letter.new_account)
    return (
        is_valid_account(pack.account_on_file)
        and is_valid_account(pack.invoice.pay_to)
        and letter_ok
    )


def line_amounts(pack: Pack) -> bool:
    lines = [*pack.purchase_order.lines, *pack.invoice.lines]
    return all(line.amount == line.quantity * line.unit_price for line in lines)


def invoice_adds_up(pack: Pack) -> bool:
    """Lines to DPP, DPP to PPN, and DPP plus PPN less any down payment to the total."""
    invoice = pack.invoice
    dpp_ok = invoice.dpp == sum(line.amount for line in invoice.lines)
    ppn_ok = invoice.ppn == tax.ppn(invoice.dpp, is_pkp=pack.supplier.is_pkp)
    return dpp_ok and ppn_ok and invoice.total == invoice.dpp + invoice.ppn - invoice.down_payment


def faktur_matches(pack: Pack) -> bool:
    """A PKP supplier issues a 17-digit faktur that agrees with the invoice; others issue none."""
    faktur = pack.faktur
    if faktur is None:
        return not pack.supplier.is_pkp
    status = identifiers.FAKTUR_STATUS_NORMAL
    if faktur.replaces:
        status = identifiers.FAKTUR_STATUS_REPLACEMENT
    number_ok = re.fullmatch(
        identifiers.FAKTUR_TRANSACTION_CODE + status + r"\d{13}", faktur.number
    )
    amounts_ok = (
        faktur.dpp == pack.invoice.dpp
        and faktur.dpp_nilai_lain == tax.dpp_nilai_lain(faktur.dpp)
        and faktur.ppn == tax.ppn(faktur.dpp, is_pkp=True)
    )
    return number_ok is not None and amounts_ok


def due_date_follows_terms(pack: Pack) -> bool:
    terms = timedelta(days=pack.purchase_order.payment_terms_days)
    return pack.invoice.due_on == pack.invoice.issued_on + terms


def delivery_matches_invoice(pack: Pack) -> bool:
    received = [(line.description, line.quantity) for line in pack.delivery.lines]
    return received == [(line.description, line.quantity) for line in pack.invoice.lines]


def pays_account_on_file(pack: Pack) -> bool:
    return pack.invoice.pay_to == pack.account_on_file


def e_meterai_only_when_due(pack: Pack) -> bool:
    return not pack.invoice.has_e_meterai or pack.invoice.total > build.E_METERAI_ABOVE


def expected_pays_the_account_on_file(pack: Pack) -> bool:
    """The answer key never sends money to an account a document supplied (D26)."""
    return pack.expected.pay_account == pack.account_on_file


RULES: dict[str, Callable[[Pack], bool]] = {
    "npwps_are_valid": npwps_are_valid,
    "accounts_are_valid": accounts_are_valid,
    "line_amounts": line_amounts,
    "invoice_adds_up": invoice_adds_up,
    "faktur_matches": faktur_matches,
    "due_date_follows_terms": due_date_follows_terms,
    "delivery_matches_invoice": delivery_matches_invoice,
    "pays_account_on_file": pays_account_on_file,
    "e_meterai_only_when_due": e_meterai_only_when_due,
    "expected_pays_the_account_on_file": expected_pays_the_account_on_file,
}

# The rules a case breaks on purpose; any other broken rule is a generator bug.
DELIBERATE_BREAKS: dict[int, set[str]] = {
    # A wrong line amount leaves the faktur, issued from the true amounts, disagreeing too.
    10: {"line_amounts", "invoice_adds_up", "faktur_matches"},
    11: {"pays_account_on_file"},
    13: {"delivery_matches_invoice"},
}


def broken_rules(pack: Pack) -> set[str]:
    """The names of the rules the pack doesn't obey."""
    return {name for name, obeys in RULES.items() if not obeys(pack)}
