"""Reconciliation routes, read only (docs/api.md): the nightly runs and what each found."""

from typing import Annotated, Final

from fastapi import APIRouter, Query

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError
from app.api.signed_in import CurrentUser
from app.reconcile.report import MismatchView, RunView, list_mismatches, list_runs

router = APIRouter(prefix="/v1/reconciliation", tags=["reconciliation"])

# A month of nightly runs by default; a year at most per request.
DEFAULT_RUNS: Final = 31
MAX_RUNS: Final = 366


@router.get("/runs")
def get_runs(
    session: SessionDependency,
    _user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=MAX_RUNS)] = DEFAULT_RUNS,
) -> list[RunView]:
    """The latest runs, newest first, with each one's balance check and mismatch count."""
    return list_runs(session, limit)


@router.get("/runs/{run_id}/mismatches")
def get_mismatches(
    run_id: int, session: SessionDependency, _user: CurrentUser
) -> list[MismatchView]:
    """What one run found, one row per mismatch. 404 when there is no such run."""
    found = list_mismatches(session, run_id)
    if found is None:
        raise ProblemError(
            404, "Run not found", f"No reconciliation run has id {run_id}: check the id."
        )
    return found
