"""How the fake bank should misbehave, chosen per destination account.

A test (or the crash demo) sets up an account through the internal control endpoint
(`PUT /control/accounts/{account_number}`, docs/api.md) before paying it. Each new
payout to that account takes the next scenario in the list, and the last one repeats,
so "fail with TEMPORARY_TRANSFER_ERROR, then succeed" is two entries. A payout keeps its
scenario for every retry of the same `reference_id`. An account never set up behaves
like a healthy bank.
"""

import threading
from typing import Literal

from pydantic import BaseModel, Field

from app.providers.xendit_schemas import CreatePayoutRequest

# What goes wrong when the payout is created, on the first request for a reference only.
# timeout_after_accept: accepted, but the reply comes after the client gave up.
# server_error: a 500, with nothing accepted.
# refused: a 400, as Xendit answers a request it won't take; the workflow must not wait
# that out (D34).
AcceptFault = Literal["none", "timeout_after_accept", "server_error", "refused"]
# How the webhooks for the payout's status changes are delivered. lost: never, as when
# Xendit's six retries over a day all fail; only the reconciliation then sees the news.
WebhookDelivery = Literal["on_time", "late", "duplicate", "out_of_order", "lost"]
# What Xendit test mode charged per settled payout, before VAT (D33).
TEST_MODE_PAYOUT_FEE = 2_500


class Scenario(BaseModel):
    """What happens to one payout to the account."""

    # The payout's last status. A plain string, so a test can send one Xendit doesn't
    # have; REVERSED means SUCCEEDED first, then REVERSED.
    final_status: str = "SUCCEEDED"
    failure_code: str | None = None  # Set with final_status FAILED; None otherwise.
    accept_fault: AcceptFault = "none"
    webhooks: WebhookDelivery = "on_time"
    # The fee charged once the payout settles; VAT is added on top. Another value seeds
    # a fee difference for the reconciliation.
    payout_fee: int = Field(default=TEST_MODE_PAYOUT_FEE, ge=0)


class AccountSetup(BaseModel):
    """How payouts to one account behave, as a test sets it up."""

    # The account holder's name as the bank knows it. A payout naming someone else fails
    # with ACCOUNT_NAME_MISMATCH. None: any name is accepted.
    holder_name: str | None = None
    scenarios: list[Scenario] = Field(default_factory=lambda: [Scenario()], min_length=1)


def is_same_name(known: str, given: str) -> bool:
    """Bank name checks ignore case and spacing."""
    return " ".join(known.split()).casefold() == " ".join(given.split()).casefold()


class ScenarioBook:
    """Every account's setup, and which scenario each payout reference was given."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._accounts: dict[str, AccountSetup] = {}
        self._payouts_taken: dict[str, int] = {}  # Per account number.
        self._by_reference: dict[str, Scenario] = {}
        self._faulted_references: set[str] = set()

    def set_account(self, account_number: str, setup: AccountSetup) -> None:
        with self._lock:
            self._accounts[account_number] = setup
            self._payouts_taken[account_number] = 0

    def scenario_for(self, request: CreatePayoutRequest) -> Scenario:
        """The request's scenario, the same one every time its reference comes back."""
        with self._lock:
            known = self._by_reference.get(request.reference_id)
            if known is not None:
                return known
            scenario = self._take_next(request)
            self._by_reference[request.reference_id] = scenario
            return scenario

    def take_accept_fault(self, reference_id: str, scenario: Scenario) -> AcceptFault:
        """The scenario's accept fault the first time a reference is sent, then "none"."""
        with self._lock:
            if reference_id in self._faulted_references:
                return "none"
            self._faulted_references.add(reference_id)
            return scenario.accept_fault

    def _take_next(self, request: CreatePayoutRequest) -> Scenario:
        """The account's next scenario, or a name mismatch when the holder isn't known."""
        details = request.recipient.account_details
        setup = self._accounts.get(details.account_number, AccountSetup())
        taken = self._payouts_taken.get(details.account_number, 0)
        self._payouts_taken[details.account_number] = taken + 1
        last_index = len(setup.scenarios) - 1
        scenario = setup.scenarios[min(taken, last_index)]  # The last one repeats.
        known_name = setup.holder_name
        if known_name is not None and not is_same_name(known_name, details.account_holder_name):
            return scenario.model_copy(
                update={"final_status": "FAILED", "failure_code": "ACCOUNT_NAME_MISMATCH"}
            )
        return scenario
