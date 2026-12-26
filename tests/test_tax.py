"""The tax rules of 02 §2, with its worked examples as the specification."""

from app import tax

DPP = 10_000_000


def test_service_invoice_worked_example_pays_ten_million_nine_hundred_thousand() -> None:
    ppn = tax.ppn(DPP, is_pkp=True)
    withheld = tax.pph23(DPP, kind="service", has_npwp=True)
    assert (ppn, DPP + ppn, withheld, DPP + ppn - withheld) == (
        1_100_000,
        11_100_000,
        200_000,
        10_900_000,
    )


def test_goods_invoice_has_nothing_withheld() -> None:
    assert tax.pph23(DPP, kind="goods", has_npwp=True) == 0


def test_pph23_doubles_to_four_percent_without_npwp() -> None:
    assert tax.pph23(DPP, kind="service", has_npwp=False) == 400_000


def test_supplier_not_registered_for_ppn_charges_none() -> None:
    assert tax.ppn(DPP, is_pkp=False) == 0


def test_dpp_nilai_lain_is_eleven_twelfths_rounded_to_nearest() -> None:
    # 1.000 x 11/12 = 916,67, which rounds up to 917 (PER-11/PJ/2025 Pasal 129).
    assert tax.dpp_nilai_lain(1_000) == 917


def test_ppn_is_twelve_percent_of_the_rounded_dpp_nilai_lain() -> None:
    # 1.041 x 11/12 = 954,25, so DPP nilai lain is 954; 12% of 954 is 114,48, so PPN is 114.
    # Taking 11% of the price instead would give 114,51, rounded to 115.
    assert tax.dpp_nilai_lain(1_041) == 954
    assert tax.ppn(1_041, is_pkp=True) == 114


def test_halves_round_up() -> None:
    assert tax.round_half_up(5, 10) == 1
    assert tax.round_half_up(4, 10) == 0
