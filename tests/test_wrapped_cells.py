"""Joining wrapped table cells from word positions, so a value cut by a narrow column is
read whole. Positions are in points, as pdfplumber gives them."""

from app.reading.wrapped_cells import Word, page_text

LINE_HEIGHT = 11.0  # 9.5 pt type.
ROW_GAP = 20.0  # One line plus two cell paddings and a border.


def word(text: str, left: float, top: float) -> Word:
    return Word(text=text, left=left, right=left + 5.5 * len(text), top=top, bottom=top + 9)


def test_a_wrapped_header_value_joins_its_cell() -> None:
    words = [
        word("Tanggal", 300, 100),
        word("29", 360, 100),
        word("November", 376, 100),
        word("2026", 360, 100 + LINE_HEIGHT),
    ]
    assert page_text(words) == "Tanggal 29 November 2026"


def test_a_number_cut_at_a_slash_joins_without_a_space() -> None:
    words = [word("PO", 40, 100), word("PO/", 120, 100), word("2026/11/0384", 120, 111)]
    assert page_text(words) == "PO PO/2026/11/0384"


def test_a_wrapped_description_joins_its_row_not_the_end_of_the_line() -> None:
    words = [
        word("Sewa", 40, 100),
        word("kendaraan", 65, 100),
        word("1", 200, 100),
        word("IDR", 300, 100),
        word("9,994,000", 322, 100),
        word("operasional", 40, 100 + LINE_HEIGHT),
    ]
    assert page_text(words) == "Sewa kendaraan operasional 1 IDR 9,994,000"


def test_the_next_table_row_is_not_joined() -> None:
    words = [word("Palet", 40, 100), word("61", 200, 100), word("Semen", 40, 100 + ROW_GAP)]
    assert page_text(words) == "Palet 61\nSemen"


def test_lines_of_one_column_such_as_an_address_are_not_joined() -> None:
    words = [word("Jalan", 40, 100), word("Suniaraja", 72, 100), word("Denpasar", 40, 111)]
    assert page_text(words) == "Jalan Suniaraja\nDenpasar"


def test_a_line_that_does_not_start_under_a_column_is_not_joined() -> None:
    words = [word("Nomor", 40, 100), word("INV-1", 120, 100), word("Catatan", 80, 111)]
    assert page_text(words) == "Nomor INV-1\nCatatan"
