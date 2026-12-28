"""The words Indonesian business documents print, as patterns, and helpers to find a value
after its label.

Labels come in Indonesian, English or both ("Jatuh Tempo / Due Date"), as in the
published Jurnal, Accurate and Paper.id templates (04). The list was written for those
templates and checked on the generated packs; how well it does on real documents isn't
measured, which is why an incomplete reading goes to the agent instead of being guessed.
"""

import re
from datetime import date
from typing import Final

from app.parsing.amount import parse_amount

# "Rp1.234.567", "Rp 1.234.567,00", "Rp4,75 jt", "IDR 1,234,567", with an optional minus.
AMOUNT: Final = r"-?(?:Rp|IDR)\s?\d[\d.,]*(?:\s?(?:jt|juta)\b)?"
DATE: Final = r"\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4}|\d{1,2} [A-Za-z]+ \d{4}"
# A document number: one token with at least one digit ("INV-001", "828/PT-UAT/IX/2026"),
# starting and ending with a letter or digit, so OCR noise ("INV2610494_") and a full stop
# after the number are left off.
DOCUMENT_NUMBER: Final = r"(?=[\w/.\-]*\d)[A-Za-z0-9](?:[\w/.\-]*[A-Za-z0-9])?"
NPWP: Final = r"\d{16}"
# Indonesian account numbers are 10 to 15 digits; NPWP (16), faktur (17) and NITKU (22)
# numbers are longer, so the word boundaries keep them out.
ACCOUNT_NUMBER: Final = r"\b\d{10,15}\b"

MONTHS: Final[dict[str, int]] = {
    "januari": 1,
    "january": 1,
    "februari": 2,
    "february": 2,
    "maret": 3,
    "march": 3,
    "april": 4,
    "mei": 5,
    "may": 5,
    "juni": 6,
    "june": 6,
    "juli": 7,
    "july": 7,
    "agustus": 8,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "october": 10,
    "november": 11,
    "desember": 12,
    "december": 12,
}


def normalise(text: str) -> str:
    """Runs of spaces, tabs and no-break spaces become one space, so patterns ignore layout."""
    lines = (re.sub(r"[ \t\xa0]+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def after_label(text: str, labels: tuple[str, ...], value: str) -> str | None:
    """The first `value` printed right after one of `labels` (tried in order), or None.

    The value must be on the label's own line. OCR of a two-column layout puts labels and
    values on separate lines, and taking the next line read "824" as an invoice number.
    """
    for label in labels:
        pattern = rf"(?:{label})[ \t]*:?[ \t]*(?P<value>{value})"
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            return match.group("value")
    return None


def to_amount(printed: str | None) -> int | None:
    """Whole rupiah from a printed amount; None if absent or not one clear amount."""
    if printed is None:
        return None
    reading = parse_amount(printed.removeprefix("-"))
    return reading if isinstance(reading, int) else None


def to_date(printed: str | None) -> date | None:
    """A date in any of the three printed forms; None if absent or not a real date."""
    if printed is None:
        return None
    try:
        if "-" in printed:
            return date.fromisoformat(printed)
        if "/" in printed:
            day, month, year = (int(part) for part in printed.split("/"))
            return date(year, month, day)
        day_text, month_name, year_text = printed.split(" ")
        month = MONTHS.get(month_name.lower())
        if month is None:
            return None  # Not a month name we know.
        return date(int(year_text), month, int(day_text))
    except ValueError:
        return None
