"""Which trace a payout belongs to: its pack's (app/tracing.py)."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.packs.tables import Pack
from app.payouts.tables import Payout


def trace_context_of_payout(session: Session, payout_id: UUID) -> str | None:
    """The payout's stored traceparent. None when tracing was off when its pack came in,
    or for a hand-entered payout, which has no pack."""
    return session.scalar(
        select(Pack.trace_context)
        .join(Payout, Payout.pack_id == Pack.id)
        .where(Payout.id == payout_id)
    )
