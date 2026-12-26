"""How the generator prints amounts, dates, terbilang and identifiers."""

import random
import re
from datetime import date

import pytest

from docgen import formats, identifiers
from docgen.keys import AmountStyle

DAY = date(2026, 11, 20)


@pytest.mark.parametrize(
    ("amount", "style", "printed"),
    [
        (1_234_567, "dotted", "Rp1.234.567"),
        (1_234_567, "spaced_decimals", "Rp 1.234.567,00"),
        (4_750_000, "juta", "Rp4,75 jt"),
        (12_000_000, "juta", "Rp12 jt"),
        (4_750_000, "english_commas", "IDR 4,750,000"),
        (-450_000, "dotted", "-Rp450.000"),
    ],
)
def test_amount_is_printed_as(amount: int, style: AmountStyle, printed: str) -> None:
    assert formats.format_amount(amount, style) == printed


def test_juta_style_falls_back_to_dotted_for_an_amount_that_isnt_round() -> None:
    assert formats.format_amount(1_234_567, "juta") == "Rp1.234.567"


def test_dates_print_in_indonesian_english_and_iso() -> None:
    assert formats.format_date(DAY, "long", "id") == "20 November 2026"
    assert formats.format_date(date(2026, 8, 1), "long", "id") == "1 Agustus 2026"
    assert formats.format_date(date(2026, 8, 1), "long", "en") == "1 August 2026"
    assert formats.format_date(DAY, "slashed", "both") == "20/11/2026"
    assert formats.format_date(DAY, "iso", "id") == "2026-11-20"


def test_terbilang_spells_the_total_in_indonesian() -> None:
    assert formats.terbilang(11_100_000, "id") == "Sebelas juta seratus ribu rupiah"


def test_company_npwp_is_sixteen_digits_with_a_leading_zero() -> None:
    npwp = identifiers.company_npwp(random.Random(1))
    assert re.fullmatch(r"0\d{15}", npwp)
    assert identifiers.nitku(npwp) == npwp + "000000"


def test_faktur_number_is_seventeen_digits_with_code_04_and_its_status() -> None:
    rng = random.Random(1)
    assert re.fullmatch(r"0400\d{13}", identifiers.faktur_number(rng))
    assert re.fullmatch(r"0401\d{13}", identifiers.faktur_number(rng, is_replacement=True))


@pytest.mark.parametrize(
    ("number", "respelled"),
    [
        ("INV-0042", "INV0042"),
        ("012/CV-ST/XI/2026", "012CVSTXI2026"),
        ("INV2611042", "INV-2611042"),
    ],
)
def test_a_resent_duplicate_respells_the_number(number: str, respelled: str) -> None:
    assert identifiers.respell_number(number) == respelled
