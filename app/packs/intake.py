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

ACCEPTED_MEDIA_TYPES: Final = frozenset({"application/pdf", "image/png", "image/jpeg"})
# A phone photo of an invoice is a few MB; a 60-page PDF is well under this.
MAX_FILE_BYTES: Final = 10 * 1024 * 1024
MAX_FILES: Final = 10


@dataclass(frozen=True)
class UploadedFile:
    kind: DocumentKind
    filename: str
    media_type: str
    content: bytes


class PackRefused(ValueError):
    """The pack can't be taken in; the message says what to fix."""


def check_files(files: list[UploadedFile]) -> None:
    if not 1 <= len(files) <= MAX_FILES:
        raise PackRefused(f"A pack has 1 to {MAX_FILES} files; this one has {len(files)}.")
    invoices = sum(1 for file in files if file.kind == "invoice")
    if invoices != 1:
        raise PackRefused(f"A pack needs exactly one invoice; this one has {invoices}.")
    for file in files:
        if file.media_type not in ACCEPTED_MEDIA_TYPES:
            raise PackRefused(
                f"{file.filename} is {file.media_type}: send a PDF, PNG or JPEG instead."
            )
        if not 0 < len(file.content) <= MAX_FILE_BYTES:
            raise PackRefused(f"{file.filename} is empty or over {MAX_FILE_BYTES // 2**20} MB.")


def store_pack(session: Session, submitted_by: str, files: list[UploadedFile]) -> Pack:
    """Check the files and store the pack, still unread. The caller queues drafting."""
    check_files(files)
    pack = Pack(submitted_by=submitted_by, status="received")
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
