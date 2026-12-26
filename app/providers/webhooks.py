"""Webhook intake: check the token and store the raw event once.

Nothing here changes a payout or the ledger. The route stores the event and returns at
once; the provider-event workflow (`app/payouts/event_workflow.py`) then reads the
status from the provider itself.
"""

import hmac

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.providers.tables import ProviderEvent
from app.providers.xendit_schemas import PayoutWebhookEvent


def is_valid_callback_token(given: str | None, expected: str) -> bool:
    """Constant-time compare, so the time taken leaks nothing about the token.

    An empty expected token refuses everything: a missing setting must not mean "open".
    """
    if not expected or given is None:
        return False
    return hmac.compare_digest(given.encode(), expected.encode())


def store_event(session: Session, event: PayoutWebhookEvent, raw_body: str) -> int | None:
    """Store the event unless it is a repeat. Returns the new event's id; None for a repeat.

    A repeat is the same (provider payout id, status): Xendit retries a delivery it
    thinks failed, and sends duplicates anyway (02, §5).
    """
    payout = event.data
    stored_id = session.scalar(
        pg_insert(ProviderEvent)
        .values(
            provider_payout_id=payout.payout_id,
            reference_id=payout.reference_id,
            status=payout.status,
            raw_body=raw_body,
        )
        .on_conflict_do_nothing(constraint="one_event_per_payout_status")
        .returning(ProviderEvent.id)
    )
    return stored_id
