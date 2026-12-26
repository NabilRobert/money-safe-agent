"""Render a pack's answer key into the documents a supplier would hand in.

Templates (Jinja2, autoescaped, so injected text in case 14 prints as text) become HTML,
WeasyPrint makes the PDF, and a scanned, photographed or handwritten invoice is rasterised
with pypdfium2 and damaged by `docgen.noise`. Only the rendering reads the answer key;
nothing is ever read back from a rendered file.
"""

from datetime import date
from pathlib import Path

import jinja2
import pypdfium2
from PIL import Image

from docgen import formats
from docgen.keys import Pack
from docgen.labels import labels_for
from docgen.noise import add_noise

TEMPLATES = Path(__file__).parent / "templates"
# 150 dpi is a typical office scan; enough for OCR, small enough to keep packs light.
SCAN_DPI = 150
POINTS_PER_INCH = 72
# The faktur pajak is a DJP form: it prints amounts and dates one way, in Indonesian,
# whatever style the supplier's own documents in the pack use.
FIXED_FORMAT_TEMPLATES = {"faktur.html.j2"}
FIXED_FORMAT: dict[str, str] = {"amount_style": "dotted", "date_style": "long", "language": "id"}
WEASYPRINT_MISSING = (
    "WeasyPrint can't load the Pango library. On macOS: `brew install pango`, then run "
    "commands as `uv run --env-file docgen/macos.env ...` (macOS hides the Homebrew library "
    "path from `uv run`). On Debian or Ubuntu: `apt-get install libpango-1.0-0 libpangoft2-1.0-0`."
)


def load_html_class() -> type:
    """Import WeasyPrint lazily, so the rest of docgen works where Pango is missing."""
    try:
        from weasyprint import HTML
    except OSError as error:
        raise RuntimeError(WEASYPRINT_MISSING) from error
    return HTML


def environment() -> jinja2.Environment:
    return jinja2.Environment(
        loader=jinja2.FileSystemLoader(TEMPLATES),
        autoescape=True,
        undefined=jinja2.StrictUndefined,
    )


def render_html(pack: Pack, template: str) -> str:
    """The document as HTML. The printing helpers carry the pack's amount, date and language
    styles, so a template only says what to print, never how."""
    rendering = pack.rendering
    if template in FIXED_FORMAT_TEMPLATES:
        rendering = rendering.model_copy(update=FIXED_FORMAT)

    def rupiah(amount: int) -> str:
        return formats.format_amount(amount, rendering.amount_style)

    def day(value: date) -> str:
        return formats.format_date(value, rendering.date_style, rendering.language)

    def terbilang(amount: int) -> str:
        return formats.terbilang(amount, rendering.language)

    page = environment().get_template(template)
    return page.render(
        pack=pack, t=labels_for(rendering.language), rupiah=rupiah, day=day, terbilang=terbilang
    )


def documents_in(pack: Pack) -> dict[str, str]:
    """Each document the pack holds, mapped to its template."""
    invoice_template = (
        "nota.html.j2" if pack.rendering.invoice_style == "handwritten" else "invoice.html.j2"
    )
    documents = {
        "purchase_order": "purchase_order.html.j2",
        "delivery": "delivery.html.j2",
        "invoice": invoice_template,
    }
    if pack.faktur is not None:
        documents["faktur"] = "faktur.html.j2"
    if pack.credit_note is not None:
        documents["credit_note"] = "credit_note.html.j2"
    if pack.account_letter is not None:
        documents["account_letter"] = "account_letter.html.j2"
    return documents


def render_pdf(html: str) -> bytes:
    html_class = load_html_class()
    return html_class(string=html, base_url=str(TEMPLATES)).write_pdf()


def first_page_image(pdf: bytes) -> Image.Image:
    document = pypdfium2.PdfDocument(pdf)
    try:
        return document[0].render(scale=SCAN_DPI / POINTS_PER_INCH).to_pil()
    finally:
        document.close()


def render_pack(pack: Pack, folder: Path) -> list[Path]:
    """Write every document of `pack` into `folder`; returns the files written.

    The invoice is a PDF, or a PNG when it arrived as a scan, photo or handwritten nota.
    """
    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, template in documents_in(pack).items():
        pdf = render_pdf(render_html(pack, template))
        style = pack.rendering.invoice_style if name == "invoice" else "pdf"
        if style == "pdf":
            path = folder / f"{name}.pdf"
            path.write_bytes(pdf)
        else:
            path = folder / f"{name}.png"
            add_noise(first_page_image(pdf), style, pack.rendering.noise_seed).save(path)
        written.append(path)
    return written
