"""Taking a pack in: its files are checked and stored, then drafting is queued.

The person submitting names each file's kind (the upload field names it), so nothing
guesses which file is the invoice. A pack needs exactly one invoice; the other kinds are
optional, as real *tukar faktur* packs vary.
"""

import hashlib
from dataclasses import dataclass
from typing import Final

from sqlalchemy.orm import Session

from app.packs.tables import Document, DocumentKind, Pack
from app.tracing import current_traceparent

# The accepted types by the bytes each file format starts with. The type is taken from
# the bytes, never from the client's Content-Type, so a script can't pass as a PDF.
MAGIC_BYTES: Final = {
    b"%PDF-": "application/pdf",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
}
# A phone photo of an invoice is a few MB; a 60-page PDF is well under this.
MAX_FILE_BYTES: Final = 10 * 1024 * 1024
MAX_FILES: Final = 10


@dataclass(frozen=True)
class UploadedFile:
    """One file of an upload, with the kind the person named for it."""

    kind: DocumentKind
    filename: str
    media_type: str
    content: bytes


class PackRefused(ValueError):
    """The pack can't be taken in; the message says what to fix."""


def media_type_of(content: bytes) -> str | None:
    """The file's type from its first bytes; None if it isn't a PDF, PNG or JPEG."""
    for magic, media_type in MAGIC_BYTES.items():
        if content.startswith(magic):
            return media_type
    return None


def check_files(files: list[UploadedFile]) -> None:
    """Refuse a pack with the wrong number of files or invoices, or a file we can't take."""
    if not 1 <= len(files) <= MAX_FILES:
        raise PackRefused(f"A pack has 1 to {MAX_FILES} files; this one has {len(files)}.")
    invoices = sum(1 for file in files if file.kind == "invoice")
    if invoices != 1:
        raise PackRefused(f"A pack needs exactly one invoice; this one has {invoices}.")
    for file in files:
        if not 0 < len(file.content) <= MAX_FILE_BYTES:
            raise PackRefused(f"{file.filename} is empty or over {MAX_FILE_BYTES // 2**20} MB.")
        if media_type_of(file.content) != file.media_type:
            raise PackRefused(f"{file.filename} isn't a PDF, PNG or JPEG: send one of those.")


def store_pack(session: Session, submitted_by: str, files: list[UploadedFile]) -> Pack:
    """Check the files and store the pack, still unread, in the current trace. The caller
    queues drafting."""
    check_files(files)
    pack = Pack(submitted_by=submitted_by, status="received", trace_context=current_traceparent())
    session.add(pack)
    session.flush()
    for file in files:
        session.add(
            Document(
                pack_id=pack.id,
                kind=file.kind,
                filename=file.filename,
                media_type=file.media_type,
                sha256=hashlib.sha256(file.content).hexdigest(),
                content=file.content,
            )
        )
    session.flush()
    return pack
