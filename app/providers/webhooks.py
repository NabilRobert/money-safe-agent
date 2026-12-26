"""Webhook intake: check the token, store the raw event once, and say whom to wake.

Nothing here changes a payout or the ledger. The route stores the event and returns at
once; the payout's workflow, once woken, reads the status from the provider itself.
"""

import hmac
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.payouts.tables import PayoutAttempt
from app.providers.tables import ProviderEvent
from app.providers.xendit_schemas import PayoutWebhookEvent


def is_valid_callback_token(given: str | None, expected: str) -> bool:
    """Constant-time compare, so the time taken leaks nothing about the token.

    An empty expected token refuses everything: a missing setting must not mean "open".
    """
    if not expected or given is None:
        return False
    return hmac.compare_digest(given.encode(), expected.encode())


def store_event(session: Session, event: PayoutWebhookEvent, raw_body: str) -> UUID | None:
    """Store the event unless it is a repeat. Returns the payout to wake, if any.

    None means a duplicate, or a reference we don't know (kept for reconciliation).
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
    if stored_id is None:
        return None
    return session.scalar(
        select(PayoutAttempt.payout_id).where(PayoutAttempt.reference_id == payout.reference_id)
    )
