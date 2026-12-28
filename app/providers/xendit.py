"""A small client for Xendit's v3 payouts API. The fake bank speaks the same API (D9).

Three calls: create a payout, read one by id, and find one by `reference_id`
through the transactions API (v3 has no lookup by reference). Errors are raised as
`httpx.HTTPStatusError`; the workflow step that calls this decides whether to retry.
"""

import httpx

from app.providers.xendit_schemas import (
    API_VERSION,
    CreatePayoutRequest,
    Payout,
    Transaction,
    TransactionList,
)
from app.settings import Settings


class XenditClient:
    def __init__(self, settings: Settings) -> None:
        # Basic auth with the secret key as the user name and no password, as Xendit asks.
        self._http = httpx.Client(
            base_url=settings.provider_base_url,
            auth=(settings.provider_secret_key, ""),
            headers={"api-version": API_VERSION},
            timeout=settings.provider_timeout_seconds,
        )

    def close(self) -> None:
        self._http.close()

    def create_payout(self, request: CreatePayoutRequest, idempotency_key: str) -> Payout:
        response = self._http.post(
            "/v3/payouts",
            json=request.model_dump(mode="json"),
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
        response = self._http.get("/transactions", params={"reference_id": reference_id})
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
