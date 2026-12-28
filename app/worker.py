"""Starting DBOS: the worker process that runs payout workflows from the queue, and the
nightly reconciliation on its schedule.

On launch DBOS also resumes any workflow a crash left unfinished, which is the whole
point: kill the worker at any step and the next start carries on from there.
"""

import threading

from dbos import DBOS, DBOSConfig

# Importing the workflow modules registers their workflows with DBOS.
from app.payouts import event_workflow as event_workflow
from app.payouts.dbos_client import APP_NAME
from app.payouts.workflow import PAYOUT_QUEUE
from app.reconcile.workflow import schedule_nightly_reconciliation
from app.settings import Settings


def dbos_config(settings: Settings) -> DBOSConfig:
    # No Conductor key or URL: DBOS's hosted and self-hosted consoles are proprietary (D6).
    return {
        "name": APP_NAME,
        "system_database_url": settings.dbos_database_url,
        "application_version": settings.workflow_version,
    }


def launch_dbos(settings: Settings) -> None:
    """Start DBOS and listen on the payout queue (payouts and provider events)."""
    DBOS(config=dbos_config(settings))
    DBOS.launch()
    DBOS.register_queue(PAYOUT_QUEUE)


def run_worker(settings: Settings) -> None:
    """Launch DBOS and run workflows, and the nightly reconciliation, until stopped.

    The schedule is set here rather than in `launch_dbos`, so tests that launch DBOS
    don't also start reconciling at 01:00 WIB."""
    launch_dbos(settings)
    schedule_nightly_reconciliation()
    threading.Event().wait()
