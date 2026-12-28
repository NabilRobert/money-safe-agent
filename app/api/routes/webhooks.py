"""The provider's webhook: verify, store, reply at once, queue the work afterwards.

The work in the request is one insert. Queueing the provider-event workflow runs after
the response is sent, and the payout itself only changes inside a workflow.
"""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from opentelemetry import context as otel_context
from opentelemetry.trace import SpanKind
from pydantic import ValidationError

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError
from app.payouts.dbos_client import enqueue_provider_event
from app.providers.webhooks import is_valid_callback_token, store_event, traceparent_of
from app.providers.xendit_schemas import PayoutWebhookEvent
from app.settings import get_settings
from app.tracing import span_under

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


async def read_raw_body(request: Request) -> bytes:
    return await request.body()


@router.post("/xendit/payouts")
def receive_payout_event(
    raw_body: Annotated[bytes, Depends(read_raw_body)],
    session: SessionDependency,
    background: BackgroundTasks,
    x_callback_token: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    if not is_valid_callback_token(x_callback_token, get_settings().provider_callback_token):
        raise ProblemError(
            401, "Bad callback token", "x-callback-token doesn't match: check the dashboard token."
        )
    try:
        event = PayoutWebhookEvent.model_validate_json(raw_body)
    except ValidationError as error:
        raise ProblemError(
            400, "Unreadable event", "The body isn't a v3 payout webhook event."
        ) from error
    # In the trace of the payout it is about: its traceparent came back in the metadata.
    attributes = {
        "money_safe.provider.event": event.event,
        "money_safe.provider.payout_id": event.data.payout_id,
    }
    with span_under("receive webhook", traceparent_of(event), SpanKind.SERVER, attributes):
        event_id = store_event(session, event, raw_body.decode())
        session.commit()
        if event_id is not None:
            # The task runs after this span has ended, so it takes the context with it.
            background.add_task(enqueue_provider_event, event_id, otel_context.get_current())
    return {"status": "received"}
