"""Packs for the API: taking one in, drafting it after the response, and showing it."""

from uuid import UUID

import anyio
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.runner import run_configured_agent
from app.db import get_sessionmaker
from app.packs.drafting import draft_pack
from app.packs.pages import page_count
from app.packs.tables import Document, DocumentRead, Pack
from app.payouts.tables import Payout
from app.settings import get_settings
from app.tracing import PACK_ID, span_under


class DocumentView(BaseModel):
    id: UUID
    kind: str
    filename: str
    media_type: str
    read_step: str | None  # pdf_text, ocr or agent; None while unread or unreadable.
    pages: int  # How many page images GET .../pages/{n} serves, counted from 1.


class PackView(BaseModel):
    id: UUID
    status: str
    status_reason: str | None  # Why it stopped short of a draft; None otherwise.
    submitted_by: str
    model_calls: int
    documents: list[DocumentView]
    payout_id: UUID | None  # None until a payout is drafted.


def draft_and_commit(pack_id: UUID) -> None:
    """Draft in a session of its own, after the upload's response has gone. What code
    couldn't read goes to the agent, when one is configured (settings.agent_enabled).
    Both are one span in the pack's trace, the agent's run inside it."""
    with get_sessionmaker()() as session:
        traceparent = trace_context_of_pack(session, pack_id)
    with span_under("draft pack", traceparent, attributes={PACK_ID: str(pack_id)}) as span:
        with get_sessionmaker()() as session:
            result = draft_pack(session, pack_id)
            session.commit()
        span.set_attribute("money_safe.pack.draft_result", result)
        if result == "needs_agent" and get_settings().agent_enabled:
            anyio.run(run_configured_agent, pack_id)


def trace_context_of_pack(session: Session, pack_id: UUID) -> str | None:
    """The pack's stored traceparent; None when tracing was off or there is no such pack."""
    return session.scalar(select(Pack.trace_context).where(Pack.id == pack_id))


def read_pack(session: Session, pack_id: UUID) -> PackView | None:
    """The pack as the API shows it; None if there is no such pack."""
    pack = session.get(Pack, pack_id)
    if pack is None:
        return None
    documents = session.scalars(
        select(Document).where(Document.pack_id == pack_id).order_by(Document.filename)
    ).all()
    reads = session.execute(
        select(DocumentRead.sha256, DocumentRead.step).where(
            DocumentRead.sha256.in_([document.sha256 for document in documents])
        )
    )
    # Not dict(reads): a Result has a .keys() method, so dict() would treat it as a mapping.
    steps = {sha256: step for sha256, step in reads}
    payout_id = session.scalar(select(Payout.id).where(Payout.pack_id == pack_id))
    return PackView(
        id=pack.id,
        status=pack.status,
        status_reason=pack.status_reason,
        submitted_by=pack.submitted_by,
        model_calls=pack.model_calls,
        documents=[
            DocumentView(
                id=document.id,
                kind=document.kind,
                filename=document.filename,
                media_type=document.media_type,
                read_step=steps.get(document.sha256),
                pages=page_count(document.content, document.media_type),
            )
            for document in documents
        ],
        payout_id=payout_id,
    )


def document_of(session: Session, pack_id: UUID, document_id: UUID) -> Document | None:
    """The pack's document with this id; None if the pack has no such document."""
    document = session.get(Document, document_id)
    if document is None or document.pack_id != pack_id:
        return None
    return document
