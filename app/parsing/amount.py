"""Reads one money amount from text: whole rupiah, or whole yen when a yen mark says so.

parse_amount answers for a text that should be exactly one amount, and
find_amounts locates amounts inside a message for message.py. Both run on the
same pattern, so anything that later passes a model's `amount_text` through
parse_amount (ADR-007) meets the rules that read a person's own message.

Money never passes through a float: digits go from the text into a Decimal and
come out as an int. When a text has two honest readings, the result is
Ambiguous, and the caller asks the person. Nothing here guesses (P3).

Yen has no minor unit in use, so a yen amount is whole yen, as a rupiah amount is
whole rupiah. The Indonesian shorthand (rb, jt, number words, slang) is rupiah
only: next to a yen mark it asks (D38, rule 2).
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final

from app.parsing.numbers import number_readings
from app.parsing.spelled import (
    AMBIGUOUS_SPELLED_AMOUNTS,
    SLANG_WORDS,
    SPELLED_AMOUNTS,
    SPELLED_NUMBER_PATTERN,
    spelled_number_readings,
)

MIN_UNITLESS_RUPIAH: Final = 1_000  # P3: "kopi 25" could be Rp25 or Rp25.000.
MAX_ENTRY_RUPIAH: Final = 1_000_000_000  # L2.
# L2's Rp1,000,000,000 at roughly Rp100 to the yen: a round cap, not a live rate.
MAX_ENTRY_YEN: Final = 10_000_000
# Marks that make an amount yen: "¥1200", "1200 yen", "1,200円", "JPY 980". The full-width
# ¥ is what Japanese keyboards type.
YEN_SIGNS: Final = "¥￥円"
YEN_WORDS: Final = "yen|jpy"
MAX_TEXT_CHARS: Final = (
    4_096  # WhatsApp's limit on a text message; longer text isn't a real message.
)
# Longer numbers are over the limit whatever they say. Stopping here also keeps
# every Decimal product exact under the default 28-digit context.
MAX_NUMBER_CHARS: Final = 20
THOUSAND: Final = 1_000
THREE_DIGITS: Final = 3  # A remainder such as the 500 in 2jt500.

UNIT_MULTIPLIERS: Final[dict[str, int]] = {
    "rb": 1_000,
    "ribu": 1_000,
    "rebu": 1_000,
    "k": 1_000,
    "jt": 1_000_000,
    "juta": 1_000_000,
    "miliar": 1_000_000_000,
    "milyar": 1_000_000_000,
}
MILLION_OR_BILLION_UNIT: Final = "m"  # Miliar to an Indonesian reader, million in English.
SIGN_CHARACTERS: Final = "-\u2212\u2013+"  # Hyphen, minus and en dash, which phones swap, and plus.


class Currency(StrEnum):
    """The currencies Ava reads. The values are the ones the `currency` column stores."""

    IDR = "IDR"
    JPY = "JPY"


class AmbiguityReason(StrEnum):
    # From reading one amount.
    BELOW_MIN_UNITLESS = "below_min_unitless"
    UNCLEAR_SEPARATORS = "unclear_separators"
    UNCLEAR_FORM = "unclear_form"
    UNCLEAR_UNIT = "unclear_unit"
    UNCLEAR_SLANG = "unclear_slang"
    NOT_WHOLE = "not_whole"
    NOT_POSITIVE = "not_positive"
    SIGNED_AMOUNT = "signed_amount"
    OVER_LIMIT = "over_limit"
    FOREIGN_DIGITS = "foreign_digits"
    SPELLED_NUMBER = "spelled_number"  # Also from a whole message: "2 juta setengah".
    # From reading a whole message.
    SEVERAL_AMOUNTS = "several_amounts"
    PER_ITEM_PRICE = "per_item_price"
    FOREIGN_CURRENCY = "foreign_currency"
    UNCLEAR_CURRENCY = "unclear_currency"  # "35rb yen", "rp 1200 yen", a yen mark on no amount.
    NOT_A_TRANSACTION = "not_a_transaction"


@dataclass(frozen=True)
class Ambiguous:
    """Not safe to write as it stands.

    `candidates` holds the readings a person could confirm. Empty means a
    refusal: there is nothing to offer, so the bot explains instead.
    """

    reason: AmbiguityReason
    candidates: tuple[int, ...] = ()


@dataclass(frozen=True)
class AmountCaps:
    """The most each currency may read as: an entry's limits (L2) unless the caller stores
    more, as the holding reader does for a house worth miliar."""

    rupiah: int = MAX_ENTRY_RUPIAH
    yen: int = MAX_ENTRY_YEN


ENTRY_CAPS: Final = AmountCaps()


@dataclass(frozen=True)
class FoundAmount:
    """One amount inside a cleaned text, with where it sits."""

    value: int | Ambiguous
    start: int
    end: int
    is_bare: bool  # Digits alone: no unit, no currency mark.
    currency: Currency | None  # None: plain digits, which name no currency.
    is_currency_implied: bool  # Rupiah only by its shorthand (25rb, goceng), with no mark.


_UNIT = "|".join([*sorted(UNIT_MULTIPLIERS, key=len, reverse=True), MILLION_OR_BILLION_UNIT])
_SLANG = "|".join(sorted(SLANG_WORDS))
_YEN_MARK = rf"[{YEN_SIGNS}]|{YEN_WORDS}"
# All of a number or none of it: no backing off "1.500" to "1", and no unit left
# behind a stray separator as in "1.000.rb".
_NUMBER = rf"(?!0[0-9])[0-9]+(?:[.,][0-9]+)*(?![.,]?[0-9])(?![.,][ ]?(?:{_UNIT})(?![a-z]))"

_DROPPED_CATEGORIES = ("Cf", "Cc", "Cs")  # Format marks, control characters and lone surrogates.

# Whitespace is a single plain space by now, because clean_text ran first.
_AMOUNT_PATTERN = re.compile(
    rf"""
    (?<![a-z0-9])(?<![0-9][.,])         # not the tail of a word or of a longer number
    (?<![ ][.,])(?<!^[.,])              # ".5rb" has lost a digit, so it isn't 5rb
    (?P<outer_sign>[{SIGN_CHARACTERS}]+)?    # "kopi-25rb" never gets here: the first check stops it
    (?:
        (?P<words>{SPELLED_NUMBER_PATTERN})(?:[ ](?P<words_suffix>rupiah|perak))?
      |
        (?P<spelled>{_SLANG})
      |
        (?:
            (?:(?P<rupiah_mark>(?:rp|idr)\.?[ ]?)|(?P<yen_mark>(?:{_YEN_MARK})[ ]?))
            (?P<inner_sign>[{SIGN_CHARACTERS}][ ]?)?
        )?
        (?P<number>{_NUMBER})
        (?:
            [ ]?(?P<unit>{_UNIT})
            (?:
                [ ]?(?P<lower_number>{_NUMBER})[ ]?(?P<lower_unit>{_UNIT})
              |
                (?P<remainder>[0-9]+)(?![.,]?[0-9])
            )?
        )?
        (?:[.,]-)?                      # the ",-" of a price tag
        # "rp" or "idr" before another number is that number's mark: "beli 2 rp 15.000"
        (?:[ ]?(?:(?P<rupiah_suffix>rupiah|perak|(?:idr|rp)(?!\.?[ ]?[0-9]))|(?P<yen_suffix>{_YEN_MARK})))?
    )
    (?![a-z0-9])                        # not the head of a word
    """,
    re.VERBOSE,
)


def _is_kept(character: str) -> bool:
    """Drops what a person can't see and Postgres can't store: a NUL would crash the write."""
    return character.isspace() or unicodedata.category(character) not in _DROPPED_CATEGORIES


def clean_text(text: str) -> str:
    """Lower-cases, drops invisible characters and turns any whitespace run into one space."""
    kept_characters = [character for character in text if _is_kept(character)]
    return " ".join("".join(kept_characters).lower().split())


def has_foreign_digits(cleaned: str) -> bool:
    """True for digits outside 0-9, such as Arabic-Indic or full-width ones.

    They are refused rather than converted: NFKC would turn "25²" into 252, and
    the rule "type 0 to 9" is one a person can act on.
    """
    return any(character.isnumeric() and not character.isascii() for character in cleaned)


def _ambiguous(
    reason: AmbiguityReason, *readings: Decimal, cap: int = MAX_ENTRY_RUPIAH
) -> Ambiguous:
    """Keeps only the readings a person could actually confirm."""
    candidates: list[int] = []
    for reading in readings:
        is_valid = reading == reading.to_integral_value() and 0 < reading <= cap
        if is_valid:
            candidates.append(int(reading))
    return Ambiguous(reason, tuple(candidates))


def _checked_amount(value: Decimal, is_bare: bool, cap: int = MAX_ENTRY_RUPIAH) -> int | Ambiguous:
    if value != value.to_integral_value():
        return Ambiguous(AmbiguityReason.NOT_WHOLE)
    if value <= 0:
        return Ambiguous(AmbiguityReason.NOT_POSITIVE)
    if value > cap:
        return Ambiguous(AmbiguityReason.OVER_LIMIT)
    if is_bare and value < MIN_UNITLESS_RUPIAH:
        return _ambiguous(AmbiguityReason.BELOW_MIN_UNITLESS, value, value * THOUSAND)
    return int(value)


def _read_remainder(remainder: str, multiplier: int, base: Decimal) -> Decimal | Ambiguous:
    """Reads the 500 in 2jt500. Only three digits are sure: 2jt5 might be 2,5jt or a slip."""
    if len(remainder) == THREE_DIGITS:
        return Decimal(remainder) * multiplier / THOUSAND
    if len(remainder) > THREE_DIGITS:
        return Ambiguous(AmbiguityReason.UNCLEAR_FORM)
    return _ambiguous(AmbiguityReason.UNCLEAR_FORM, base + Decimal(f"0.{remainder}") * multiplier)


def _read_lower_part(match: re.Match[str], multiplier: int, base: Decimal) -> Decimal | Ambiguous:
    """Reads what follows the main unit: the 500rb in 2jt500rb, or the 500 in 2jt500."""
    remainder = match["remainder"]
    if remainder is not None:
        return _read_remainder(remainder, multiplier, base)
    lower_number = match["lower_number"]
    if lower_number is None:
        return Decimal(0)
    lower_multiplier = UNIT_MULTIPLIERS.get(match["lower_unit"], 0)
    readings = number_readings(lower_number, has_unit=True)
    lower_value = readings[0] * lower_multiplier if len(readings) == 1 else None
    if lower_value is None or not 0 < lower_value < multiplier:
        return Ambiguous(AmbiguityReason.UNCLEAR_FORM)
    return lower_value


def _read_yen(match: re.Match[str], cap: int) -> int | Ambiguous:
    """Reads ¥1.200 or 1200 yen: digits only, with no minimum, since the mark says yen."""
    if match["unit"] or match["rupiah_mark"] or match["rupiah_suffix"]:
        return Ambiguous(AmbiguityReason.UNCLEAR_CURRENCY)
    readings = number_readings(match["number"], has_unit=False)
    if len(readings) != 1:
        return _ambiguous(AmbiguityReason.UNCLEAR_SEPARATORS, *readings, cap=cap)
    return _checked_amount(readings[0], is_bare=False, cap=cap)


def _read_digits(match: re.Match[str], is_bare: bool, caps: AmountCaps) -> int | Ambiguous:
    """Reads a written number with its unit, once the sign and size checks have passed."""
    if match["yen_mark"] or match["yen_suffix"]:
        return _read_yen(match, caps.yen)
    unit = match["unit"]
    multiplier = UNIT_MULTIPLIERS.get(unit, 1)
    readings = number_readings(match["number"], has_unit=unit is not None)
    if not readings:
        return Ambiguous(AmbiguityReason.UNCLEAR_SEPARATORS)
    if unit == MILLION_OR_BILLION_UNIT:
        million, billion = UNIT_MULTIPLIERS["jt"], UNIT_MULTIPLIERS["miliar"]
        return _ambiguous(
            AmbiguityReason.UNCLEAR_UNIT,
            readings[0] * million,
            readings[0] * billion,
            cap=caps.rupiah,
        )
    if len(readings) > 1:
        return _ambiguous(
            AmbiguityReason.UNCLEAR_SEPARATORS,
            *(reading * multiplier for reading in readings),
            cap=caps.rupiah,
        )
    base = readings[0] * multiplier
    lower_part = _read_lower_part(match, multiplier, base)
    if isinstance(lower_part, Ambiguous):
        return lower_part
    return _checked_amount(base + lower_part, is_bare, caps.rupiah)


def _read_words(words: str, cap: int) -> int | Ambiguous:
    readings = spelled_number_readings(words)
    if len(readings) == 1:
        return _checked_amount(readings[0], is_bare=False, cap=cap)
    return _ambiguous(AmbiguityReason.SPELLED_NUMBER, *readings, cap=cap)


def _read_match(match: re.Match[str], is_bare: bool, caps: AmountCaps) -> int | Ambiguous:
    if match["outer_sign"] or match["inner_sign"]:
        return Ambiguous(AmbiguityReason.SIGNED_AMOUNT)  # L2: the direction is never a sign.
    if match["words"] is not None:
        return _read_words(match["words"], caps.rupiah)
    spelled = match["spelled"]
    if spelled in AMBIGUOUS_SPELLED_AMOUNTS:
        return Ambiguous(AmbiguityReason.UNCLEAR_SLANG, AMBIGUOUS_SPELLED_AMOUNTS[spelled])
    if spelled is not None:
        return SPELLED_AMOUNTS[spelled]
    if len(match["number"]) > MAX_NUMBER_CHARS:
        return Ambiguous(AmbiguityReason.OVER_LIMIT)
    return _read_digits(match, is_bare, caps)


def _currency_of(match: re.Match[str]) -> Currency | None:
    """The currency an amount's own marks, before or after it, name: Rp, IDR, rupiah, ¥, yen.
    Shorthand is not a mark."""
    if match["yen_mark"] or match["yen_suffix"]:
        return Currency.JPY
    if match["rupiah_mark"] or match["rupiah_suffix"] or match["words_suffix"]:
        return Currency.IDR
    return None


def find_amounts(cleaned: str, caps: AmountCaps = ENTRY_CAPS) -> list[FoundAmount]:
    """Finds every amount in a text that clean_text has already been through."""
    amounts: list[FoundAmount] = []
    for match in _AMOUNT_PATTERN.finditer(cleaned):
        marked_currency = _currency_of(match)
        has_shorthand = bool(match["words"] or match["spelled"] or match["unit"])
        is_bare = marked_currency is None and not has_shorthand
        # Shorthand is Indonesian, so it means rupiah; the home currency half confirms it
        # with a person whose home is yen, because the mark wasn't written.
        is_currency_implied = marked_currency is None and has_shorthand
        currency = Currency.IDR if is_currency_implied else marked_currency
        value = _read_match(match, is_bare, caps)
        amounts.append(
            FoundAmount(value, match.start(), match.end(), is_bare, currency, is_currency_implied)
        )
    return amounts


def read_one_amount(text: str) -> FoundAmount | Ambiguous | None:
    """The one amount a text is, with its marks: Ambiguous for foreign digits, and None
    if the text is not exactly one amount ("makan 25rb" is a sentence, not an amount)."""
    cleaned = clean_text(text)
    if not cleaned or len(cleaned) > MAX_TEXT_CHARS:
        return None
    if has_foreign_digits(cleaned):
        return Ambiguous(AmbiguityReason.FOREIGN_DIGITS)
    amounts = find_amounts(cleaned)
    if len(amounts) != 1:
        return None
    only_amount = amounts[0]
    if only_amount.start != 0 or only_amount.end != len(cleaned.rstrip(".,!")):
        return None
    return only_amount


def parse_amount(text: str) -> int | Ambiguous | None:
    """Reads text that should be exactly one rupiah amount.

    Returns whole rupiah if sure, Ambiguous if a person must decide, and None if
    the text is not one amount. A yen amount is refused: home_currency.py reads
    amounts for a yen draft.
    """
    found = read_one_amount(text)
    if not isinstance(found, FoundAmount):
        return found
    if found.currency is Currency.JPY:
        return Ambiguous(AmbiguityReason.FOREIGN_CURRENCY)
    return found.value
