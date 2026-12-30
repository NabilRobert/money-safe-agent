"""Recovery routes (docs/api.md): money a supplier owes back after being paid too much,
and its return. Both are records made by POST (D39)."""

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from app.api.dependencies import SessionDependency
from app.api.signed_in import CurrentUser
from app.recovery.service import RecoveryView, list_recoveries, open_recovery, record_repayment

router = APIRouter(prefix="/v1/recoveries", tags=["recoveries"])


class NewRecovery(BaseModel):
    mismatch_id: int  # The reconciliation finding that shows the money.
    reason: str = Field(min_length=1, max_length=2000)


class Repayment(BaseModel):
    note: str = Field(min_length=1, max_length=2000)  # Where the money was seen.


@router.post("", status_code=status.HTTP_201_CREATED)
def create_recovery(
    body: NewRecovery, session: SessionDependency, user: CurrentUser
) -> RecoveryView:
    view = open_recovery(session, body.mismatch_id, user, body.reason)
    session.commit()
    return view


@router.get("")
def get_recoveries(session: SessionDependency, _user: CurrentUser) -> list[RecoveryView]:
    return list_recoveries(session)


@router.post("/{recovery_id}/repayments", status_code=status.HTTP_201_CREATED)
def create_repayment(
    recovery_id: int, body: Repayment, session: SessionDependency, user: CurrentUser
) -> RecoveryView:
    view = record_repayment(session, recovery_id, user, body.note)
    session.commit()
    return view
