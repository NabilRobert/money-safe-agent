"""Starting DBOS: the worker process that runs payout workflows from the queue.

On launch DBOS also resumes any workflow a crash left unfinished, which is the whole
point: kill the worker at any step and the next start carries on from there.
"""

import threading

from dbos import DBOS, DBOSConfig

from app.payouts.dbos_client import APP_NAME
from app.payouts.workflow import PAYOUT_QUEUE
from app.settings import Settings


def launch_dbos(settings: Settings) -> None:
    # No Conductor key or URL: DBOS's hosted and self-hosted consoles are proprietary (D6).
    config: DBOSConfig = {
        "name": APP_NAME,
        "system_database_url": settings.dbos_database_url,
    }
    DBOS(config=config)
    DBOS.launch()


def run_worker(settings: Settings) -> None:
    """Launch DBOS, listen on the payout queue, and run until the process is stopped."""
    launch_dbos(settings)
    DBOS.register_queue(PAYOUT_QUEUE)
    threading.Event().wait()
