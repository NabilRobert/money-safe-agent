"""The HTTP app: thin routes in `app/api/routes/`, logic in each area's service module.

Every `/v1` route needs a signed-in user except `POST /v1/sessions`; the webhook checks
its callback token and the health checks are open (docs/api.md lists every route). The
approval screen, once built, is served at `/` after every route (app/api/screen.py).
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.problems import install_problem_handlers
from app.api.routes import (
    health,
    ledger,
    packs,
    payouts,
    reconciliation,
    recoveries,
    sessions,
    suppliers,
    webhooks,
)
from app.api.screen import BUILT_SCREEN_DIR, screen_files
from app.settings import get_settings
from app.tracing import API_SERVICE, install_tracing


@asynccontextmanager
async def start_tracing(_app: FastAPI) -> AsyncGenerator[None]:
    install_tracing(API_SERVICE, get_settings().otel_exporter_otlp_traces_endpoint)
    yield


# FastAPI's own request spans are off: each would be a trace of its own, health checks
# included. The routes that act on a payout make spans in its trace instead.
api = FastAPI(title="money-safe-agent", lifespan=start_tracing, telemetry={"tracing": False})
install_problem_handlers(api)
ROUTE_MODULES = (
    health,
    sessions,
    packs,
    payouts,
    suppliers,
    ledger,
    reconciliation,
    recoveries,
    webhooks,
)
for module in ROUTE_MODULES:
    api.include_router(module.router)

# Mounted last: a mount at "/" would otherwise answer every path before the routes do.
screen = screen_files(BUILT_SCREEN_DIR)
if screen is not None:
    api.mount("/", screen, name="screen")
