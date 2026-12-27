"""parse_amount as a specification, continued: what is never an amount (not whole,
negative, zero, too big, other digits, other text) and how text is cleaned first."""

import ast
from pathlib import Path

import pytest

from app.parsing import amount as amount_module
from app.parsing.amount import (
    MAX_ENTRY_RUPIAH,
    AmbiguityReason,
    Ambiguous,
    clean_text,
    parse_amount,
)


def is_refused(result: int | Ambiguous | None, reason: AmbiguityReason) -> bool:
    return result == Ambiguous(reason)


@pytest.mark.parametrize(
    "text", ["1,2345678jt", "25.50", "Rp25,50", "1.500,50", "1.500.000,50", "0,0001rb", "1,0005k"]
)
def test_a_result_that_is_not_whole_rupiah_is_refused(text: str) -> None:
    assert is_refused(parse_amount(text), AmbiguityReason.NOT_WHOLE)


@pytest.mark.parametrize(
    "text",
    [
        "-25rb",
        "-25.000",
        "Rp-25.000",
        "Rp -25.000",
        "Rp - 25.000",
        "-Rp25.000",
        "−25rb",
        "–25rb",
        "--25rb",
        "-goceng",
        "-sejuta",
    ],
)
def test_a_negative_amount_is_refused(text: str) -> None:
    assert is_refused(parse_amount(text), AmbiguityReason.SIGNED_AMOUNT)


def test_a_plus_sign_is_refused_because_the_direction_is_never_a_sign() -> None:
    assert is_refused(parse_amount("+25rb"), AmbiguityReason.SIGNED_AMOUNT)


@pytest.mark.parametrize("text", ["0", "0rb", "Rp0", "0,0jt"])
def test_a_zero_amount_is_refused(text: str) -> None:
    assert is_refused(parse_amount(text), AmbiguityReason.NOT_POSITIVE)


def test_the_entry_limit_is_a_billion_rupiah_and_is_itself_allowed() -> None:
    assert MAX_ENTRY_RUPIAH == 1_000_000_000
    assert parse_amount("1.000.000.000") == MAX_ENTRY_RUPIAH
    assert is_refused(parse_amount("1.000.000.001"), AmbiguityReason.OVER_LIMIT)


@pytest.mark.parametrize(
    "text", ["2 miliar", "1,5 miliar", "9" * 19, "9" * 21, "9" * 4096, "Rp" + "9" * 300]
)
def test_a_huge_amount_is_refused(text: str) -> None:
    assert is_refused(parse_amount(text), AmbiguityReason.OVER_LIMIT)


@pytest.mark.parametrize("text", ["٢٥", "２５ｒｂ", "२५", "๒๕", "25²", "½", "٢٥ribu"])
def test_digits_other_than_ascii_are_refused(text: str) -> None:
    assert is_refused(parse_amount(text), AmbiguityReason.FOREIGN_DIGITS)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "\n\t",
        "halo",
        "rp",
        "rb",
        "juta",
        "k",
        "makan 25rb",
        "25rbx",
        "x25rb",
        "abc123",
        "1e9",
        "1_000",
        "0x10",
    ],
)
def test_text_that_is_not_one_amount_is_none(text: str) -> None:
    assert parse_amount(text) is None


@pytest.mark.parametrize("text", ["025", "007", "08120000000", "00", "025rb"])
def test_a_number_with_a_leading_zero_is_not_an_amount(text: str) -> None:
    assert parse_amount(text) is None


def test_text_longer_than_a_whatsapp_message_is_none() -> None:
    assert parse_amount(" " * 5000 + "25rb") == 25_000
    assert parse_amount("9" * 4097) is None


def test_invisible_characters_and_odd_spaces_do_not_change_the_amount() -> None:
    assert parse_amount("Rp 25.000") == 25_000
    assert parse_amount("25​rb") == 25_000
    assert parse_amount("﻿25rb") == 25_000
    assert parse_amount("‮25rb") == 25_000


def test_clean_text_lowers_and_collapses_whitespace() -> None:
    assert clean_text("  Makan\n\t25RB ") == "makan 25rb"


@pytest.mark.parametrize("character", ["\x00", "\x07", "\ud800", "\u200b"])
def test_clean_text_drops_what_postgres_cannot_store_or_nobody_can_see(character: str) -> None:
    assert clean_text(f"makan{character} 25rb") == "makan 25rb"


def test_no_float_is_used_to_read_money() -> None:
    tree = ast.parse(Path(amount_module.__file__).read_text(encoding="utf-8"))
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert "float" not in names
