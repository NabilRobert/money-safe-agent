"""Ledger routes, read only (docs/api.md). Slice 1: one payout's entries."""

from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import SessionDependency
from app.ledger.service import EntryView, list_entries

router = APIRouter(prefix="/v1/ledger", tags=["ledger"])


@router.get("/entries")
def get_entries(payout_id: UUID, session: SessionDependency) -> list[EntryView]:
    """A payout's journal entries with their lines. Unknown payouts give an empty list."""
    return list_entries(session, payout_id)
