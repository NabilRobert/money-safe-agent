"""How amounts, dates and the spelled-out total (terbilang) are printed.

Real Indonesian documents print the same number many ways (04, "Formats vary"). The
english_commas style is the trap: "IDR 4,750,000" is four million, but read as Indonesian
"4,750" would be 4.75. Each style is printed exactly; nothing here parses.
"""

from datetime import date

from num2words import num2words

from docgen.keys import AmountStyle, DateStyle, Language

ONE_JUTA = 1_000_000
# "Rp4,75 jt" shows at most two decimals of a juta, so it only fits multiples of 10.000.
JUTA_STEP = 10_000

MONTHS = {
    "id": [
        "Januari", "Februari", "Maret", "April", "Mei", "Juni",
        "Juli", "Agustus", "September", "Oktober", "November", "Desember",
    ],
    "en": [
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ],
}  # fmt: skip


def group_thousands(amount: int, separator: str) -> str:
    """1234567 with "." gives "1.234.567"."""
    return f"{amount:,}".replace(",", separator)


def can_print_as_juta(amount: int) -> bool:
    return amount >= ONE_JUTA and amount % JUTA_STEP == 0


def format_juta(amount: int) -> str:
    """4750000 gives "Rp4,75 jt"; trailing zero decimals are dropped."""
    whole, rest = divmod(amount, ONE_JUTA)
    decimals = f"{rest // JUTA_STEP:02d}".rstrip("0")
    return f"Rp{whole},{decimals} jt" if decimals else f"Rp{whole} jt"


def format_amount(amount: int, style: AmountStyle) -> str:
    """Print whole rupiah in `style`. A negative amount (a deduction) gets a leading minus.

    The juta style falls back to the dotted one when the amount isn't a round juta figure,
    as a person writing "jt" would only do for round numbers.
    """
    sign = "-" if amount < 0 else ""
    amount = abs(amount)
    if style == "spaced_decimals":
        return f"{sign}Rp {group_thousands(amount, '.')},00"
    if style == "english_commas":
        return f"{sign}IDR {group_thousands(amount, ',')}"
    if style == "juta" and can_print_as_juta(amount):
        return sign + format_juta(amount)
    return f"{sign}Rp{group_thousands(amount, '.')}"


def format_date(day: date, style: DateStyle, language: Language) -> str:
    if style == "slashed":
        return day.strftime("%d/%m/%Y")
    if style == "iso":
        return day.isoformat()
    month_names = MONTHS["en" if language == "en" else "id"]
    return f"{day.day} {month_names[day.month - 1]} {day.year}"


def terbilang(amount: int, language: Language) -> str:
    """The total in words, as printed under it: "Sebelas juta seratus ribu rupiah"."""
    words = num2words(amount, lang="en" if language == "en" else "id")
    return f"{words} rupiah".capitalize()
