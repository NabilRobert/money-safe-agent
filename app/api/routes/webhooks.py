"""The provider's webhook: verify, store, reply at once, wake the workflow afterwards.

The work in the request is one insert. Waking the workflow runs after the response is
sent, and the payout itself only changes inside the workflow.
"""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from pydantic import ValidationError

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError
from app.payouts.dbos_client import wake_payout_workflow
from app.providers.webhooks import is_valid_callback_token, store_event
from app.providers.xendit_schemas import PayoutWebhookEvent
from app.settings import get_settings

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
    payout_id = store_event(session, event, raw_body.decode())
    session.commit()
    if payout_id is not None:
        background.add_task(wake_payout_workflow, payout_id)
    return {"status": "received"}
