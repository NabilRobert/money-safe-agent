"""The fake bank's memory: the payouts it has accepted, found by id, key or reference.

Each payout is stored with its plan: status changes and webhooks (`timeline.py`). Its status is
worked out when it is read, from how long ago it was accepted, so nothing runs in the
background.
"""

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal

from app.providers.xendit_schemas import CreatePayoutRequest, Payout, Transaction
from fakebank.timeline import PayoutPlan, status_at

# What test mode reports, not the docs' SUCCESS (D32).
TransactionStatus = Literal["PENDING", "SUCCESSFUL", "FAILED", "VOIDED", "REVERSED"]
TRANSACTION_STATUS_BY_PAYOUT_STATUS: Final[dict[str, TransactionStatus]] = {
    "SUCCEEDED": "SUCCESSFUL",
    "FAILED": "FAILED",
    "REJECTED": "FAILED",
    "REVERSED": "REVERSED",
}


@dataclass(frozen=True)
class StoredPayout:
    accepted: Payout
    request: CreatePayoutRequest
    accepted_at: float  # time.monotonic() when it was accepted.
    plan: PayoutPlan


def utc_timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class PayoutStore:
    def __init__(self, on_accept: Callable[[StoredPayout], None] | None = None) -> None:
        # Called once for each newly accepted payout (to schedule its webhooks); None: no hook.
        self._on_accept = on_accept
        self._lock = threading.Lock()
        self._by_id: dict[str, StoredPayout] = {}
        self._by_key: dict[str, StoredPayout] = {}

    def create(
        self,
        request: CreatePayoutRequest,
        idempotency_key: str | None,
        plan: PayoutPlan,
    ) -> Payout | None:
        """Accept a payout. None means the key was already used with a different body."""
        # Xendit gives a request without a key a random one, so it is never a repeat.
        key = idempotency_key or str(uuid.uuid4())
        with self._lock:
            earlier = self._by_key.get(key)
            if earlier is not None:
                return earlier.accepted if earlier.request == request else None
            stored = StoredPayout(self._accept(request), request, time.monotonic(), plan)
            self._by_key[key] = stored
            self._by_id[stored.accepted.payout_id] = stored
        if self._on_accept is not None:
            self._on_accept(stored)
        return stored.accepted

    def get(self, payout_id: str) -> Payout | None:
        """The payout as it stands now; None if this bank never accepted it."""
        with self._lock:
            stored = self._by_id.get(payout_id)
        if stored is None:
            return None
        current = status_at(stored.plan.changes, time.monotonic() - stored.accepted_at)
        return stored.accepted.model_copy(
            update={"status": current.status, "failure_code": current.failure_code}
        )

    def transactions_for(self, reference_id: str) -> list[Transaction]:
        with self._lock:
            matches = [s for s in self._by_id.values() if s.accepted.reference_id == reference_id]
        transactions: list[Transaction] = []
        for stored in matches:
            payout = self.get(stored.accepted.payout_id)
            assert payout is not None  # It came from the same store.
            transactions.append(
                Transaction(
                    id=f"txn_{payout.payout_id.removeprefix('po-')}",
                    product_id=payout.payout_id,
                    reference_id=payout.reference_id,
                    status=TRANSACTION_STATUS_BY_PAYOUT_STATUS.get(payout.status, "PENDING"),
                    amount=payout.destination_amount,
                )
            )
        return transactions

    @staticmethod
    def _accept(request: CreatePayoutRequest) -> Payout:
        now = utc_timestamp()
        return Payout(
            payout_id=f"po-{uuid.uuid4()}",
            reference_id=request.reference_id,
            status="ACCEPTED",
            destination_currency="IDR",
            destination_amount=request.payout_details.destination_amount,
            created=now,
            updated=now,
        )
