"""A small client for Xendit's v3 payouts API. The fake bank speaks the same API (D9).

Four calls: create a payout, read one by id, find one by `reference_id` through the
transactions API (v3 has no lookup by reference), and list a period's transactions for
the nightly reconciliation. Errors are raised as
`httpx.HTTPStatusError`; the workflow step that calls this decides whether to retry.
"""

from datetime import datetime, timedelta
from typing import Final

import httpx
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

from app.providers.xendit_schemas import (
    API_VERSION,
    CreatePayoutRequest,
    Payout,
    Transaction,
    TransactionList,
    utc_query_time,
)
from app.settings import Settings

# Test mode refuses a larger page: "request/query/limit must be <= 50" (D33).
TRANSACTIONS_PAGE_SIZE: Final = 50
TRANSACTIONS_PATH: Final = "/transactions"
# The created[lte] filter is inclusive, so a period ending at midnight stops 1 ms before.
ONE_MILLISECOND: Final = timedelta(milliseconds=1)


class UnexpectedPageLinkError(ValueError):
    def __init__(self, href: str) -> None:
        super().__init__(
            f"Xendit's next-page link {href!r} isn't a {TRANSACTIONS_PATH} path: refusing to "
            "follow it, since the request would carry the secret key."
        )


class XenditClient:
    """One connection to the provider's API: Xendit, its test mode, or the fake bank."""

    def __init__(self, settings: Settings) -> None:
        # Basic auth with the secret key as the user name and no password, as Xendit asks.
        self._http = httpx.Client(
            base_url=settings.provider_base_url,
            auth=(settings.provider_secret_key, ""),
            headers={"api-version": API_VERSION},
            timeout=settings.provider_timeout_seconds,
        )
        # One HTTP client span per request, in the payout's trace (D13).
        HTTPXClientInstrumentor.instrument_client(self._http)

    def close(self) -> None:
        self._http.close()

    def create_payout(self, request: CreatePayoutRequest, idempotency_key: str) -> Payout:
        response = self._http.post(
            "/v3/payouts",
            # No nulls: a request without a trace sends no `metadata` at all.
            json=request.model_dump(mode="json", exclude_none=True),
            headers={"idempotency-key": idempotency_key},
        )
        response.raise_for_status()
        return Payout.model_validate_json(response.content)

    def get_payout(self, provider_payout_id: str) -> Payout:
        response = self._http.get(f"/v3/payouts/{provider_payout_id}")
        response.raise_for_status()
        return Payout.model_validate_json(response.content)

    def find_transaction(self, reference_id: str) -> Transaction | None:
        """The balance transaction for the payout sent with this reference; None if none was."""
        response = self._http.get(TRANSACTIONS_PATH, params={"reference_id": reference_id})
        response.raise_for_status()
        transactions = TransactionList.model_validate_json(response.content).data
        if not transactions:
            return None
        return transactions[0]

    def find_payout_id(self, reference_id: str) -> str | None:
        """The provider's id for the payout sent with this reference; None if none was."""
        transaction = self.find_transaction(reference_id)
        if transaction is None:
            return None
        return transaction.product_id

    def list_transactions(self, starts_at: datetime, ends_before: datetime) -> list[Transaction]:
        """Every transaction created in [starts_at, ends_before), across all pages."""
        response = self._http.get(
            TRANSACTIONS_PATH,
            params={
                "created[gte]": utc_query_time(starts_at),
                "created[lte]": utc_query_time(ends_before - ONE_MILLISECOND),
                "limit": TRANSACTIONS_PAGE_SIZE,
            },
        )
        # By id: a transaction repeated across pages would otherwise look like a payout
        # paid twice.
        transactions: dict[str, Transaction] = {}
        while True:
            response.raise_for_status()
            page = TransactionList.model_validate_json(response.content)
            for transaction in page.data:
                transactions[transaction.id] = transaction
            next_href = next_page_href(page)
            if not page.has_more or next_href is None:
                return list(transactions.values())
            # The link keeps the filters; it must stay on this API, which has the key.
            if not next_href.startswith(f"{TRANSACTIONS_PATH}?"):
                raise UnexpectedPageLinkError(next_href)
            response = self._http.get(next_href)


def next_page_href(page: TransactionList) -> str | None:
    """The page's link to the next page; None when it has none."""
    for link in page.links:
        if link.rel == "next":
            return link.href
    return None
