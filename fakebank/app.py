"""The fake bank: a stand-in payout provider that speaks Xendit's v3 API (D9).

Slice 1 builds the happy path only: every payout is ACCEPTED, then reports SUCCEEDED
once `FAKEBANK_SETTLE_AFTER_SECONDS` have passed. If `FAKEBANK_CALLBACK_URL` is set, it
also POSTs a `v3_payout.succeeded` webhook there at that moment. Idempotency behaves as Xendit
documents it: the same key with the same body returns the first payout, and the same
key with a different body is refused with 409 DUPLICATE_ERROR. The failure modes
(timeouts, 500s, late or duplicate webhooks, reversals) are slice 2.

State lives in memory, so restarting the fake bank forgets every payout.

    uvicorn fakebank.app:app --port 8100
"""

from typing import Annotated

from fastapi import FastAPI, Header, Query
from fastapi.responses import JSONResponse
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.providers.xendit_schemas import (
    CreatePayoutRequest,
    Payout,
    ProviderError,
    TransactionList,
)
from fakebank.store import PayoutStore
from fakebank.webhooks import WebhookSender

DUPLICATE_KEY_MESSAGE = (
    "A payout with this idempotency key already exists. If you meant to execute a "
    "different request, please use another idempotency key."
)


class FakeBankSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FAKEBANK_")

    # BI-FAST takes about 15 minutes in real life (02, §4); a demo shouldn't wait that long.
    settle_after_seconds: float = 2.0
    # Where to send webhooks, with which x-callback-token. Empty URL: no webhooks.
    callback_url: str = ""
    callback_token: str = ""


def error_response(status_code: int, error_code: str, message: str) -> JSONResponse:
    body = ProviderError(error_code=error_code, message=message)
    return JSONResponse(status_code=status_code, content=body.model_dump())


def create_app(settings: FakeBankSettings) -> FastAPI:
    fakebank = FastAPI(title="fake bank (Xendit v3 shapes)")
    on_accept = None
    if settings.callback_url:
        sender = WebhookSender(
            settings.callback_url, settings.callback_token, settings.settle_after_seconds
        )
        on_accept = sender.schedule_success
    store = PayoutStore(settings.settle_after_seconds, on_accept)

    @fakebank.post("/v3/payouts", response_model=Payout)
    def create_payout(
        request: CreatePayoutRequest,
        idempotency_key: Annotated[str | None, Header(max_length=100)] = None,
    ) -> Payout | JSONResponse:
        payout = store.create(request, idempotency_key)
        if payout is None:
            return error_response(409, "DUPLICATE_ERROR", DUPLICATE_KEY_MESSAGE)
        return payout

    @fakebank.get("/v3/payouts/{payout_id}", response_model=Payout)
    def get_payout(payout_id: str) -> Payout | JSONResponse:
        payout = store.get(payout_id)
        if payout is None:
            return error_response(404, "DATA_NOT_FOUND", "Payout not found")
        return payout

    @fakebank.get("/transactions")
    def list_transactions(reference_id: Annotated[str, Query(min_length=1)]) -> TransactionList:
        return TransactionList(has_more=False, data=store.transactions_for(reference_id))

    return fakebank


app = create_app(FakeBankSettings())
