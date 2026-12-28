"""The HTTP app: thin routes in `app/api/routes/`, logic in each area's service module.

Every `/v1` route needs a signed-in user except `POST /v1/sessions`; the webhook checks
its callback token and the health checks are open (docs/api.md lists every route). The
approval screen, once built, is served at `/` after every route (app/api/screen.py).
"""

from fastapi import FastAPI

from app.api.problems import install_problem_handlers
from app.api.routes import (
    health,
    ledger,
    packs,
    payouts,
    reconciliation,
    sessions,
    suppliers,
    webhooks,
)
from app.api.screen import BUILT_SCREEN_DIR, screen_files

api = FastAPI(title="money-safe-agent")
install_problem_handlers(api)
for module in (health, sessions, packs, payouts, suppliers, ledger, reconciliation, webhooks):
    api.include_router(module.router)

# Mounted last: a mount at "/" would otherwise answer every path before the routes do.
screen = screen_files(BUILT_SCREEN_DIR)
if screen is not None:
    api.mount("/", screen, name="screen")
