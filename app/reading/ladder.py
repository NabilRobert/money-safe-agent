"""The reading ladder (03, step 2; D21): code reads first, the model last.

Each document goes down the ladder and stops at the first step that reads it fully:
1. a file seen before (same SHA-256): its stored reading;
2. a PDF's own text, read by rules;
3. OCR (Tesseract), read by the same rules; accepted only if its numbers add up;
4. what is left goes to the agent (`app/agent/`), whose reading is stored the same way.

Steps 2 and 3 of 03's ladder (the faktur's QR code and supplier-layout memory) aren't
built: no public Coretax QR could be checked (open question 3), and layout memory is
first in the cut order. Only accepted readings are stored, so a poor OCR pass never
hides a document from the agent.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.packs.tables import Document, DocumentKind, DocumentRead, ReadStep
from app.reading.fields import AccountLetterFields, CreditNoteFields, FakturFields, InvoiceFields
from app.reading.invoice_reader import read_invoice
from app.reading.other_readers import read_account_letter, read_credit_note, read_faktur
from app.reading.text import PDF_MEDIA_TYPE, ocr_text, pdf_text

DocumentFields = InvoiceFields | FakturFields | CreditNoteFields | AccountLetterFields

READERS: Final[dict[str, Callable[[str], DocumentFields]]] = {
    "invoice": read_invoice,
    "faktur": read_faktur,
    "credit_note": read_credit_note,
    "account_letter": read_account_letter,
}
MODELS: Final[dict[str, type[DocumentFields]]] = {
    "invoice": InvoiceFields,
    "faktur": FakturFields,
    "credit_note": CreditNoteFields,
    "account_letter": AccountLetterFields,
}
# The pack's PO and delivery note are the supplier's copies. The checks use the buyer's
# own records instead (`app/purchasing/tables.py`), so these kinds aren't read.
UNREAD_KINDS: Final[frozenset[DocumentKind]] = frozenset({"purchase_order", "delivery_note"})
# The stored step as its Literal; the table's check constraint allows only these.
STEPS: Final[dict[str, ReadStep]] = {"pdf_text": "pdf_text", "ocr": "ocr", "agent": "agent"}


@dataclass(frozen=True)
class Reading:
    """One document's reading, and which step of the ladder made it."""

    step: ReadStep | None  # None when no step could read the document fully.
    text: str
    fields: DocumentFields | None  # None when no step could read the document fully.
    from_cache: bool


def is_complete(fields: DocumentFields, *, printed_text: bool) -> bool:
    """Whether a reading has everything drafting needs. OCR must also add up."""
    if isinstance(fields, InvoiceFields):
        return not fields.missing() and (printed_text or fields.adds_up())
    if isinstance(fields, FakturFields):
        return None not in (fields.number, fields.selling_price, fields.ppn)
    if isinstance(fields, CreditNoteFields):
        return None not in (fields.number, fields.invoice_number, fields.amount)
    return fields.new_account is not None


def read_document(session: Session, document: Document) -> Reading:
    """Read one document as far down the ladder as needed. Stores an accepted reading."""
    cached = session.get(DocumentRead, document.sha256)
    if cached is not None:
        fields = MODELS[document.kind].model_validate(cached.fields)
        return Reading(step=STEPS[cached.step], text=cached.text, fields=fields, from_cache=True)
    step, text = document_text(document)
    return accept_if_complete(session, document, step, text, READERS[document.kind](text))


def document_text(document: Document) -> tuple[ReadStep, str]:
    """A PDF's own text if it has a text layer, else OCR of the file."""
    text = pdf_text(document.content) if document.media_type == PDF_MEDIA_TYPE else None
    if text is not None:
        return "pdf_text", text
    return "ocr", ocr_text(document.content, document.media_type)


def accept_if_complete(
    session: Session, document: Document, step: ReadStep, text: str, fields: DocumentFields
) -> Reading:
    """The reading, stored, if it is complete; else a reading with no fields or step."""
    if not is_complete(fields, printed_text=step == "pdf_text"):
        return Reading(step=None, text=text, fields=None, from_cache=False)
    store_reading(session, document.sha256, step, text, fields)
    return Reading(step=step, text=text, fields=fields, from_cache=False)


def store_reading(
    session: Session, sha256: str, step: ReadStep, text: str, fields: BaseModel
) -> None:
    """Keep the reading under the file's hash, so the same file is never read again."""
    session.merge(
        DocumentRead(sha256=sha256, step=step, text=text, fields=fields.model_dump(mode="json"))
    )
