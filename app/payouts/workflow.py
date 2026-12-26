"""The payout workflow (D6): open an attempt and reserve, submit, wait, then settle or
release (03, step 5).

DBOS saves each step's result in Postgres. After a crash the workflow runs again from
the top, replaying saved results and running the first unfinished step for real. A step
can therefore run more than once: when it did its work but crashed before DBOS saved
the result. So every step here is safe to repeat:
- the database steps lock the payout and check before writing (`attempts.py`);
- `submit_attempt` asks the provider for the attempt's `reference_id` before sending,
  and sends with that same value as the idempotency key.

Importing this module registers the workflow with DBOS; it doesn't connect to anything.
"""

from uuid import UUID

from dbos import DBOS

from app.db import get_sessionmaker
from app.payouts.attempts import (
    FinalOutcome,
    OpenAttempt,
    finish_attempt,
    open_attempt,
    record_acceptance,
)
from app.payouts.tables import Payout
from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import (
    AccountDetails,
    CreatePayoutRequest,
    PayoutDetails,
    ProviderStatus,
    Recipient,
)
from app.settings import get_settings

PAYOUT_QUEUE = "payouts"
WORKFLOW_NAME = "pay_payout"
# The webhook sends a message on this topic to wake a waiting workflow early.
PROVIDER_EVENT_TOPIC = "provider-event"
# Provider calls are retried a few times for network blips. Safe because of the
# reference lookup and the idempotency key.
PROVIDER_CALL_ATTEMPTS = 3


class PayoutStillPendingError(RuntimeError):
    def __init__(self, provider_payout_id: str, polls: int) -> None:
        super().__init__(
            f"Provider payout {provider_payout_id} had no final status after {polls} polls: "
            "look it up at the provider before doing anything else (runbook, stuck payout)."
        )


def build_payout_request(payout: Payout, reference_id: str) -> CreatePayoutRequest:
    """The provider request for one attempt. The account comes from the payout row only."""
    return CreatePayoutRequest(
        reference_id=reference_id,
        recipient=Recipient(
            business_name=payout.supplier_name,
            account_details=AccountDetails(
                account_holder_name=payout.account_holder_name,
                account_number=payout.account_number,
                routing_value_1=payout.bank_bic,
            ),
        ),
        payout_details=PayoutDetails(destination_amount=payout.amount),
        description=payout.description,
    )


@DBOS.step()
def open_attempt_step(payout_id: str) -> OpenAttempt | None:
    with get_sessionmaker().begin() as session:
        return open_attempt(session, UUID(payout_id))


@DBOS.step(retries_allowed=True, max_attempts=PROVIDER_CALL_ATTEMPTS)
def submit_attempt_step(attempt: OpenAttempt) -> str:
    """Send the attempt unless the provider already has it. Returns the provider's id."""
    provider_payout_id = attempt.provider_payout_id
    if provider_payout_id is None:
        provider_payout_id = _send_unless_known(attempt)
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
            request = build_payout_request(payout, attempt.reference_id)
        return client.create_payout(request, idempotency_key=attempt.reference_id).payout_id
    finally:
        client.close()


@DBOS.step(retries_allowed=True, max_attempts=PROVIDER_CALL_ATTEMPTS)
def read_provider_status_step(provider_payout_id: str) -> ProviderStatus:
    client = XenditClient(get_settings())
    try:
        return client.get_payout(provider_payout_id).status
    finally:
        client.close()


def wait_for_outcome(provider_payout_id: str) -> FinalOutcome:
    """Read the provider's status until it is final.

    Between reads the workflow waits for a webhook's wake-up message, or for the poll
    interval, whichever comes first. The webhook only says "look now": the status is
    always read from the provider itself, so a forged or stale webhook can't settle a
    payout. Both the message and the wait survive a restart.
    """
    settings = get_settings()
    for _ in range(settings.payout_max_polls):
        status = read_provider_status_step(provider_payout_id)
        if status == "SUCCEEDED" or status == "FAILED":
            return status
        DBOS.recv(PROVIDER_EVENT_TOPIC, timeout_seconds=settings.payout_poll_interval_seconds)
    raise PayoutStillPendingError(provider_payout_id, settings.payout_max_polls)


@DBOS.step()
def finish_attempt_step(payout_id: str, attempt_number: int, outcome: FinalOutcome) -> str:
    with get_sessionmaker().begin() as session:
        return finish_attempt(session, UUID(payout_id), attempt_number, outcome)


@DBOS.step()
def read_payout_status_step(payout_id: str) -> str:
    with get_sessionmaker()() as session:
        return session.get_one(Payout, UUID(payout_id)).status


@DBOS.workflow(name=WORKFLOW_NAME)
def pay_payout(payout_id: str) -> str:
    """Pay one approved payout. Returns the payout's status when the workflow ends."""
    attempt = open_attempt_step(payout_id)
    if attempt is None:
        # Already paid, failed or not approved: nothing to send.
        return read_payout_status_step(payout_id)
    provider_payout_id = submit_attempt_step(attempt)
    outcome = wait_for_outcome(provider_payout_id)
    return finish_attempt_step(payout_id, attempt.attempt_number, outcome)
