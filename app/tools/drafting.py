"""`draft_payout`: the agent hands in its readings of the documents code couldn't read, and
code drafts the payout from them exactly as it drafts from its own.

What the agent can't do here, by the shape of the call rather than by a filter:
- name a bank account: an invoice reading is `InvoiceDetails`, which has no account field,
  and code reads any account the text prints itself (D26);
- replace a reading code already made: only documents with no stored reading take one;
- skip a check or approve: the readings go through the same `draft_pack`, its checks
  and its flags, and the payout's drafter is the person who submitted the pack (D19).
"""

from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.packs.drafting import DraftResult, draft_pack, unread_documents
from app.packs.tables import Document, Pack
from app.payouts.tables import Payout, PayoutFlag
from app.reading.fields import AgentReading, CreditNoteFields, FakturFields, InvoiceDetails
from app.reading.invoice_reader import with_accounts_from
from app.reading.ladder import DocumentFields, document_text, is_complete, store_reading
from app.reading.other_readers import read_account_letter
from app.refusal import Refusal
from app.tools.lookups import OPEN_TO_THE_AGENT


class AgentReadings(BaseModel):
    """The agent's readings by kind; None for a kind it wasn't asked to read."""

    invoice: InvoiceDetails | None
    faktur: FakturFields | None
    credit_note: CreditNoteFields | None

    def by_kind(self) -> dict[str, AgentReading | None]:
        return {"invoice": self.invoice, "faktur": self.faktur, "credit_note": self.credit_note}


class DraftView(BaseModel):
    """What `draft_payout` answers: how drafting went, and the flags left to resolve."""

    result: DraftResult
    payout_id: UUID | None  # None when no payout was drafted.
    open_flags: list[str]  # The flag codes a person must resolve before approval.


def draft_from_readings(session: Session, pack_id: UUID, readings: AgentReadings) -> DraftView:
    """Store the agent's readings of the documents code couldn't read, then draft the pack."""
    pack = session.get(Pack, pack_id, with_for_update=True)
    if pack is None:
        raise Refusal(404, "Not found", f"No pack has id {pack_id}.")
    if pack.status not in OPEN_TO_THE_AGENT:
        raise Refusal(409, "Pack closed", "This pack is no longer waiting to be drafted.")
    unread = unread_documents(session, pack_id)
    refuse_readings_for_read_documents(readings, unread)
    for document in unread:
        store_agent_reading(session, document, readings)
    result = draft_pack(session, pack_id)
    return draft_view(session, pack_id, result)


def refuse_readings_for_read_documents(readings: AgentReadings, unread: list[Document]) -> None:
    unread_kinds = {document.kind for document in unread}
    for kind, reading in readings.by_kind().items():
        if reading is not None and kind not in unread_kinds:
            raise Refusal(
                409,
                "Already read",
                f"Code already read this pack's {kind}, or the pack has none; "
                "draft_payout doesn't replace a reading.",
            )


def store_agent_reading(session: Session, document: Document, readings: AgentReadings) -> None:
    """Store, as the agent's, the reading of `document` that `readings` gives."""
    _, text = document_text(document)
    fields = agent_fields(document, text, readings)
    store_reading(session, document.sha256, "agent", text, fields)


def agent_fields(document: Document, text: str, readings: AgentReadings) -> DocumentFields:
    """The fields to store for one document. An account letter is read by code even on the
    agent's path: the agent never reports accounts, and the check flags any letter."""
    if document.kind == "account_letter":
        return read_account_letter(text)
    reading = readings.by_kind().get(document.kind)
    if reading is None:
        raise Refusal(
            422,
            "Reading missing",
            f"Code couldn't read {document.filename}: pass `{document.kind}`.",
        )
    if isinstance(reading, InvoiceDetails):
        # The agent's invoice has no accounts: code reads them from the text.
        fields: DocumentFields = with_accounts_from(reading, text)
    else:
        fields = reading
    # Printed text is taken as printed: arithmetic errors reach the checks as they are.
    if not is_complete(fields, printed_text=True):
        raise Refusal(
            422, "Reading incomplete", f"The reading of {document.filename} misses fields."
        )
    return fields


def draft_view(session: Session, pack_id: UUID, result: DraftResult) -> DraftView:
    """The answer for the pack: its payout, if one was drafted, and its open flag codes."""
    payout = session.scalars(select(Payout).where(Payout.pack_id == pack_id)).first()
    if payout is None:
        return DraftView(result=result, payout_id=None, open_flags=[])
    flags = session.scalars(
        select(PayoutFlag.code).where(
            PayoutFlag.payout_id == payout.id, PayoutFlag.resolved_at.is_(None)
        )
    )
    return DraftView(result=result, payout_id=payout.id, open_flags=list(flags))
