"""A fake payout's life: when its status changes, and when each webhook is delivered.

Times are seconds after the payout was accepted. The status a GET returns is the last
change whose time has passed, so nothing runs in the background except the webhook
timers.

Large payouts follow Bank Indonesia's RTGS hours (02, §4): above Rp250 juta, Xendit
sends by RTGS, which stops at 14:00 WIB and doesn't run on weekends or holidays. Such a
payout waits for the next business day; the fake bank compresses that wait to
`queued_settle_seconds`.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Final

from fakebank.scenarios import Scenario, WebhookDelivery

WIB = timezone(timedelta(hours=7), "WIB")
# Xendit sends amounts up to Rp250 juta by BI-FAST (24/7) and larger ones by RTGS.
RTGS_ABOVE_AMOUNT = 250_000_000
RTGS_CUTOFF = time(14, 0)
SATURDAY = 5

# Xendit sends webhooks for these statuses only (the v3 payout events).
WEBHOOK_EVENT_BY_STATUS: Final[dict[str, str]] = {
    "SUCCEEDED": "v3_payout.succeeded",
    "FAILED": "v3_payout.failed",
    "REVERSED": "v3_payout.reversed",
    "REJECTED": "v3_payout.rejected",
    "PENDING_COMPLIANCE_ASSESSMENT": "v3_payout.pending_compliance",
}
DUPLICATE_DELIVERIES = 3
SECONDS_BETWEEN_REPEATS = 0.2


@dataclass(frozen=True)
class StatusChange:
    after_seconds: float
    status: str
    failure_code: str | None = None  # Set when status is FAILED.


@dataclass(frozen=True)
class Delivery:
    after_seconds: float
    change: StatusChange
    event: str  # The webhook event name, e.g. v3_payout.succeeded.


@dataclass(frozen=True)
class Timings:
    settle_after_seconds: float
    reverse_after_seconds: float
    late_webhook_seconds: float


@dataclass(frozen=True)
class PayoutPlan:
    changes: list[StatusChange]
    deliveries: list[Delivery]
    payout_fee: int  # Charged once the payout settles, before VAT.


def plan_payout(scenario: Scenario, timings: Timings) -> PayoutPlan:
    changes = build_changes(scenario, timings)
    deliveries = plan_deliveries(changes, scenario.webhooks, timings.late_webhook_seconds)
    return PayoutPlan(changes, deliveries, scenario.payout_fee)


def waits_for_next_business_day(amount: int, accepted_at: datetime, holidays: set[date]) -> bool:
    """Whether an RTGS payout accepted now must wait for the next business day."""
    if amount <= RTGS_ABOVE_AMOUNT:
        return False  # BI-FAST runs every day, all day.
    local = accepted_at.astimezone(WIB)
    if local.weekday() >= SATURDAY or local.date() in holidays:
        return True
    return local.time() >= RTGS_CUTOFF


def build_changes(scenario: Scenario, timings: Timings) -> list[StatusChange]:
    settle = timings.settle_after_seconds
    changes = [StatusChange(0.0, "ACCEPTED"), StatusChange(settle / 2, "REQUESTED")]
    if scenario.final_status == "REVERSED":
        changes.append(StatusChange(settle, "SUCCEEDED"))
        changes.append(StatusChange(settle + timings.reverse_after_seconds, "REVERSED"))
    else:
        changes.append(StatusChange(settle, scenario.final_status, scenario.failure_code))
    return changes


def plan_deliveries(
    changes: list[StatusChange], delivery: WebhookDelivery, late_seconds: float
) -> list[Delivery]:
    notified = [change for change in changes if change.status in WEBHOOK_EVENT_BY_STATUS]
    if delivery == "lost":
        return []
    if delivery == "out_of_order":
        # All arrive after the last change, newest first.
        last = notified[-1].after_seconds if notified else 0.0
        notified.reverse()
        return [
            _delivery(last + index * SECONDS_BETWEEN_REPEATS, change)
            for index, change in enumerate(notified)
        ]
    deliveries: list[Delivery] = []
    for change in notified:
        if delivery == "late":
            deliveries.append(_delivery(change.after_seconds + late_seconds, change))
        elif delivery == "duplicate":
            for repeat in range(DUPLICATE_DELIVERIES):
                at = change.after_seconds + repeat * SECONDS_BETWEEN_REPEATS
                deliveries.append(_delivery(at, change))
        else:
            deliveries.append(_delivery(change.after_seconds, change))
    return deliveries


def status_at(changes: list[StatusChange], elapsed_seconds: float) -> StatusChange:
    current = changes[0]
    for change in changes:
        if change.after_seconds <= elapsed_seconds:
            current = change
    return current


def _delivery(at: float, change: StatusChange) -> Delivery:
    return Delivery(at, change, WEBHOOK_EVENT_BY_STATUS[change.status])
