"""The HTTP API. In slice 1 it is read-only: a health check, and one payout with its
attempts and ledger entries, so anyone can see a payout's money move.

Payouts are entered with the CLI, not over HTTP: a write route on a public URL would
need sign-in, which arrives with the approval API (slice 4).
"""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_sessionmaker
from app.ledger.tables import EntryLine, JournalEntry
from app.payouts.tables import Payout, PayoutAttempt

api = FastAPI(title="money-safe-agent")


class AttemptView(BaseModel):
    attempt_number: int
    reference_id: str
    status: str
    provider_payout_id: str | None  # None until the provider accepted the attempt.


class LineView(BaseModel):
    attempt_number: int
    event: str
    account_code: str
    debit: int
    credit: int
    posted_at: datetime


class PayoutView(BaseModel):
    id: UUID
    supplier_name: str
    amount: int
    status: str
    attempts: list[AttemptView]
    ledger: list[LineView]


def open_session() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session


SessionDependency = Annotated[Session, Depends(open_session)]


@api.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@api.get("/payouts/{payout_id}")
def read_payout(payout_id: UUID, session: SessionDependency) -> PayoutView:
    payout = session.get(Payout, payout_id)
    if payout is None:
        raise HTTPException(status_code=404, detail=f"No payout with id {payout_id}.")
    attempts = session.scalars(
        select(PayoutAttempt)
        .where(PayoutAttempt.payout_id == payout_id)
        .order_by(PayoutAttempt.attempt_number)
    ).all()
    return PayoutView(
        id=payout.id,
        supplier_name=payout.supplier_name,
        amount=payout.amount,
        status=payout.status,
        attempts=[AttemptView.model_validate(a, from_attributes=True) for a in attempts],
        ledger=read_ledger_lines(session, payout_id),
    )


def read_ledger_lines(session: Session, payout_id: UUID) -> list[LineView]:
    rows = session.execute(
        select(JournalEntry, EntryLine)
        .join(EntryLine, EntryLine.entry_id == JournalEntry.id)
        .where(JournalEntry.payout_id == payout_id)
        .order_by(JournalEntry.id, EntryLine.id)
    ).all()
    return [
        LineView(
            attempt_number=entry.attempt_number,
            event=entry.event,
            account_code=line.account_code,
            debit=line.debit,
            credit=line.credit,
            posted_at=entry.posted_at,
        )
        for entry, line in rows
    ]
