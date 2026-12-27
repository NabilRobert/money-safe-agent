"""The HTTP app: thin routes in `app/api/routes/`, logic in each area's service module.

Every `/v1` route needs a signed-in user except `POST /v1/sessions`; the webhook checks
its callback token and the health checks are open (docs/api.md lists every route).
"""

from fastapi import FastAPI

from app.api.problems import install_problem_handlers
from app.api.routes import health, ledger, packs, payouts, sessions, suppliers, webhooks

api = FastAPI(title="money-safe-agent")
install_problem_handlers(api)
for module in (health, sessions, packs, payouts, suppliers, ledger, webhooks):
    api.include_router(module.router)
