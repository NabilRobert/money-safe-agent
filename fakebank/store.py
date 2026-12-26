"""The fake bank's memory: the payouts it has accepted, found by id, key or reference.

A payout's status is worked out when it is read, from how long ago it was accepted, so
nothing runs in the background.
"""

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.providers.xendit_schemas import CreatePayoutRequest, Payout, Transaction


@dataclass(frozen=True)
class StoredPayout:
    accepted: Payout
    request: CreatePayoutRequest
    accepted_at: float  # time.monotonic() when it was accepted.


def utc_timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class PayoutStore:
    def __init__(
        self, settle_after_seconds: float, on_accept: Callable[[Payout], None] | None = None
    ) -> None:
        self._settle_after_seconds = settle_after_seconds
        # Called once for each newly accepted payout (to schedule its webhook); None: no hook.
        self._on_accept = on_accept
        self._lock = threading.Lock()
        self._by_id: dict[str, StoredPayout] = {}
        self._by_key: dict[str, StoredPayout] = {}

    def create(self, request: CreatePayoutRequest, idempotency_key: str | None) -> Payout | None:
        """Accept a payout. None means the key was already used with a different body."""
        # Xendit gives a request without a key a random one, so it is never a repeat.
        key = idempotency_key or str(uuid.uuid4())
        with self._lock:
            earlier = self._by_key.get(key)
            if earlier is not None:
                return earlier.accepted if earlier.request == request else None
            stored = StoredPayout(self._accept(request), request, time.monotonic())
            self._by_key[key] = stored
            self._by_id[stored.accepted.payout_id] = stored
        if self._on_accept is not None:
            self._on_accept(stored.accepted)
        return stored.accepted

    def get(self, payout_id: str) -> Payout | None:
        """The payout as it stands now; None if this bank never accepted it."""
        with self._lock:
            stored = self._by_id.get(payout_id)
        if stored is None:
            return None
        if time.monotonic() - stored.accepted_at < self._settle_after_seconds:
            return stored.accepted
        return stored.accepted.model_copy(update={"status": "SUCCEEDED"})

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
                    status="SUCCESS" if payout.status == "SUCCEEDED" else "PENDING",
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
