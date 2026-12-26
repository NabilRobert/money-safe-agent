"""Payout routes (docs/api.md). Slice 1: read one payout."""

from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError
from app.payouts.service import PayoutView, read_payout

router = APIRouter(prefix="/v1/payouts", tags=["payouts"])


@router.get("/{payout_id}")
def get_payout(payout_id: UUID, session: SessionDependency) -> PayoutView:
    payout = read_payout(session, payout_id)
    if payout is None:
        raise ProblemError(404, "Payout not found", f"No payout has id {payout_id}: check the id.")
    return payout
