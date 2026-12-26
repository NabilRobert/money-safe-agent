"""The HTTP app: thin routes in `app/api/routes/`, logic in each area's service module.

Slice 1 serves the read routes, the provider webhook and the health checks. Payouts are
still entered with the CLI: write routes need sign-in, which comes with slice 4
(docs/api.md lists every route and the slice that brings it).
"""

from fastapi import FastAPI

from app.api.problems import install_problem_handlers
from app.api.routes import health, ledger, payouts, webhooks

api = FastAPI(title="money-safe-agent")
install_problem_handlers(api)
for module in (health, payouts, ledger, webhooks):
    api.include_router(module.router)
