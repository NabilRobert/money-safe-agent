"""Getting text out of a file without a model: a PDF's own text, or OCR for an image.

pdfplumber reads the text layer a PDF was made with, which is exact; wrapped table cells
are joined back up from the words' positions (`wrapped_cells.py`). A scanned PDF has no
text layer, so it is rasterised and OCR'd like a photo. Tesseract runs locally (D21).
"""

import io
from typing import Final

import pdfplumber
import pypdfium2
import pytesseract
from pdfplumber.page import Page
from PIL import Image

from app.reading.wrapped_cells import Word, page_text

# Below this many characters a PDF page has no real text layer: it is a scan.
MIN_TEXT_CHARS_PER_PAGE: Final = 20
# Tesseract reads best at about 300 DPI; PDF points are 1/72 inch.
OCR_RENDER_SCALE: Final = 300 / 72
PDF_MEDIA_TYPE: Final = "application/pdf"
# Page segmentation mode 6, "a single uniform block of text", keeps a table row on one
# line. On the 17 noisy dev invoices it gave 5 complete, correct readings; the default
# mode (3) gave 1, mode 4 gave 3, and none of the three accepted a wrong reading.
TESSERACT_CONFIG: Final = "--psm 6"


def pdf_text(content: bytes) -> str | None:
    """The PDF's own text, page after page; None if it has no usable text layer."""
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        pages = [page_text(words_on(page)) for page in pdf.pages]
    if not pages or any(len(page.strip()) < MIN_TEXT_CHARS_PER_PAGE for page in pages):
        return None
    return "\n".join(pages)


def words_on(page: Page) -> list[Word]:
    """The page's words with where each sits, from pdfplumber."""
    return [
        Word(
            text=str(word["text"]),
            left=float(word["x0"]),
            right=float(word["x1"]),
            top=float(word["top"]),
            bottom=float(word["bottom"]),
        )
        for word in page.extract_words()
    ]


def ocr_text(content: bytes, media_type: str) -> str:
    """OCR of an image, or of every page of a PDF that has no text layer."""
    images = pdf_page_images(content) if media_type == PDF_MEDIA_TYPE else [image_of(content)]
    page_texts: list[str] = []
    for image in images:
        # Each call runs the tesseract program on one page.
        page_texts.append(pytesseract.image_to_string(image, config=TESSERACT_CONFIG))
    return "\n".join(page_texts)


def image_of(content: bytes) -> Image.Image:
    """The PNG or JPEG file as an RGB image."""
    with Image.open(io.BytesIO(content)) as image:
        return image.convert("RGB")


def pdf_page_images(content: bytes) -> list[Image.Image]:
    """Every page of the PDF drawn as an image, at the scale OCR reads best."""
    document = pypdfium2.PdfDocument(content)
    try:
        images: list[Image.Image] = []
        for index in range(len(document)):
            images.append(document[index].render(scale=OCR_RENDER_SCALE).to_pil())
        return images
    finally:
        document.close()
