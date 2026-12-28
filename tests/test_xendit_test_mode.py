"""The Xendit client against Xendit's real test mode (slice 6, D32): the same calls the
workflow makes, the questions the docs left open, the documented forced failures, and
the period listing the nightly reconciliation reads (D33).

Skipped without XENDIT_TEST_SECRET_KEY (tests/xendit_test_mode.py says how to run them).
Each test makes new test-mode payouts; nothing is cleaned up, because Xendit has no
delete and test mode moves no money.
"""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import Payout, ProviderError, Transaction
from tests.xendit_test_mode import (
    FAILURE_SETTLE_SECONDS,
    FORCED_FAILURES,
    ORDINARY_ACCOUNT_NUMBER,
    SETTLE_SECONDS,
    TEST_AMOUNT,
    client_settings,
    new_reference_id,
    payout_request,
    wait_for_final,
    wait_until,
    xendit_key_or_skip,
)

# The forced-failure batch waits longest; every other test waits SETTLE_SECONDS at most.
pytestmark = pytest.mark.timeout(FAILURE_SETTLE_SECONDS + 60)
# Room either side of the batch's sending, for the clocks of this machine and Xendit's.
CLOCK_SLACK = timedelta(minutes=1)
ORDINARY = "succeeds"  # The batch's key for its ordinary payout.


@pytest.fixture(scope="module")
def client() -> Iterator[XenditClient]:
    xendit = XenditClient(client_settings(xendit_key_or_skip()))
    yield xendit
    xendit.close()


def test_payout_to_an_ordinary_account_succeeds(client: XenditClient) -> None:
    reference_id = new_reference_id()
    created = client.create_payout(payout_request(reference_id), idempotency_key=reference_id)
    assert created.reference_id == reference_id
    final = wait_for_final(client, created.payout_id)
    assert final.status == "SUCCEEDED"


def test_amount_is_whole_rupiah(client: XenditClient) -> None:
    """Xendit says `destination_amount` is in "minor units". If that meant hundredths of a
    rupiah, Rp25.000 would come back as 2.500.000 or move Rp250."""
    reference_id = new_reference_id()
    created = client.create_payout(payout_request(reference_id), idempotency_key=reference_id)
    assert created.destination_amount == TEST_AMOUNT
    transaction = wait_until(
        lambda: client.find_transaction(reference_id),
        lambda found: found is not None,
        SETTLE_SECONDS,
    )
    assert transaction is not None
    assert transaction.amount == TEST_AMOUNT


def test_same_key_and_body_returns_the_first_payout(client: XenditClient) -> None:
    reference_id = new_reference_id()
    request = payout_request(reference_id)
    first = client.create_payout(request, idempotency_key=reference_id)
    again = client.create_payout(request, idempotency_key=reference_id)
    assert again.payout_id == first.payout_id


def test_same_key_with_a_different_body_is_refused(client: XenditClient) -> None:
    reference_id = new_reference_id()
    client.create_payout(payout_request(reference_id), idempotency_key=reference_id)
    changed = payout_request(reference_id, description="CONTOH INV-002")
    with pytest.raises(httpx.HTTPStatusError) as refused:
        client.create_payout(changed, idempotency_key=reference_id)
    assert refused.value.response.status_code == 409
    error = ProviderError.model_validate_json(refused.value.response.content)
    assert error.error_code == "DUPLICATE_ERROR"


def test_payout_is_found_by_its_reference_id(client: XenditClient) -> None:
    """Open question 9: the submit step's lookup before any retry depends on a v3 payout's
    transaction carrying its `reference_id`, with the payout id as `product_id`."""
    reference_id = new_reference_id()
    created = client.create_payout(payout_request(reference_id), idempotency_key=reference_id)
    found = wait_until(
        lambda: client.find_payout_id(reference_id),
        lambda payout_id: payout_id is not None,
        SETTLE_SECONDS,
    )
    assert found == created.payout_id


def test_settled_payout_is_still_found_by_its_reference_id(client: XenditClient) -> None:
    """Test mode reports a settled payout's transaction as SUCCESSFUL, which the docs don't
    list; the lookup must still read it, or a retry after settling would crash."""
    reference_id = new_reference_id()
    created = client.create_payout(payout_request(reference_id), idempotency_key=reference_id)
    assert wait_for_final(client, created.payout_id).status == "SUCCEEDED"
    assert client.find_payout_id(reference_id) == created.payout_id


def test_unknown_reference_id_finds_nothing(client: XenditClient) -> None:
    assert client.find_payout_id(f"never-sent-{uuid.uuid4()}") is None


@dataclass(frozen=True)
class SentBatch:
    """One ordinary payout and one to each magic account, sent together, all final."""

    ordinary: Payout
    failures: dict[str, Payout]  # By the failure code the account should force.
    listed: dict[str, Transaction]  # The period's transactions, by reference.


@pytest.fixture(scope="module")
def sent_batch(client: XenditClient) -> SentBatch:
    starts_at = datetime.now(UTC) - CLOCK_SLACK
    accounts = {ORDINARY: ORDINARY_ACCOUNT_NUMBER} | {
        forced.failure_code: forced.account_number for forced in FORCED_FAILURES
    }
    sent: dict[str, Payout] = {}
    for outcome, account_number in accounts.items():
        reference_id = new_reference_id()
        request = payout_request(reference_id, account_number=account_number)
        sent[outcome] = client.create_payout(request, idempotency_key=reference_id)
    # One listing per poll, not one read per payout: five reads every few seconds drew
    # 429 Too Many Requests from test mode (D33).
    references = {payout.reference_id for payout in sent.values()}

    def has_all_settled(found: dict[str, Transaction]) -> bool:
        for reference in references:
            if reference not in found or found[reference].status == "PENDING":
                return False
        return True

    listed = wait_until(
        lambda: list_by_reference(client, starts_at), has_all_settled, FAILURE_SETTLE_SECONDS
    )
    final = {outcome: client.get_payout(payout.payout_id) for outcome, payout in sent.items()}
    ordinary = final.pop(ORDINARY)
    return SentBatch(ordinary=ordinary, failures=final, listed=listed)


def list_by_reference(client: XenditClient, starts_at: datetime) -> dict[str, Transaction]:
    listing = client.list_transactions(starts_at, datetime.now(UTC) + CLOCK_SLACK)
    return {transaction.reference_id: transaction for transaction in listing}


def test_magic_accounts_fail_with_their_documented_codes(sent_batch: SentBatch) -> None:
    found = {
        code: (payout.status, payout.failure_code) for code, payout in sent_batch.failures.items()
    }
    assert found == {
        forced.failure_code: ("FAILED", forced.failure_code) for forced in FORCED_FAILURES
    }


def test_period_listing_shows_a_settled_payout_with_its_fee_and_vat(sent_batch: SentBatch) -> None:
    settled = sent_batch.listed[sent_batch.ordinary.reference_id]
    assert (settled.type, settled.status, settled.cashflow) == (
        "DISBURSEMENT",
        "SUCCESSFUL",
        "MONEY_OUT",
    )
    assert (settled.fee.xendit_fee, settled.fee.value_added_tax, settled.fee.status) == (
        2_500,
        275,
        "COMPLETED",
    )
    assert settled.net_amount == TEST_AMOUNT + 2_775


def test_failed_payout_in_the_listing_is_charged_no_fee(sent_batch: SentBatch) -> None:
    failed = sent_batch.listed[sent_batch.failures["INVALID_DESTINATION"].reference_id]
    assert failed.status == "FAILED"
    assert failed.fee.xendit_fee == 0
    assert failed.net_amount == TEST_AMOUNT
