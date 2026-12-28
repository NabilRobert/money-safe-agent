"""Xendit v3 payout shapes, as far as this project uses them.

Both sides import these: the client (`app/providers/xendit.py`), the webhook intake
(`app/providers/webhooks.py`) and the fake bank (`fakebank/`), so they can't drift apart.
Read from Xendit's API reference on 2026-12-26: `POST /v3/payouts` and
`GET /v3/payouts/{id}` with `api-version: 2025-09-01`, `GET /transactions`, and the v3
payout webhook. Fields this project doesn't use are left out; Pydantic ignores
extra fields, so real responses still parse.

`tests/test_xendit_test_mode.py` checks these against test mode (slice 6, D32): SWIFT as
the bank's routing type for a domestic bank (open question 1), the `relationship` and
`address` values, whether `destination_amount` counts whole rupiah, and whether a v3
payout's transaction carries the payout's `reference_id` (open question 9).
"""

from typing import Literal

from pydantic import BaseModel, Field

API_VERSION = "2025-09-01"

# The spec's PayoutStatus enum plus COMPLIANCE_REJECTED, which the lifecycle page lists
# and the spec doesn't. Responses carry the status as a plain string, so a value Xendit
# adds later still parses; `app/payouts/outcomes.py` sends any unknown one to
# manual_review.
ProviderStatus = Literal[
    "ACCEPTED",
    "PENDING_COMPLIANCE_ASSESSMENT",
    "COMPLIANCE_REJECTED",
    "REJECTED",
    "ROUTING",
    "REQUESTED",
    "READY",
    "LOCKED",
    "EXPIRED",
    "FAILED",
    "SUCCEEDED",
    "CANCELLED",
    "REVERSED",
]

FailureCode = Literal[
    "INSUFFICIENT_BALANCE",
    "INVALID_DESTINATION",
    "DESTINATION_MAXIMUM_LIMIT",
    "ACCOUNT_NAME_MISMATCH",
    "REJECTED_BY_CHANNEL",
    "TEMPORARY_TRANSFER_ERROR",
    "TRANSFER_ERROR",
    "SLS_SENDER",
    "SLS_RECIPIENT",
]


class AccountDetails(BaseModel):
    currency: Literal["IDR"] = "IDR"
    account_country: Literal["ID"] = "ID"
    account_holder_name: str = Field(max_length=255)
    account_number: str
    # Xendit's routing types are SWIFT, IBAN, SORT_CODE and others; a domestic bank is
    # named by its BIC. There is no "SWIFT_BIC", which an earlier version of this file sent.
    routing_type_1: Literal["SWIFT"] = "SWIFT"
    routing_value_1: str


class Address(BaseModel):
    # The schema marks no field required, but test mode refuses a payout without a city
    # and a first street line (D32).
    country: Literal["ID"] = "ID"
    city: str = Field(min_length=1, max_length=255)
    street_line_1: str = Field(min_length=1, max_length=255)


class Recipient(BaseModel):
    type: Literal["BUSINESS"] = "BUSINESS"
    relationship: str = "SUPPLIER"
    business_name: str
    account_details: AccountDetails
    address: Address


class PayoutDetails(BaseModel):
    source_currency: Literal["IDR"] = "IDR"
    destination_currency: Literal["IDR"] = "IDR"
    # Whole rupiah: IDR's minor unit is zero digits in practice.
    destination_amount: int = Field(gt=0)


class CreatePayoutRequest(BaseModel):
    reference_id: str = Field(max_length=255)
    recipient: Recipient
    payout_details: PayoutDetails
    source_of_fund: Literal["BUSINESS_REVENUE"] = "BUSINESS_REVENUE"
    purpose_code: str = "OTHER"
    description: str = Field(max_length=100)


class Payout(BaseModel):
    payout_id: str  # "po-" followed by a UUID.
    reference_id: str
    # Known values are ProviderStatus and FailureCode; these stay `str` so an unknown value
    # reaches the code that sends it to manual_review instead of failing to parse.
    status: str
    destination_currency: Literal["IDR"]
    destination_amount: int
    failure_code: str | None = None  # None unless the payout failed.
    created: str  # ISO 8601, UTC.
    updated: str


class ProviderError(BaseModel):
    error_code: str
    message: str


class Transaction(BaseModel):
    id: str  # "txn_" followed by a UUID.
    product_id: str
    reference_id: str
    # The docs list PENDING, SUCCESS, FAILED, VOIDED and REVERSED, but test mode reports a
    # settled payout as SUCCESSFUL (D32). A plain string, so a value the docs don't list
    # can't stop the submit step's lookup from parsing.
    status: str
    amount: int


class TransactionList(BaseModel):
    has_more: bool
    data: list[Transaction]


WebhookEventName = Literal[
    "v3_payout.succeeded",
    "v3_payout.failed",
    "v3_payout.reversed",
    "v3_payout.rejected",
    "v3_payout.pending_compliance",
]


class PayoutWebhookEvent(BaseModel):
    """What Xendit POSTs to our webhook, with an `x-callback-token` header.

    `event` is one of WebhookEventName today, kept as `str` so a new event name is still
    stored instead of being refused (Xendit would retry it for a day, then drop it).
    """

    event: str
    business_id: str
    created: str  # ISO 8601, UTC.
    data: Payout
