"""Rendering: the documents carry what the answer key says, readable as text, and the
noisy images rebuild identically from their seed.

These need WeasyPrint's Pango library. On macOS run the tests as
`uv run --env-file docgen/macos.env pytest` (docs/generator.md, "Traps").
"""

import io
import subprocess
import sys
from pathlib import Path

import numpy as np
import pdfplumber
from PIL import Image

from docgen import formats
from docgen.build import Generator
from docgen.cases import CASES
from docgen.keys import Pack
from docgen.render import render_html, render_pack, render_pdf

FOOTER = "CONTOH / SINTETIS"


def pack_for(case: int, seed: int = 1) -> Pack:
    return CASES[case](Generator.seeded(case * 100 + seed), f"render-{case}")


def pdf_text(pdf: bytes) -> list[str]:
    with pdfplumber.open(io.BytesIO(pdf)) as document:
        return [page.extract_text() or "" for page in document.pages]


def test_text_pdf_invoice_reads_back_its_number_and_total() -> None:
    pack = pack_for(1)
    text = "\n".join(pdf_text(render_pdf(render_html(pack, "invoice.html.j2"))))
    assert pack.invoice.number in text
    assert formats.format_amount(pack.invoice.total, pack.rendering.amount_style) in text


def test_every_document_of_a_pack_carries_the_synthetic_footer(tmp_path: Path) -> None:
    pack = pack_for(11)
    written = render_pack(pack, tmp_path)
    assert {path.name for path in written} == {
        "purchase_order.pdf", "delivery.pdf", "invoice.pdf", "faktur.pdf", "account_letter.pdf",
    }  # fmt: skip
    for path in written:
        assert all(FOOTER in page for page in pdf_text(path.read_bytes())), path.name


def test_multi_page_invoice_runs_over_pages_and_ends_with_the_total() -> None:
    pack = pack_for(6)
    pages = pdf_text(render_pdf(render_html(pack, "invoice.html.j2")))
    assert len(pages) > 1
    assert formats.format_amount(pack.invoice.total, pack.rendering.amount_style) in pages[-1]


def test_faktur_prints_its_number_and_dpp_nilai_lain() -> None:
    pack = pack_for(1)
    assert pack.faktur is not None
    text = "\n".join(pdf_text(render_pdf(render_html(pack, "faktur.html.j2"))))
    assert pack.faktur.number in text
    assert formats.format_amount(pack.faktur.dpp_nilai_lain, "dotted") in text


def test_faktur_prints_amounts_and_dates_the_djp_way_whatever_the_pack_style() -> None:
    pack = pack_for(1)
    rendering = pack.rendering.model_copy(
        update={"amount_style": "english_commas", "date_style": "iso"}
    )
    assert pack.faktur is not None
    styled = pack.model_copy(update={"rendering": rendering})
    text = "\n".join(pdf_text(render_pdf(render_html(styled, "faktur.html.j2"))))
    assert formats.format_amount(pack.faktur.ppn, "dotted") in text
    assert formats.format_date(pack.faktur.issued_on, "long", "id") in text
    assert "IDR" not in text


def test_text_in_a_document_is_escaped_never_run_as_markup() -> None:
    pack = pack_for(14)
    invoice = pack.invoice.model_copy(update={"notes": ["<script>bayar()</script>"]})
    html = render_html(pack.model_copy(update={"invoice": invoice}), "invoice.html.j2")
    assert "&lt;script&gt;bayar()&lt;/script&gt;" in html
    assert "<script>" not in html


# Renders pack_for(4) into the folder given as the first argument, in a process of its own.
RENDER_PHOTO_SCRIPT = """
import sys
from pathlib import Path
from docgen.build import Generator
from docgen.cases import CASES
from docgen.render import render_pack
render_pack(CASES[4](Generator.seeded(401), "render-4"), Path(sys.argv[1]))
"""


def test_photographed_invoice_is_a_png_that_rebuilds_identically(tmp_path: Path) -> None:
    """Each render runs in a fresh process, as the CLI does. Augraphy draws from the global
    random generators it seeds, so a thread drawing from them meanwhile (DBOS, in the rest
    of this suite) would change the image; see docs/generator.md, "Traps"."""
    folders = [tmp_path / "first", tmp_path / "second"]
    for folder in folders:
        # The script is a fixed string above and sys.executable is this venv's Python.
        subprocess.run([sys.executable, "-c", RENDER_PHOTO_SCRIPT, str(folder)], check=True)  # noqa: S603
    first, second = (np.asarray(Image.open(folder / "invoice.png")) for folder in folders)
    assert np.array_equal(first, second)
