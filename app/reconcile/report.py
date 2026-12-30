"""Reading reconciliation runs back, for the API and the approval screen (D33).

Read only: `run.py` writes the runs. Each run carries its balance check and how many
mismatches it found, so the screen can list runs without loading every mismatch.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.reconcile.tables import MismatchKind, ReconciliationMismatch, ReconciliationRun


class RunView(BaseModel):
    id: int
    period_starts_at: datetime  # Included.
    period_ends_before: datetime  # Not included.
    provider_transactions: int
    provider_money_out: int  # Whole rupiah, from the provider's report.
    books_money_out: int  # Whole rupiah, from the ledger, for the same payouts.
    fees_booked: int
    mismatches: int
    finished_at: datetime


class MismatchView(BaseModel):
    id: int
    kind: MismatchKind
    reference_id: str
    payout_id: UUID | None  # None when the reference is none of ours.
    provider_transaction_id: str | None  # None when the provider has no transaction.
    detail: str
    overpaid: int | None  # Whole rupiah a recovery can book; None when there's none.


def list_runs(session: Session, limit: int) -> list[RunView]:
    """The latest runs, newest first, each with its mismatch count."""
    mismatch_count = (
        select(func.count(ReconciliationMismatch.id))
        .where(ReconciliationMismatch.run_id == ReconciliationRun.id)
        .scalar_subquery()
    )
    rows = session.execute(
        select(ReconciliationRun, mismatch_count).order_by(ReconciliationRun.id.desc()).limit(limit)
    )
    views: list[RunView] = []
    for run, mismatches in rows:
        views.append(run_view(run, mismatches))
    return views


def list_mismatches(session: Session, run_id: int) -> list[MismatchView] | None:
    """One run's mismatches in the order found; None when there is no such run."""
    if session.get(ReconciliationRun, run_id) is None:
        return None
    found = session.scalars(
        select(ReconciliationMismatch)
        .where(ReconciliationMismatch.run_id == run_id)
        .order_by(ReconciliationMismatch.id)
    )
    return [mismatch_view(mismatch) for mismatch in found]


def run_view(run: ReconciliationRun, mismatches: int) -> RunView:
    return RunView(
        id=run.id,
        period_starts_at=run.period_starts_at,
        period_ends_before=run.period_ends_before,
        provider_transactions=run.provider_transactions,
        provider_money_out=run.provider_money_out,
        books_money_out=run.books_money_out,
        fees_booked=run.fees_booked,
        mismatches=mismatches,
        finished_at=run.finished_at,
    )


def mismatch_view(mismatch: ReconciliationMismatch) -> MismatchView:
    return MismatchView.model_validate(mismatch, from_attributes=True)
