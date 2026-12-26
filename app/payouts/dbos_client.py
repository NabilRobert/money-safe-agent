"""Talking to payout workflows from outside the worker: queue one, or wake one.

The CLI queues payouts and the webhook wakes them. Both go through DBOS's client, which
writes to DBOS's tables in Postgres; the worker picks the work up from there.
"""

import logging
from functools import lru_cache
from uuid import UUID

from dbos import DBOSClient, EnqueueOptions
from dbos import error as dbos_error

from app.payouts.workflow import PAYOUT_QUEUE, PROVIDER_EVENT_TOPIC, WORKFLOW_NAME
from app.settings import get_settings

APP_NAME = "money-safe-agent"

logger = logging.getLogger(__name__)


def workflow_id_for(payout_id: UUID) -> str:
    """One workflow id per payout, so queueing the same payout twice runs it once."""
    return f"payout-{payout_id}"


@lru_cache
def get_dbos_client() -> DBOSClient:
    """One client per process; it holds a connection pool to DBOS's tables."""
    return DBOSClient(
        system_database_url=get_settings().dbos_database_url, application_name=APP_NAME
    )


def enqueue_payout(payout_id: UUID) -> None:
    """Hand the payout to the worker through DBOS's queue in Postgres."""
    options: EnqueueOptions = {
        "queue_name": PAYOUT_QUEUE,
        "workflow_name": WORKFLOW_NAME,
        "workflow_id": workflow_id_for(payout_id),
    }
    get_dbos_client().enqueue(options, str(payout_id))


def wake_payout_workflow(payout_id: UUID) -> None:
    """Tell the payout's workflow that the provider sent news, so it checks now."""
    try:
        get_dbos_client().send(workflow_id_for(payout_id), "provider-event", PROVIDER_EVENT_TOPIC)
    except dbos_error.DBOSNonExistentWorkflowError:
        # A payout run some other way (a test, a hand-started workflow) has no workflow
        # under this id. It still finishes: the workflow polls on a timer as well.
        logger.warning("No workflow %s to wake", workflow_id_for(payout_id))
