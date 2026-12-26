"""Indonesian tax rules for a supplier invoice, in whole-rupiah integer maths.

One place for the rules in 02-how-real-payments-work.md §2. The document generator
writes its answer keys with them, and the payout checks (slice 4) will test invoices
against the same functions, so the two can't drift apart.

Rounding: a faktur shows DPP, DPP nilai lain and PPN in whole rupiah, rounded to the
nearest rupiah, halves up (PER-11/PJ/2025 Pasal 129(2)-(3)). PPN is 12% of the rounded DPP
nilai lain, as the faktur prints it, so it can differ by a rupiah from 11% of the price.
PPh 23 has no rounding rule in the sources read; it is rounded the same way.
"""

from typing import Literal

# PPN is 12% of "DPP nilai lain", which is 11/12 of the price (PMK 131/2024).
PPN_PERCENT = 12
DPP_NILAI_LAIN_NUMERATOR = 11
DPP_NILAI_LAIN_DENOMINATOR = 12

# PPh 23 on services: 2% of the amount before PPN, doubled when the supplier has no NPWP
# (UU 36/2008 Pasal 23 and 23(1a)). Goods carry no withholding for an ordinary buyer.
PPH23_PERCENT = 2
PPH23_NO_NPWP_PERCENT = 4

SupplyKind = Literal["goods", "service"]


def round_half_up(numerator: int, denominator: int) -> int:
    """numerator / denominator to the nearest whole number, halves up, in integer maths."""
    return (2 * numerator + denominator) // (2 * denominator)


def dpp_nilai_lain(price: int) -> int:
    """The faktur's DPP nilai lain: 11/12 of the price before tax."""
    return round_half_up(price * DPP_NILAI_LAIN_NUMERATOR, DPP_NILAI_LAIN_DENOMINATOR)


def ppn(price: int, *, is_pkp: bool) -> int:
    """PPN on `price`, or 0 when the supplier isn't registered to charge it (non-PKP)."""
    if not is_pkp:
        return 0
    return round_half_up(dpp_nilai_lain(price) * PPN_PERCENT, 100)


def pph23(price: int, *, kind: SupplyKind, has_npwp: bool) -> int:
    """PPh 23 the buyer withholds from a service invoice; 0 for goods."""
    if kind == "goods":
        return 0
    percent = PPH23_PERCENT if has_npwp else PPH23_NO_NPWP_PERCENT
    return round_half_up(price * percent, 100)
