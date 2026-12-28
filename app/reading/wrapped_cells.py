"""Putting a wrapped table cell back together, from where each word sits on the page.

A narrow column wraps its text: "29 November" over "2026", or "Sewa kendaraan" over
"operasional". Plain text extraction prints the second line on its own, so the value
above is cut short. A line is taken as wrapped cells when it sits just under a line of
several columns and every piece of it starts where one of those columns starts; each
piece then joins the cell above. Text in one column, such as an address, is never joined,
and the next table row is too far below (its cell padding) to count.
"""

from dataclasses import dataclass, field
from typing import Final

# Points. Words in one cell are a space apart (about 2.7 pt at 9.5 pt type); cells are at
# least their padding apart (2 mm each side, about 11 pt).
CELL_GAP: Final = 6.0
# How far a piece may start from the column above it and still be in that column.
COLUMN_SLACK: Final = 1.5
# A wrapped line starts within this much of the bottom of the line above; the next table
# row starts below two cell paddings (about 9 pt) plus a border.
WRAP_GAP: Final = 4.0
# Two words are on one line when their tops are this close.
SAME_LINE: Final = 3.0
# A cell cut at one of these joins its next line without a space: "PO/" + "2026/11/0384".
JOIN_WITHOUT_SPACE: Final = ("/", "-")


@dataclass(frozen=True)
class Word:
    """One word of a PDF page and the box it sits in, in points from the top left."""

    text: str
    left: float
    right: float
    top: float
    bottom: float


@dataclass
class Cell:
    """Words close enough on one line to be one table cell."""

    text: str
    left: float
    right: float


@dataclass
class Line:
    """The cells of one printed line, left to right."""

    cells: list[Cell] = field(default_factory=list[Cell])
    top: float = 0.0
    bottom: float = 0.0

    def text(self) -> str:
        return " ".join(cell.text for cell in self.cells)


def lines_of(words: list[Word]) -> list[Line]:
    """Words grouped into lines, top to bottom, and each line into cells, left to right."""
    rows: list[list[Word]] = []
    for word in sorted(words, key=lambda word: word.top):
        if rows and abs(word.top - rows[-1][0].top) <= SAME_LINE:
            rows[-1].append(word)
        else:
            rows.append([word])
    return [line_of(sorted(row, key=lambda word: word.left)) for row in rows]


def line_of(words: list[Word]) -> Line:
    """One line from its words, left to right, grouped into cells."""
    first = words[0]
    line = Line(
        cells=[Cell(text=first.text, left=first.left, right=first.right)],
        top=first.top,
        bottom=first.bottom,
    )
    for word in words[1:]:
        add_word(line, word)
    return line


def add_word(line: Line, word: Word) -> None:
    """Add the next word to the line: to its last cell, or as a new cell past a gap."""
    last = line.cells[-1]
    if word.left - last.right > CELL_GAP:
        line.cells.append(Cell(text=word.text, left=word.left, right=word.right))
    else:
        last.text = f"{last.text} {word.text}"
        last.right = word.right
    line.bottom = max(line.bottom, word.bottom)


def column_above(cell: Cell, line: Line) -> Cell | None:
    """The cell of `line` that starts where `cell` starts; None if none does."""
    for above in line.cells:
        if abs(above.left - cell.left) <= COLUMN_SLACK:
            return above
    return None


def is_wrapped(line: Line, above: Line) -> bool:
    """Whether `line` is the wrapped end of the cells of the line just above it."""
    if len(above.cells) < 2 or line.top - above.bottom > WRAP_GAP:
        return False
    return all(column_above(cell, above) is not None for cell in line.cells)


def join_wrapped(cell: Cell, wrapped: Cell) -> None:
    """Add the wrapped piece's text to the end of the cell it was cut from."""
    separator = "" if cell.text.endswith(JOIN_WITHOUT_SPACE) else " "
    cell.text = f"{cell.text}{separator}{wrapped.text}"


def unwrap(lines: list[Line]) -> list[Line]:
    """The lines with every wrapped line joined into the cells above it."""
    kept: list[Line] = []
    for line in lines:
        above = kept[-1] if kept else None
        if above is None or not is_wrapped(line, above):
            kept.append(line)
            continue
        for cell in line.cells:
            target = column_above(cell, above)
            assert target is not None  # is_wrapped checked every cell has one.
            join_wrapped(target, cell)
        above.bottom = line.bottom
    return kept


def page_text(words: list[Word]) -> str:
    """The page's text, line by line, with wrapped cells joined back up."""
    return "\n".join(line.text() for line in unwrap(lines_of(words)))
