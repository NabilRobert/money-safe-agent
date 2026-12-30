"""The fake bank: a stand-in payout provider that speaks Xendit's v3 API (D9), and fails
the way the real one does.

Every payout is ACCEPTED, then moves through REQUESTED to its final status once
`FAKEBANK_SETTLE_AFTER_SECONDS` have passed (longer for an RTGS payout that waits for
the next business day). If `FAKEBANK_CALLBACK_URL` is set, it POSTs Xendit's webhooks
there. Idempotency behaves as Xendit documents it: the same key with the same body
returns the first payout, and the same key with a different body is refused with 409
DUPLICATE_ERROR.

What goes wrong is chosen per destination account through `PUT /control/accounts/...`
(`scenarios.py`), and a whole-bank outage through `PUT /control/outage` (`outage.py`).
Those routes are for tests and demos on the compose network only: the fake bank is never
published or proxied (docs/api.md).

State lives in memory, so restarting the fake bank forgets every payout.

    uvicorn fakebank.app:app --port 8100
"""

import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Annotated, Final
from urllib.parse import urlencode

from fastapi import FastAPI, Header, Query
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.providers.xendit_schemas import (
    CreatePayoutRequest,
    PageLink,
    Payout,
    ProviderError,
    Transaction,
    TransactionList,
    utc_query_time,
)
from fakebank.outage import add_outage
from fakebank.scenarios import AccountSetup, ScenarioBook
from fakebank.store import PayoutStore
from fakebank.timeline import Timings, plan_payout, waits_for_next_business_day
from fakebank.webhooks import WebhookSender

DUPLICATE_KEY_MESSAGE = (
    "A payout with this idempotency key already exists. If you meant to execute a "
    "different request, please use another idempotency key."
)
SERVER_ERROR_MESSAGE = "An unexpected error occurred. Our team has been notified."
REFUSED_MESSAGE = "Inputs are failing validation. The errors field contains details."
# Xendit's list returns 10 by default and refuses more than 50 (D33).
DEFAULT_PAGE_SIZE: Final = 10
MAX_PAGE_SIZE: Final = 50


class FakeBankSettings(BaseSettings):
    """How the fake bank behaves, from FAKEBANK_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="FAKEBANK_")

    # BI-FAST takes about 15 minutes in real life (02, §4); a demo shouldn't wait that long.
    settle_after_seconds: float = 2.0
    # An RTGS payout after the 14:00 WIB cut-off or on a holiday waits for the next
    # business day; this is that wait, compressed.
    queued_settle_seconds: float = 30.0
    # WIB dates on which RTGS doesn't run, as JSON: ["2026-12-25"]. Weekends never run.
    holidays: list[date] = []
    reverse_after_seconds: float = 2.0
    late_webhook_seconds: float = 10.0
    # How long a "timeout_after_accept" reply hangs: longer than the client's timeout
    # (PROVIDER_TIMEOUT_SECONDS, 30 by default).
    accept_timeout_seconds: float = 35.0
    # Where to send webhooks, with which x-callback-token. Empty URL: no webhooks.
    callback_url: str = ""
    callback_token: str = ""


def request_query(
    created_from: datetime | None, created_to: datetime | None, limit: int
) -> dict[str, str]:
    """The filters a next-page link repeats, as Xendit's links do."""
    query = {"limit": str(limit)}
    if created_from is not None:
        query["created[gte]"] = utc_query_time(created_from)
    if created_to is not None:
        query["created[lte]"] = utc_query_time(created_to)
    return query


def page_of(
    found: list[Transaction], limit: int, after_id: str | None, query: dict[str, str]
) -> TransactionList:
    """One page of `found`, starting after the transaction `after_id`."""
    start = 0
    if after_id is not None:
        ids = [transaction.id for transaction in found]
        # An id the list doesn't hold gives an empty page rather than an error.
        start = len(found)
        if after_id in ids:
            start = ids.index(after_id) + 1
    page = found[start : start + limit]
    has_more = start + limit < len(found)
    links: list[PageLink] = []
    if has_more:
        href = "/transactions?" + urlencode({"after_id": page[-1].id, **query})
        links.append(PageLink(href=href, rel="next"))
    return TransactionList(has_more=has_more, data=page, links=links)


def utc_now() -> datetime:
    return datetime.now(UTC)


def error_response(status_code: int, error_code: str, message: str) -> JSONResponse:
    body = ProviderError(error_code=error_code, message=message)
    return JSONResponse(status_code=status_code, content=body.model_dump())


def timings_for(request: CreatePayoutRequest, now: datetime, settings: FakeBankSettings) -> Timings:
    """How long this payout takes, longer when RTGS must wait for the next business day."""
    amount = request.payout_details.destination_amount
    is_queued = waits_for_next_business_day(amount, now, set(settings.holidays))
    settle = settings.queued_settle_seconds if is_queued else settings.settle_after_seconds
    return Timings(
        settle_after_seconds=settle,
        reverse_after_seconds=settings.reverse_after_seconds,
        late_webhook_seconds=settings.late_webhook_seconds,
    )


def add_transaction_list(app: FastAPI, store: PayoutStore) -> None:
    """`GET /transactions`, the list the submit step and the reconciliation read."""

    @app.get("/transactions")
    def list_transactions(
        reference_id: Annotated[str | None, Query(min_length=1)] = None,
        created_from: Annotated[AwareDatetime | None, Query(alias="created[gte]")] = None,
        created_to: Annotated[AwareDatetime | None, Query(alias="created[lte]")] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
        after_id: str | None = None,
    ) -> TransactionList:
        """Xendit's list: by reference, or by creation time, newest first, in pages."""
        if reference_id is not None:
            return TransactionList(has_more=False, data=store.transactions_for(reference_id))
        found = store.transactions_created(created_from, created_to)
        return page_of(found, limit, after_id, request_query(created_from, created_to, limit))


def create_app(settings: FakeBankSettings, clock: Callable[[], datetime] = utc_now) -> FastAPI:
    """The fake bank. `clock` is replaceable so tests can send a payout at 15:00 WIB."""
    # Untraced, like the real bank: its spans would only appear in the tests, which run
    # it in the same process as the app.
    fakebank = FastAPI(title="fake bank (Xendit v3 shapes)", telemetry={"tracing": False})
    book = ScenarioBook()
    on_accept = None
    if settings.callback_url:
        on_accept = WebhookSender(settings.callback_url, settings.callback_token).schedule
    store = PayoutStore(on_accept)

    @fakebank.post("/v3/payouts", response_model=Payout)
    def create_payout(
        request: CreatePayoutRequest,
        idempotency_key: Annotated[str | None, Header(max_length=100)] = None,
    ) -> Payout | JSONResponse:
        scenario = book.scenario_for(request)
        fault = book.take_accept_fault(request.reference_id, scenario)
        if fault == "server_error":
            return error_response(500, "SERVER_ERROR", SERVER_ERROR_MESSAGE)
        if fault == "refused":
            return error_response(400, "API_VALIDATION_ERROR", REFUSED_MESSAGE)
        plan = plan_payout(scenario, timings_for(request, clock(), settings))
        payout = store.create(request, idempotency_key, plan)
        if payout is None:
            return error_response(409, "DUPLICATE_ERROR", DUPLICATE_KEY_MESSAGE)
        if fault == "timeout_after_accept":
            time.sleep(settings.accept_timeout_seconds)
        return payout

    @fakebank.get("/v3/payouts/{payout_id}", response_model=Payout)
    def get_payout(payout_id: str) -> Payout | JSONResponse:
        payout = store.get(payout_id)
        if payout is None:
            return error_response(404, "DATA_NOT_FOUND", "Payout not found")
        return payout

    add_transaction_list(fakebank, store)

    @fakebank.put("/control/accounts/{account_number}", status_code=204)
    def set_up_account(account_number: str, setup: AccountSetup) -> None:
        """Internal only: how payouts to this account behave from now on."""
        book.set_account(account_number, setup)

    add_outage(fakebank)
    return fakebank


app = create_app(FakeBankSettings())
