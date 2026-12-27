"""The Xendit client against Xendit's real test mode (slice 6, D32): the same calls the
workflow makes, and the questions the docs left open.

Skipped without XENDIT_TEST_SECRET_KEY (tests/xendit_test_mode.py says how to run them).
Each test makes new test-mode payouts; nothing is cleaned up, because Xendit has no
delete and test mode moves no money.
"""

import uuid
from collections.abc import Iterator

import httpx
import pytest

from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import ProviderError
from tests.xendit_test_mode import (
    FORCED_FAILURES,
    SETTLE_SECONDS,
    TEST_AMOUNT,
    ForcedFailure,
    client_settings,
    new_reference_id,
    payout_request,
    wait_for_final,
    wait_until,
    xendit_key_or_skip,
)

pytestmark = pytest.mark.timeout(SETTLE_SECONDS + 60)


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


def test_unknown_reference_id_finds_nothing(client: XenditClient) -> None:
    assert client.find_payout_id(f"never-sent-{uuid.uuid4()}") is None


@pytest.mark.parametrize("forced", FORCED_FAILURES, ids=lambda forced: forced.failure_code)
def test_magic_account_fails_with_its_code(client: XenditClient, forced: ForcedFailure) -> None:
    reference_id = new_reference_id()
    request = payout_request(reference_id, forced.account_number, forced.holder_name)
    created = client.create_payout(request, idempotency_key=reference_id)
    final = wait_for_final(client, created.payout_id)
    assert (final.status, final.failure_code) == ("FAILED", forced.failure_code)
