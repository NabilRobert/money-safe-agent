"""Talking to the worker from outside it: queue a payout or a provider event, or count
what it still has to finish.

The CLI and approvals queue payouts and the webhook queues events. Both go through
DBOS's client, which writes to DBOS's tables in Postgres; the worker picks the work up
from there. Each is queued with a trace context, which DBOS stores with the workflow, so
the workflow's spans join that trace whenever and wherever it runs (app/tracing.py).
"""

from collections import Counter
from functools import lru_cache
from uuid import UUID

from dbos import DBOSClient, EnqueueOptions
from opentelemetry import context as otel_context
from opentelemetry.context import Context

from app.payouts.event_workflow import event_workflow_id
from app.payouts.workflow import (
    EVENT_WORKFLOW_NAME,
    PAYOUT_QUEUE,
    WORKFLOW_NAME,
    workflow_id_for,
)
from app.settings import get_settings

APP_NAME = "money-safe-agent"
# Workflows a worker still has to run or finish.
UNFINISHED_STATUSES = ["ENQUEUED", "PENDING"]


@lru_cache
def get_dbos_client() -> DBOSClient:
    """One client per process; it holds a connection pool to DBOS's tables."""
    return DBOSClient(
        system_database_url=get_settings().dbos_database_url, application_name=APP_NAME
    )


def enqueue_payout(
    payout_id: UUID, trace: Context | None = None, workflow_id: str | None = None
) -> None:
    """Hand the payout to the worker through DBOS's queue in Postgres. `trace` is the
    context its workflow's spans go under; None means the current one. `workflow_id`
    None means the payout's own (`workflow_id_for`); a retried review passes its own."""
    options: EnqueueOptions = {
        "queue_name": PAYOUT_QUEUE,
        "workflow_name": WORKFLOW_NAME,
        "workflow_id": workflow_id or workflow_id_for(payout_id),
        "otel_context": trace or otel_context.get_current(),
    }
    get_dbos_client().enqueue(options, str(payout_id))


def enqueue_provider_event(event_id: int, trace: Context | None = None) -> None:
    """Have the worker apply a stored webhook event (`event_workflow.py`). `trace` as
    for `enqueue_payout`."""
    options: EnqueueOptions = {
        "queue_name": PAYOUT_QUEUE,
        "workflow_name": EVENT_WORKFLOW_NAME,
        "workflow_id": event_workflow_id(event_id),
        "otel_context": trace or otel_context.get_current(),
    }
    get_dbos_client().enqueue(options, event_id)


def count_unfinished_workflows() -> Counter[str]:
    """Unfinished workflows per version. Queued-but-unstarted ones show as "any": any
    version's worker may start them, so only started ones block a version bump."""
    workflows = get_dbos_client().list_workflows(
        status=UNFINISHED_STATUSES, load_input=False, load_output=False
    )
    return Counter(workflow.app_version or "any" for workflow in workflows)
