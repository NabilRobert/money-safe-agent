"""The fake bank's memory: the payouts it has accepted, found by id, key or reference,
and listed as balance transactions the way Xendit test mode lists them (D33).

Each payout is stored with its plan: status changes, webhooks and fee (`timeline.py`). Its
status is worked out when it is read, from how long ago it was accepted, so nothing runs
in the background.
"""

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal

from app.providers.xendit_schemas import (
    CreatePayoutRequest,
    Payout,
    Transaction,
    TransactionFee,
)
from fakebank.timeline import PayoutPlan, StatusChange, status_at

# What test mode reports, not the docs' SUCCESS (D32).
TransactionStatus = Literal["PENDING", "SUCCESSFUL", "FAILED", "VOIDED", "REVERSED"]
TRANSACTION_STATUS_BY_PAYOUT_STATUS: Final[dict[str, TransactionStatus]] = {
    "SUCCEEDED": "SUCCESSFUL",
    "FAILED": "FAILED",
    "REJECTED": "FAILED",
    "REVERSED": "REVERSED",
}
# A fee is charged once a payout succeeds, and kept if it is later reversed (02, §5).
CHARGED_STATUSES: Final = frozenset({"SUCCEEDED", "REVERSED"})
# VAT on Xendit's fee: 11% (Rp275 on Rp2.500 in test mode, D33).
FEE_VAT_PERCENT = 11


@dataclass(frozen=True)
class StoredPayout:
    """One accepted payout, with the request it came from and its planned life."""

    accepted: Payout
    request: CreatePayoutRequest
    accepted_at: float  # time.monotonic() when it was accepted.
    plan: PayoutPlan
    accepted_on: datetime  # The same moment by the wall clock, in UTC.


def utc_timestamp() -> str:
    """Now, as Xendit prints times: 2026-12-27T17:00:00Z."""
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class PayoutStore:
    """The payouts the fake bank has accepted, kept in memory and safe across threads."""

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
            accepted = self._accept(request)
            accepted_on = datetime.fromisoformat(accepted.created)
            stored = StoredPayout(
                accepted=accepted,
                request=request,
                accepted_at=time.monotonic(),
                plan=plan,
                accepted_on=accepted_on,
            )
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
        current = self._current_change(stored)
        return stored.accepted.model_copy(
            update={"status": current.status, "failure_code": current.failure_code}
        )

    def transactions_for(self, reference_id: str) -> list[Transaction]:
        """The transactions of the payouts sent with this reference."""
        with self._lock:
            matches = [
                stored
                for stored in self._by_id.values()
                if stored.accepted.reference_id == reference_id
            ]
        return [self._transaction(stored) for stored in matches]

    def transactions_created(
        self, starts_at: datetime | None, ends_at: datetime | None
    ) -> list[Transaction]:
        """Transactions created from starts_at to ends_at, both included, newest first.
        None leaves that end of the period open."""
        earliest = starts_at or datetime.min.replace(tzinfo=UTC)
        latest = ends_at or datetime.max.replace(tzinfo=UTC)
        with self._lock:
            stored_payouts = list(self._by_id.values())
        inside = [stored for stored in stored_payouts if earliest <= stored.accepted_on <= latest]
        # Created times are whole seconds, as in test mode; ties keep the order of arrival.
        inside.sort(key=lambda stored: (stored.accepted_on, stored.accepted_at))
        return [self._transaction(stored) for stored in reversed(inside)]

    @staticmethod
    def _current_change(stored: StoredPayout) -> StatusChange:
        return status_at(stored.plan.changes, time.monotonic() - stored.accepted_at)

    def _transaction(self, stored: StoredPayout) -> Transaction:
        current = self._current_change(stored)
        amount = stored.accepted.destination_amount
        fee = TransactionFee(xendit_fee=0, value_added_tax=0, status="PENDING")
        if current.status in CHARGED_STATUSES:
            payout_fee = stored.plan.payout_fee
            vat = payout_fee * FEE_VAT_PERCENT // 100
            fee = TransactionFee(xendit_fee=payout_fee, value_added_tax=vat, status="COMPLETED")
        return Transaction(
            id=f"txn_{stored.accepted.payout_id.removeprefix('po-')}",
            type="DISBURSEMENT",
            product_id=stored.accepted.payout_id,
            reference_id=stored.accepted.reference_id,
            status=TRANSACTION_STATUS_BY_PAYOUT_STATUS.get(current.status, "PENDING"),
            cashflow="MONEY_OUT",
            amount=amount,
            # What left the balance: test mode shows a failed payout's own amount (D33).
            net_amount=amount + fee.xendit_fee + fee.value_added_tax,
            fee=fee,
            created=stored.accepted_on,
            updated=stored.accepted_on + timedelta(seconds=current.after_seconds),
        )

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
            # Echoed back, webhooks included, as Xendit does.
            metadata=dict(request.metadata) if request.metadata is not None else None,
        )
