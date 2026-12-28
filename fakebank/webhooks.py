"""The fake bank's webhooks: one POST per planned delivery (`timeline.py`), on a timer.

Deliveries can be on time, late, repeated or out of order, as Xendit's are (02, §5). A
failed delivery is logged and dropped: the payout workflow also polls, so a lost webhook
only makes a payout slower.
"""

import logging
import threading

import httpx

from app.providers.xendit_schemas import PayoutWebhookEvent
from fakebank.store import StoredPayout, utc_timestamp
from fakebank.timeline import Delivery

DELIVERY_TIMEOUT_SECONDS = 10.0
FAKE_BUSINESS_ID = "fakebank-business"

logger = logging.getLogger(__name__)


class WebhookSender:
    """Sends a payout's planned webhooks to one callback URL, each on its own timer."""

    def __init__(self, callback_url: str, callback_token: str) -> None:
        self._callback_url = callback_url
        self._callback_token = callback_token

    def schedule(self, stored: StoredPayout) -> None:
        for delivery in stored.plan.deliveries:
            timer = threading.Timer(delivery.after_seconds, self._deliver, (stored, delivery))
            timer.daemon = True
            timer.start()

    def _deliver(self, stored: StoredPayout, delivery: Delivery) -> None:
        change = delivery.change
        event = PayoutWebhookEvent(
            event=delivery.event,
            business_id=FAKE_BUSINESS_ID,
            created=utc_timestamp(),
            data=stored.accepted.model_copy(
                update={
                    "status": change.status,
                    "failure_code": change.failure_code,
                    "updated": utc_timestamp(),
                }
            ),
        )
        try:
            response = httpx.post(
                self._callback_url,
                content=event.model_dump_json(),
                headers={
                    "content-type": "application/json",
                    "x-callback-token": self._callback_token,
                },
                timeout=DELIVERY_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            logger.warning("Webhook for %s not delivered: %s", stored.accepted.payout_id, error)
