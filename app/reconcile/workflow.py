"""The nightly run: a DBOS schedule in the worker reconciles the WIB day just ended (D33).

DBOS gives each scheduled time one workflow id, so a night runs once however many
workers there are. With `automatic_backfill`, a worker that was down at 01:00 runs the
nights it missed when it starts again.
"""

from datetime import date, datetime
from typing import Final

from dbos import DBOS

from app.db import get_sessionmaker
from app.providers.xendit import XenditClient
from app.reconcile.period import JAKARTA, day_before_in_wib, wib_day
from app.reconcile.run import reconcile_period, tariff_from
from app.settings import get_settings

NIGHTLY_SCHEDULE_NAME: Final = "nightly-reconciliation"
# 01:00 WIB: an hour after the day closes, so status changes from late in the evening
# are already in the provider's report.
NIGHTLY_CRON: Final = "0 1 * * *"
# A provider error (a 500, a timeout, a 429 Too Many Requests) is retried a few times,
# a minute apart and then longer, before the night fails. Nothing waits on the result.
STEP_ATTEMPTS: Final = 4
FIRST_RETRY_SECONDS: Final = 60.0


@DBOS.step(retries_allowed=True, max_attempts=STEP_ATTEMPTS, interval_seconds=FIRST_RETRY_SECONDS)
def reconcile_day_step(day_iso: str) -> int:
    """Reconcile one WIB day and return the run's id. At least once: a crash after the
    commit makes a second run of the same day, which books nothing twice."""
    settings = get_settings()
    client = XenditClient(settings)
    try:
        period = wib_day(date.fromisoformat(day_iso))
        return reconcile_period(get_sessionmaker(), client, period, tariff_from(settings)).run_id
    finally:
        client.close()


@DBOS.workflow()
def nightly_reconciliation(scheduled_at: datetime, _context: object) -> None:
    """DBOS passes the schedule's context second; this schedule has none."""
    reconcile_day_step(day_before_in_wib(scheduled_at).isoformat())


def schedule_nightly_reconciliation() -> None:
    """Create the schedule, or update it in place; it keeps the time it last fired."""
    DBOS.apply_schedules(
        [
            {
                "schedule_name": NIGHTLY_SCHEDULE_NAME,
                "workflow_fn": nightly_reconciliation,
                "schedule": NIGHTLY_CRON,
                "cron_timezone": JAKARTA.key,
                "automatic_backfill": True,
            }
        ]
    )
