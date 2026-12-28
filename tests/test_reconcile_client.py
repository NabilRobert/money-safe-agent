"""The client's period listing: it follows Xendit's next-page links to the end, and
never follows one off the provider's own API, since each request carries the key."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI

from app.providers.xendit import TRANSACTIONS_PAGE_SIZE, UnexpectedPageLinkError, XenditClient
from app.settings import Settings
from fakebank.app import FakeBankSettings, create_app
from tests.servers import serve_in_thread
from tests.support import new_account_number, payout_body

MORE_THAN_A_PAGE = TRANSACTIONS_PAGE_SIZE + 3


def client_for(base_url: str) -> XenditClient:
    return XenditClient(
        Settings(
            database_url="unused-by-the-client",
            provider_base_url=base_url,
            provider_secret_key="xnd_development_test_only",
        )
    )


def test_period_longer_than_a_page_is_read_to_the_end() -> None:
    starts_at = datetime.now(UTC) - timedelta(seconds=1)
    with serve_in_thread(create_app(FakeBankSettings())) as url:
        for number in range(MORE_THAN_A_PAGE):
            reference_id = f"{starts_at.timestamp()}-{number}"
            body = payout_body(reference_id, account_number=new_account_number())
            httpx.post(f"{url}/v3/payouts", json=body).raise_for_status()
        client = client_for(url)
        found = client.list_transactions(starts_at, datetime.now(UTC) + timedelta(seconds=1))
        client.close()
    assert len({transaction.id for transaction in found}) == MORE_THAN_A_PAGE


def test_next_page_link_to_another_host_is_refused() -> None:
    elsewhere = FastAPI()

    @elsewhere.get("/transactions")
    def first_page() -> dict[str, object]:
        link = {"href": "https://elsewhere.example/steal?after_id=1", "rel": "next"}
        return {"has_more": True, "data": [], "links": [link]}

    with serve_in_thread(elsewhere) as url:
        client = client_for(url)
        with pytest.raises(UnexpectedPageLinkError):
            client.list_transactions(datetime.now(UTC) - timedelta(days=1), datetime.now(UTC))
        client.close()


def test_transaction_repeated_on_the_next_page_is_listed_once() -> None:
    repeating = FastAPI()
    transaction = {
        "id": "txn_1",
        "type": "DISBURSEMENT",
        "product_id": "po-1",
        "reference_id": "ref-1",
        "status": "SUCCESSFUL",
        "cashflow": "MONEY_OUT",
        "amount": 25_000,
        "net_amount": 27_775,
        "fee": {"xendit_fee": 2_500, "value_added_tax": 275, "status": "COMPLETED"},
        "created": "2026-12-27T19:50:30Z",
        "updated": "2026-12-27T19:51:49Z",
    }

    @repeating.get("/transactions")
    def page(after_id: str | None = None) -> dict[str, object]:
        if after_id is None:
            link = {"href": "/transactions?after_id=txn_1", "rel": "next"}
            return {"has_more": True, "data": [transaction], "links": [link]}
        return {"has_more": False, "data": [transaction], "links": []}

    with serve_in_thread(repeating) as url:
        client = client_for(url)
        found = client.list_transactions(datetime.now(UTC) - timedelta(days=1), datetime.now(UTC))
        client.close()
    assert [listed.id for listed in found] == ["txn_1"]
