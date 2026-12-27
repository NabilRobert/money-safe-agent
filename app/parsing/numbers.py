"""Reads the dots and commas in a written number, such as 1.500 or 1,5, into Decimals.

amount.py hands every written number here. The answer is a list of every honest
reading: none means the number fits no form, one is sure, and two mean the person
is asked which they meant. The reader does not know the currency or the size
limits; amount.py checks those.
"""

import re
from decimal import Decimal
from typing import Final

THREE_DIGITS: Final = 3  # A thousands group.
TWO_DIGITS: Final = 2  # Cents, as in 25.000,00.


def _is_grouped(groups: list[str]) -> bool:
    """True for thousands groups as in 1.500.000."""
    first_group, *other_groups = groups
    first_group_fits = len(first_group) <= THREE_DIGITS and not first_group.startswith("0")
    return first_group_fits and all(len(group) == THREE_DIGITS for group in other_groups)


def _read_mixed_separators(groups: list[str], separators: list[str]) -> list[Decimal]:
    """Reads 1.500,50 or 1,500.50: the last separator divides, the others group."""
    grouping_separators = separators[:-1]
    if separators[-1] in grouping_separators or not _is_grouped(groups[:-1]):
        return []
    whole = "".join(groups[:-1])
    fraction = groups[-1]
    if len(fraction) == THREE_DIGITS:
        return [Decimal(f"{whole}.{fraction}"), Decimal(whole + fraction)]
    if len(fraction) <= TWO_DIGITS:
        return [Decimal(f"{whole}.{fraction}")]
    return []


def _read_one_separator(whole: str, fraction: str, has_unit: bool) -> list[Decimal]:
    """Reads a.b, where a unit decides how much can be known: 1,5jt divides, 1.500 groups."""
    as_decimal = Decimal(f"{whole}.{fraction}")
    is_grouping = _is_grouped([whole, fraction])
    if has_unit:
        return [as_decimal, Decimal(whole + fraction)] if is_grouping else [as_decimal]
    if is_grouping:
        return [Decimal(whole + fraction)]
    return [as_decimal] if len(fraction) == TWO_DIGITS else []


def number_readings(number: str, has_unit: bool) -> list[Decimal]:
    """Every honest reading of a written number: none means it fits no form, two mean ask."""
    groups = re.split("[.,]", number)
    separators = re.findall("[.,]", number)
    if not separators:
        return [Decimal(number)]
    if len(set(separators)) > 1:
        return _read_mixed_separators(groups, separators)
    if len(groups) > TWO_DIGITS:
        return [Decimal("".join(groups))] if _is_grouped(groups) else []
    return _read_one_separator(groups[0], groups[1], has_unit)
