"""Document packs as submitted, their files, and what the reading ladder made of each file.

A pack is what a supplier hands in at *tukar faktur*: an invoice, usually a faktur, and
copies of the PO and delivery note. The person who submits it is its payout's drafter,
so they can't approve it (D19).

`document_reads` is the ladder's first step (03, step 2): a file seen before, by its
SHA-256, gets its stored reading back instead of being read again.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, LargeBinary, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

PackStatus = Literal["received", "needs_agent", "drafted", "unreadable"]
DocumentKind = Literal[
    "invoice", "faktur", "purchase_order", "delivery_note", "credit_note", "account_letter"
]
# Where a reading came from: the cache, a PDF's own text, OCR, or the agent (slice 4b).
ReadStep = Literal["pdf_text", "ocr", "agent"]


class Pack(Base):
    __tablename__ = "packs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('received', 'needs_agent', 'drafted', 'unreadable')", name="known_status"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    submitted_by: Mapped[str] = mapped_column(ForeignKey("users.username"))
    status: Mapped[str] = mapped_column(Text)
    # Why the pack couldn't be drafted, when it couldn't; None otherwise.
    status_reason: Mapped[str | None] = mapped_column(Text)
    # Model calls spent reading this pack: the headline is how many packs need none (D21).
    model_calls: Mapped[int] = mapped_column(Integer, server_default="0")
    # The W3C traceparent of the span that took the pack in: its payout's whole trace
    # hangs off it (app/tracing.py). None when tracing was off.
    trace_context: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('invoice', 'faktur', 'purchase_order', 'delivery_note', "
            "'credit_note', 'account_letter')",
            name="known_kind",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    pack_id: Mapped[UUID] = mapped_column(ForeignKey("packs.id"), index=True)
    kind: Mapped[str] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text, index=True)
    # The file itself. Packs are small (a PDF is ~50 kB, a photo ~1 MB), so Postgres holds
    # them and a backup of one database covers everything.
    content: Mapped[bytes] = mapped_column(LargeBinary)


class DocumentRead(Base):
    """One file's reading, keyed by its hash, shared by every pack that sends that file."""

    __tablename__ = "document_reads"
    __table_args__ = (CheckConstraint("step IN ('pdf_text', 'ocr', 'agent')", name="known_step"),)

    sha256: Mapped[str] = mapped_column(Text, primary_key=True)
    step: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    # The fields read, as `app/reading/fields.py` dumps them.
    fields: Mapped[dict[str, object]] = mapped_column(JSONB)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
