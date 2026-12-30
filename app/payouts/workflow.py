"""The payout workflow (D6): open an attempt and reserve, submit, wait, then settle or
release (03, step 5), with a new attempt after a failure Xendit says to retry.

DBOS saves each step's result in Postgres. After a crash the workflow runs again from
the top, replaying saved results and running the first unfinished step for real. A step
can therefore run more than once: when it did its work but crashed before DBOS saved
the result. So every step here is safe to repeat:
- the database steps lock the payout and check before writing (`attempts.py`);
- `submit_attempt` asks the provider for the attempt's `reference_id` before sending,
  and sends with that same value as the idempotency key;
- `check_attempt` reads the provider and applies the news through the state machine
  (`progress.py`), which ignores anything it has already applied.

When the provider is down, its steps return a `ProviderTrouble` instead of raising, and
the workflow waits and asks again, durably, so a restart mid-outage carries on (D34). A
payout the provider refuses, or that waits too long, goes to manual_review; none is
left in an errored workflow.

Importing this module registers the workflow with DBOS; it doesn't connect to anything.
"""

import logging
from dataclasses import dataclass
from uuid import UUID

import httpx
from dbos import DBOS

from app.db import get_sessionmaker
from app.payouts.attempts import OpenAttempt, open_attempt, record_acceptance
from app.payouts.outcomes import classify
from app.payouts.progress import apply_provider_outcome, send_to_manual_review
from app.payouts.provider_trouble import ProviderTrouble, trouble_of
from app.payouts.states import WAITING_STATES
from app.payouts.tables import Payout
from app.payouts.trace import trace_context_of_payout
from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import (
    AccountDetails,
    Address,
    CreatePayoutRequest,
    PayoutDetails,
    Recipient,
)
from app.settings import get_settings
from app.tracing import TRACEPARENT

PAYOUT_QUEUE = "payouts"
WORKFLOW_NAME = "pay_payout"
EVENT_WORKFLOW_NAME = "apply_provider_event"
# The webhook sends a message on this topic to wake a waiting workflow early.
PROVIDER_EVENT_TOPIC = "provider-event"


logger = logging.getLogger(__name__)


def workflow_id_for(payout_id: UUID) -> str:
    """One workflow id per payout, so queueing the same payout twice runs it once."""
    return f"payout-{payout_id}"


def review_workflow_id(payout_id: UUID, review_id: int) -> str:
    """The workflow a retry verdict queues (D35). The payout's own id is taken by the
    workflow that ended in manual_review, and one per review runs each retry once."""
    return f"payout-{payout_id}-review-{review_id}"


def build_payout_request(
    payout: Payout, reference_id: str, traceparent: str | None
) -> CreatePayoutRequest:
    """The provider request for one attempt. The account comes from the payout row only.

    `traceparent` is the payout's stored trace, never the current span's: a retry under
    the same idempotency key must send the same body."""
    metadata = {TRACEPARENT: traceparent} if traceparent is not None else None
    return CreatePayoutRequest(
        reference_id=reference_id,
        recipient=Recipient(
            business_name=payout.supplier_name,
            account_details=AccountDetails(
                account_holder_name=payout.account_holder_name,
                account_number=payout.account_number,
                routing_value_1=payout.bank_bic,
            ),
            address=Address(city=payout.city, street_line_1=payout.street_address),
        ),
        payout_details=PayoutDetails(destination_amount=payout.amount),
        description=payout.description,
        metadata=metadata,
    )


@DBOS.step()
def open_attempt_step(payout_id: str) -> OpenAttempt | None:
    with get_sessionmaker().begin() as session:
        return open_attempt(session, UUID(payout_id))


@DBOS.step()
def submit_attempt_step(attempt: OpenAttempt) -> str | ProviderTrouble:
    """Send the attempt unless the provider already has it. Returns the provider's id."""
    provider_payout_id = attempt.provider_payout_id
    if provider_payout_id is None:
        try:
            provider_payout_id = _send_unless_known(attempt)
        except httpx.HTTPError as error:
            return trouble_of(error)
    with get_sessionmaker().begin() as session:
        record_acceptance(session, attempt.payout_id, attempt.attempt_number, provider_payout_id)
    return provider_payout_id


def _send_unless_known(attempt: OpenAttempt) -> str:
    client = XenditClient(get_settings())
    try:
        known_id = client.find_payout_id(attempt.reference_id)
        if known_id is not None:
            return known_id
        with get_sessionmaker()() as session:
            payout = session.get_one(Payout, attempt.payout_id)
            traceparent = trace_context_of_payout(session, attempt.payout_id)
            request = build_payout_request(payout, attempt.reference_id, traceparent)
        return client.create_payout(request, idempotency_key=attempt.reference_id).payout_id
    finally:
        client.close()


@DBOS.step()
def check_attempt_step(
    payout_id: str, attempt_number: int, reference_id: str, provider_payout_id: str
) -> str | ProviderTrouble:
    """Read the attempt's payout at the provider and apply it. Returns the payout's status,
    or the trouble that kept the provider from answering.

    The status always comes from the provider, never from a webhook's body, so a forged
    or stale webhook can't settle a payout.
    """
    client = XenditClient(get_settings())
    try:
        provider_payout = client.get_payout(provider_payout_id)
    except httpx.HTTPError as error:
        return trouble_of(error)
    finally:
        client.close()
    with get_sessionmaker().begin() as session:
        if provider_payout.reference_id != reference_id:
            # Not this attempt's payout (a misrouted or forged webhook): change nothing.
            logger.warning("Payout %s is not attempt %s", provider_payout_id, reference_id)
            return session.get_one(Payout, UUID(payout_id)).status
        outcome = classify(provider_payout.status, provider_payout.failure_code)
        return apply_provider_outcome(
            session, UUID(payout_id), attempt_number, outcome, get_settings().payout_max_attempts
        )


@DBOS.step()
def manual_review_step(payout_id: str, reason: str) -> str:
    with get_sessionmaker().begin() as session:
        return send_to_manual_review(session, UUID(payout_id), reason)


@DBOS.step()
def read_payout_status_step(payout_id: str) -> str:
    with get_sessionmaker()() as session:
        return session.get_one(Payout, UUID(payout_id)).status


@dataclass
class ProviderWaits:
    """The waits between one attempt's provider calls: from the poll interval, doubling up
    to its cap, for at most `payout_max_wait_seconds` in all. Plain arithmetic, so a
    replayed workflow computes the same waits."""

    interval: float
    cap: float
    budget: float
    waited: float = 0.0

    @classmethod
    def from_settings(cls) -> "ProviderWaits":
        settings = get_settings()
        return cls(
            interval=settings.payout_poll_interval_seconds,
            cap=settings.payout_max_poll_interval_seconds,
            budget=settings.payout_max_wait_seconds,
        )

    @property
    def is_used_up(self) -> bool:
        return self.waited >= self.budget

    def take_next(self) -> float:
        """The next wait, in seconds, counted as waited."""
        wait = self.interval
        self.waited += wait
        self.interval = min(wait * 2, self.cap)
        return wait


def submit_until_accepted(attempt: OpenAttempt) -> str | None:
    """Send the attempt, waiting out a provider outage. Returns the provider's id, or None
    once the payout has gone to manual_review instead.

    Each try looks the reference up before sending, so trying again never sends twice. A
    refusal, or an outage longer than the wait budget, goes to manual_review.
    """
    waits = ProviderWaits.from_settings()
    while True:
        sent = submit_attempt_step(attempt)
        if not isinstance(sent, ProviderTrouble):
            return sent
        if not sent.is_transient or waits.is_used_up:
            manual_review_step(str(attempt.payout_id), f"sending failed: {sent.reason}")
            return None
        DBOS.sleep(waits.take_next())


def wait_for_outcome(attempt: OpenAttempt, provider_payout_id: str) -> str:
    """Check the attempt until the payout leaves submitted/in_flight; returns its status.

    Between checks the workflow waits for a webhook's wake-up message or the next wait,
    whichever comes first. A check the provider can't answer counts as still waiting; one
    it refuses goes to manual_review, as does a payout still waiting when the budget is
    used up. Both the message and the wait survive a restart.
    """
    payout_id = str(attempt.payout_id)
    waits = ProviderWaits.from_settings()
    while True:
        checked = check_attempt_step(
            payout_id, attempt.attempt_number, attempt.reference_id, provider_payout_id
        )
        if isinstance(checked, ProviderTrouble):
            if not checked.is_transient:
                return manual_review_step(payout_id, f"checking failed: {checked.reason}")
        elif checked not in WAITING_STATES:
            return checked
        if waits.is_used_up:
            reason = f"no final status from the provider after {waits.waited:.0f} seconds"
            return manual_review_step(payout_id, reason)
        DBOS.recv(PROVIDER_EVENT_TOPIC, timeout_seconds=waits.take_next())


def pay_one_attempt(payout_id: str) -> str:
    """Open (or resume) an attempt, send it and wait for its result. Returns the status."""
    attempt = open_attempt_step(payout_id)
    if attempt is None:
        # Already finished, or not approved: nothing to send.
        return read_payout_status_step(payout_id)
    provider_payout_id = submit_until_accepted(attempt)
    if provider_payout_id is None:
        return read_payout_status_step(payout_id)
    return wait_for_outcome(attempt, provider_payout_id)


@DBOS.workflow(name=WORKFLOW_NAME)
def pay_payout(payout_id: str) -> str:
    """Pay one approved payout. Returns the payout's status when the workflow ends.

    "approved" after an attempt means it failed with a code worth retrying, so the
    workflow waits (Xendit says 1-3 hours) and opens the next attempt.
    """
    settings = get_settings()
    status = pay_one_attempt(payout_id)
    for _ in range(settings.payout_max_attempts - 1):
        if status != "approved":
            break
        DBOS.sleep(settings.payout_retry_delay_seconds)
        status = pay_one_attempt(payout_id)
    return status
