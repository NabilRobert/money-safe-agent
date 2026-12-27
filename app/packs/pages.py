"""A document's pages as PNG images, so the approval screen can show the source beside the
draft without the browser opening the supplier's file itself.

The file came from outside: a PDF can carry scripts, forms and links. Rendered here into
plain pixels with pypdfium2 (already the reading ladder's rasteriser), it shows exactly
what the reader saw and nothing it can run. Each page is drawn at a fixed width, so a PDF
that declares a huge page can't make the server draw a huge image.
"""

import io
from typing import Final

import pypdfium2
from PIL import Image, UnidentifiedImageError

from app.reading.text import PDF_MEDIA_TYPE, image_of

# Wide enough to read an invoice's small print on a laptop screen beside the draft.
PAGE_WIDTH_PIXELS: Final = 1100
# A page taller than this many widths (an A4 page is 1.41) is cut off, not drawn whole.
MAX_PAGE_ASPECT: Final = 3


class NoSuchPage(LookupError):
    """The document has no page with that number, or none that can be drawn."""


def page_count(content: bytes, media_type: str) -> int:
    """How many pages can be drawn; 0 for a file that only looks like a PDF."""
    if media_type != PDF_MEDIA_TYPE:
        return 1  # A PNG or JPEG is one page.
    try:
        document = pypdfium2.PdfDocument(content)
    except pypdfium2.PdfiumError:
        return 0
    try:
        return len(document)
    finally:
        document.close()


def page_png(content: bytes, media_type: str, page_number: int) -> bytes:
    """Page `page_number` (counted from 1) as a PNG; NoSuchPage if there is none."""
    if not 1 <= page_number <= page_count(content, media_type):
        raise NoSuchPage(page_number)
    if media_type == PDF_MEDIA_TYPE:
        return png_of(fitted(rendered_pdf_page(content, page_number - 1)))
    try:
        image = image_of(content)
    except (UnidentifiedImageError, OSError) as error:  # Truncated or not an image at all.
        raise NoSuchPage(page_number) from error
    return png_of(fitted(image))


def rendered_pdf_page(content: bytes, index: int) -> Image.Image:
    document = pypdfium2.PdfDocument(content)
    try:
        page = document[index]
        scale = PAGE_WIDTH_PIXELS / page.get_width()
        return page.render(scale=scale).to_pil()
    finally:
        document.close()


def fitted(image: Image.Image) -> Image.Image:
    """Scaled to the page width, and cut at MAX_PAGE_ASPECT widths tall."""
    height = round(image.height * PAGE_WIDTH_PIXELS / image.width)
    resized = image.resize((PAGE_WIDTH_PIXELS, height))
    max_height = PAGE_WIDTH_PIXELS * MAX_PAGE_ASPECT
    if height <= max_height:
        return resized
    return resized.crop((0, 0, PAGE_WIDTH_PIXELS, max_height))


def png_of(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
