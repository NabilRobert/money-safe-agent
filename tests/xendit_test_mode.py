"""What the Xendit test-mode tests share: the key, the client settings, and the forced
failures Xendit documents (slice 6, D32; corrected in D33).

The key is XENDIT_TEST_SECRET_KEY, in the environment or `.env`: a Development key with
write permission for Money-out. Without it these tests are skipped, unless
MONEY_SAFE_REQUIRE_XENDIT=1, where a missing key is a failure. CI has no key, so they
run by hand (README, "Run the Xendit test-mode tests").

Test mode moves no money. Magic account numbers from Xendit's "Test scenarios: payouts"
page force a failure code; any other account succeeds. During Xendit's Indonesia payouts
disruption of 2026-12-27 those failures took about three hours, then each ended with its
code; on 2026-12-28 one took five minutes (D33). The page's sanctions-screening holder
name still succeeds, so it isn't used. Test mode can't produce a reversal, a name
mismatch, a reply timeout or webhook disorder: those stay with the fake bank alone.
"""

import os
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

import pytest
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.providers.xendit import XenditClient
from app.providers.xendit_schemas import (
    AccountDetails,
    Address,
    CreatePayoutRequest,
    PayoutDetails,
    Recipient,
)
from app.providers.xendit_schemas import Payout as ProviderPayout
from app.settings import Settings
from tests.support import EXAMPLE_CITY, EXAMPLE_STREET

XENDIT_BASE_URL = "https://api.xendit.co"
TEST_KEY_PREFIX = "xnd_development_"
# Small, so a new test account's balance covers many runs, and above the smallest
# transfer a bank takes. Whole rupiah.
TEST_AMOUNT = 25_000
# Real network calls: allow a slow reply, and poll politely.
TIMEOUT_SECONDS = 30.0
POLL_SECONDS = 3.0
# How long a test-mode payout may take to reach a final status. Not documented; slice 6's
# first runs took about 3 minutes (D32).
SETTLE_SECONDS = 300.0
# Forced failures take longer: one took 4 min 52 s on 2026-12-28, and others were still
# REQUESTED after 5 minutes (D33).
FAILURE_SETTLE_SECONDS = 600.0
FINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED", "REVERSED", "REJECTED", "CANCELLED"})
# A made-up account number no magic scenario uses: ten digits, which BNI takes.
ORDINARY_ACCOUNT_NUMBER = "8800000001"
ORDINARY_HOLDER_NAME = "CV CONTOH SINAR ABADI"
# BNI, not BCA: test mode follows Xendit's live partner status, and during the Indonesia
# payouts disruption of 2026-12-27 its BCA payouts stayed ROUTING for hours while BNI's
# settled in about 3 minutes (D32). If these tests hang in ROUTING, check
# status.xendit.co before the code.
TEST_BANK_BIC = "BNINIDJA"


@dataclass(frozen=True)
class ForcedFailure:
    """A test-mode account number and the failure code a payout to it ends with."""

    account_number: str
    failure_code: str


# From Xendit's test scenarios page (read 2026-12-27); each ended as listed (D33).
FORCED_FAILURES = (
    ForcedFailure("123456", "TEMPORARY_TRANSFER_ERROR"),
    ForcedFailure("999999", "REJECTED_BY_CHANNEL"),
    ForcedFailure("121212", "INVALID_DESTINATION"),
    ForcedFailure("98018521", "TRANSFER_ERROR"),
)


class XenditTestModeKey(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    xendit_test_secret_key: str = ""  # Empty: no key, so the tests are skipped.


def xendit_key_or_skip() -> str:
    key = XenditTestModeKey().xendit_test_secret_key
    if not key:
        if os.environ.get("MONEY_SAFE_REQUIRE_XENDIT") == "1":
            pytest.fail("XENDIT_TEST_SECRET_KEY is not set: add a Development key to .env.")
        pytest.skip("XENDIT_TEST_SECRET_KEY is not set, so the Xendit test-mode tests skip.")
    if not key.startswith(TEST_KEY_PREFIX):
        pytest.fail("XENDIT_TEST_SECRET_KEY is not a Development key: use a test-mode key.")
    return key


def client_settings(key: str) -> Settings:
    """Settings for the client alone; it reads only the provider fields."""
    return Settings(
        database_url="unused-by-the-client",
        provider_base_url=XENDIT_BASE_URL,
        provider_secret_key=key,
        provider_timeout_seconds=TIMEOUT_SECONDS,
    )


def new_reference_id() -> str:
    """Unique per call: Xendit keeps every test-mode payout, run after run."""
    return f"{uuid.uuid4()}-1"


def payout_request(
    reference_id: str,
    description: str = "CONTOH INV-001",
    account_number: str = ORDINARY_ACCOUNT_NUMBER,
) -> CreatePayoutRequest:
    return CreatePayoutRequest(
        reference_id=reference_id,
        recipient=Recipient(
            business_name="CV Contoh Sinar Abadi",
            account_details=AccountDetails(
                account_holder_name=ORDINARY_HOLDER_NAME,
                account_number=account_number,
                routing_value_1=TEST_BANK_BIC,
            ),
            address=Address(city=EXAMPLE_CITY, street_line_1=EXAMPLE_STREET),
        ),
        payout_details=PayoutDetails(destination_amount=TEST_AMOUNT),
        description=description,
    )


def wait_until[T](read: Callable[[], T], is_done: Callable[[T], bool], seconds: float) -> T:
    """Call `read` every few seconds until `is_done` says so or time runs out; returns
    the last value read."""
    deadline = time.monotonic() + seconds
    value = read()
    while not is_done(value) and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        value = read()
    return value


def wait_for_final(client: XenditClient, payout_id: str) -> ProviderPayout:
    return wait_until(
        lambda: client.get_payout(payout_id),
        lambda payout: payout.status in FINAL_STATUSES,
        SETTLE_SECONDS,
    )
