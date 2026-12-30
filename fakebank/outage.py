"""A provider outage, on demand: for a while, the fake bank answers every API request with
503 Service Unavailable, as Xendit does when it is down.

A test or a demo starts one through `PUT /control/outage` (internal only, like the
account scenarios). It covers every API path, so the lookup by reference, the send and the
status check all fail together, which is what a real outage does to the payout workflow.
"""

import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.providers.xendit_schemas import ProviderError

UNAVAILABLE_MESSAGE = "The service is temporarily unavailable. Please try again later."
CONTROL_PATH_PREFIX = "/control/"


class OutageSetup(BaseModel):
    """How long the outage lasts, from now. 0 ends one early."""

    seconds: float = Field(ge=0)


class Outage:
    """When the current outage ends, on the monotonic clock; in the past when there is none."""

    def __init__(self) -> None:
        self.ends_at = 0.0

    def start(self, seconds: float) -> None:
        self.ends_at = time.monotonic() + seconds

    def is_on(self) -> bool:
        return time.monotonic() < self.ends_at


def add_outage(fakebank: FastAPI) -> None:
    """The control route, and a middleware that refuses API calls while an outage is on."""
    outage = Outage()

    @fakebank.put("/control/outage", status_code=204)
    def set_outage(setup: OutageSetup) -> None:
        """Internal only: answer 503 to every API request for this many seconds."""
        outage.start(setup.seconds)

    @fakebank.middleware("http")
    async def refuse_during_outage(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        is_control = request.url.path.startswith(CONTROL_PATH_PREFIX)
        if outage.is_on() and not is_control:
            body = ProviderError(error_code="SERVER_ERROR", message=UNAVAILABLE_MESSAGE)
            return JSONResponse(status_code=503, content=body.model_dump())
        return await call_next(request)
