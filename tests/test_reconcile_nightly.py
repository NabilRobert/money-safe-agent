"""The nightly schedule in the worker, and the workflow it starts (D33)."""

from collections.abc import Iterator
from datetime import date, datetime

import pytest
from dbos import DBOS
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.reconcile.period import JAKARTA, wib_day
from app.reconcile.tables import ReconciliationRun
from app.reconcile.workflow import (
    NIGHTLY_CRON,
    NIGHTLY_SCHEDULE_NAME,
    nightly_reconciliation,
    schedule_nightly_reconciliation,
)

pytestmark = pytest.mark.usefixtures("dbos_launched")

# A night long before any test payout, so the run finds an empty day.
SCHEDULED_AT = datetime(2026, 1, 2, 1, 0, tzinfo=JAKARTA)


@pytest.fixture
def nightly_schedule() -> Iterator[None]:
    """The worker's schedule, removed afterwards so it never fires during the tests."""
    schedule_nightly_reconciliation()
    yield
    DBOS.delete_schedule(NIGHTLY_SCHEDULE_NAME)


@pytest.mark.usefixtures("nightly_schedule")
def test_worker_schedules_the_run_at_one_am_jakarta_time() -> None:
    schedule = DBOS.get_schedule(NIGHTLY_SCHEDULE_NAME)
    assert schedule is not None
    assert (schedule["schedule"], schedule["cron_timezone"]) == (NIGHTLY_CRON, "Asia/Jakarta")
    assert schedule["automatic_backfill"]


def test_scheduled_run_checks_the_wib_day_before_it(session: Session) -> None:
    DBOS.start_workflow(nightly_reconciliation, SCHEDULED_AT, None).get_result()
    period = wib_day(date(2026, 1, 1))
    run = session.scalars(
        select(ReconciliationRun).where(ReconciliationRun.period_starts_at == period.starts_at)
    ).one()
    assert run.period_ends_before == period.ends_before
    assert (run.provider_transactions, run.provider_money_out, run.books_money_out) == (0, 0, 0)
