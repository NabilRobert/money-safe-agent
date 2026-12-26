"""The fake bank's webhook: once a payout settles, POST a `v3_payout.succeeded` event.

One delivery, on time, no retries: the happy path. Late, duplicate and out-of-order
deliveries are slice 2's failure modes.
"""

import logging
import threading

import httpx

from app.providers.xendit_schemas import Payout, PayoutWebhookEvent
from fakebank.store import utc_timestamp

DELIVERY_TIMEOUT_SECONDS = 10.0
FAKE_BUSINESS_ID = "fakebank-business"

logger = logging.getLogger(__name__)


class WebhookSender:
    def __init__(self, callback_url: str, callback_token: str, delay_seconds: float) -> None:
        self._callback_url = callback_url
        self._callback_token = callback_token
        self._delay_seconds = delay_seconds

    def schedule_success(self, accepted: Payout) -> None:
        """Deliver the SUCCEEDED event once the payout's settle delay has passed."""
        timer = threading.Timer(self._delay_seconds, self._deliver, args=(accepted,))
        timer.daemon = True
        timer.start()

    def _deliver(self, accepted: Payout) -> None:
        event = PayoutWebhookEvent(
            event="v3_payout.succeeded",
            business_id=FAKE_BUSINESS_ID,
            created=utc_timestamp(),
            data=accepted.model_copy(update={"status": "SUCCEEDED", "updated": utc_timestamp()}),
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
            # The workflow also polls, so a lost webhook only makes the payout slower.
            logger.warning("Webhook for %s not delivered: %s", accepted.payout_id, error)
