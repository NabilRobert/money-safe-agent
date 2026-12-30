"""The provider-event workflow: what happens after a webhook was stored.

The webhook route only stores the event and queues this workflow (03, step 6). Here the
attempt the event is about is checked at the provider and the result applied, exactly as
the payout workflow's own polling does. That covers news that arrives after the payout
workflow has ended, such as REVERSED days after SUCCEEDED. Then the payout workflow, if
it is still waiting, is woken so it notices at once.

Each stored event gets one workflow (id `provider-event-<event id>`), and duplicates are
never stored, so a webhook Xendit sends three times is applied once.
"""

from dataclasses import dataclass
from uuid import UUID

from dbos import DBOS
from sqlalchemy import select

from app.db import get_sessionmaker
from app.payouts.provider_trouble import ProviderTrouble
from app.payouts.tables import PayoutAttempt
from app.payouts.workflow import (
    EVENT_WORKFLOW_NAME,
    PROVIDER_EVENT_TOPIC,
    ProviderWaits,
    check_attempt_step,
    workflow_id_for,
)
from app.providers.tables import ProviderEvent


@dataclass(frozen=True)
class EventAttempt:
    """The payout attempt a stored webhook event is about."""

    payout_id: UUID
    attempt_number: int
    reference_id: str
    provider_payout_id: str  # As the event gave it; checked against reference_id.


def event_workflow_id(event_id: int) -> str:
    return f"provider-event-{event_id}"


@DBOS.step()
def find_event_attempt_step(event_id: int) -> EventAttempt | None:
    """The attempt the event names; None for a reference this app never sent."""
    with get_sessionmaker()() as session:
        row = session.execute(
            select(
                PayoutAttempt.payout_id,
                PayoutAttempt.attempt_number,
                PayoutAttempt.reference_id,
                ProviderEvent.provider_payout_id,
            )
            .join(ProviderEvent, ProviderEvent.reference_id == PayoutAttempt.reference_id)
            .where(ProviderEvent.id == event_id)
        ).one_or_none()
    if row is None:
        return None
    payout_id, attempt_number, reference_id, provider_payout_id = row
    return EventAttempt(
        payout_id=payout_id,
        attempt_number=attempt_number,
        reference_id=reference_id,
        provider_payout_id=provider_payout_id,
    )


def check_until_answered(attempt: EventAttempt) -> str | None:
    """Check the attempt at the provider, waiting out an outage as the payout workflow
    does. None when the provider refused, or stayed down past the wait budget: the
    nightly reconciliation then reports whatever this event would have changed."""
    waits = ProviderWaits.from_settings()
    while True:
        checked = check_attempt_step(
            str(attempt.payout_id),
            attempt.attempt_number,
            attempt.reference_id,
            attempt.provider_payout_id,
        )
        if not isinstance(checked, ProviderTrouble):
            return checked
        if not checked.is_transient or waits.is_used_up:
            return None
        DBOS.sleep(waits.take_next())


@DBOS.workflow(name=EVENT_WORKFLOW_NAME)
def apply_provider_event(event_id: int) -> str | None:
    """Apply one stored event. Returns the payout's status; None if the event names no
    attempt of ours (it stays stored for reconciliation, slice 7), or if the provider
    couldn't be asked about it (D34)."""
    attempt = find_event_attempt_step(event_id)
    if attempt is None:
        return None
    status = check_until_answered(attempt)
    if status is None:
        return None
    payout_workflow_id = workflow_id_for(attempt.payout_id)
    # A payout run some other way (a test, a hand-started workflow) has no workflow under
    # this id; sending to an id that doesn't exist is an error in DBOS.
    if DBOS.get_workflow_status(payout_workflow_id) is not None:
        DBOS.send(payout_workflow_id, "provider-event", PROVIDER_EVENT_TOPIC)
    return status
