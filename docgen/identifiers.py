"""Identifiers on Indonesian business documents: NPWP, NITKU, faktur numbers, document
numbers and bank account numbers.

Every value is random and fictional. The formats follow 02 §3: a company NPWP is 16 digits
(the old 15-digit number with a leading 0), and a Coretax faktur number is 17 digits (a
2-digit transaction code, a 2-digit status code and a 13-digit DJP serial).
"""

import random
import re
from datetime import date

NPWP_DIGITS = 16
OLD_NPWP_DIGITS = 15
# NITKU is the NPWP plus a 6-digit place-of-business number; 000000 is the head office.
# Its 22-digit total length is unverified (02 §3).
HEAD_OFFICE_SUFFIX = "000000"
FAKTUR_SERIAL_DIGITS = 13
# 04 is the transaction code for DPP nilai lain 11/12: stated by DJP to the press, as the
# code list in PER-11/PJ/2025 Lampiran D was not readable (08-decisions, D27).
FAKTUR_TRANSACTION_CODE = "04"
FAKTUR_STATUS_NORMAL = "00"
FAKTUR_STATUS_REPLACEMENT = "01"
ROMAN_MONTHS = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]


def random_digits(rng: random.Random, count: int) -> str:
    """`count` digits; the first is never 0, so the length survives a round trip as a number."""
    first = str(rng.randint(1, 9))
    return first + "".join(str(rng.randint(0, 9)) for _ in range(count - 1))


def company_npwp(rng: random.Random) -> str:
    return "0" + random_digits(rng, OLD_NPWP_DIGITS)


def nitku(npwp: str) -> str:
    return npwp + HEAD_OFFICE_SUFFIX


def faktur_number(rng: random.Random, *, is_replacement: bool = False) -> str:
    status = FAKTUR_STATUS_REPLACEMENT if is_replacement else FAKTUR_STATUS_NORMAL
    return FAKTUR_TRANSACTION_CODE + status + random_digits(rng, FAKTUR_SERIAL_DIGITS)


def account_number(rng: random.Random, length: int) -> str:
    return random_digits(rng, length)


def document_number(rng: random.Random, prefix: str, day: date, initials: str) -> str:
    """A document number in one of the shapes Indonesian offices use, picked at random.

    Roman-numeral months ("012/CV-ST/XI/2026") are common on Indonesian letters and invoices.
    """
    serial = rng.randint(1, 999)
    shapes = [
        f"{prefix}/{day.year}/{day.month:02d}/{serial:04d}",
        f"{prefix}-{serial:04d}",
        f"{serial:03d}/{initials}/{ROMAN_MONTHS[day.month - 1]}/{day.year}",
        f"{prefix}{day.strftime('%y%m')}{serial:03d}",
    ]
    return rng.choice(shapes)


def respell_number(number: str) -> str:
    """The same document number written slightly differently, as a re-sent duplicate often is
    (02 §7: INV-001 and INV001). Separators are dropped; a number without any gets one."""
    without_separators = re.sub(r"[-/ ]", "", number)
    if without_separators != number:
        return without_separators
    return f"{number[:3]}-{number[3:]}"


def initials_of(name: str) -> str:
    """ "CV Sinar Teknik" gives "CV-ST": the legal form, then each word's first letter."""
    form, *words = name.split()
    return form + "-" + "".join(word[0].upper() for word in words)
