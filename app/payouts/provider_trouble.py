"""What a payout workflow's provider step returns when the provider didn't answer (D34).

The steps return this instead of raising, so the workflow, not DBOS's step retries,
decides what happens next:
- the provider is down or busy (a network error, a 5xx, a 429): wait, then ask again,
  for as long as a payout may wait for its result (`PAYOUT_MAX_WAIT_SECONDS`);
- the provider refused the request (any other 4xx): no wait will change that, so the
  payout goes to manual_review at once.

Raising would end the workflow in DBOS's ERROR status once its retries ran out, and DBOS
doesn't resume an errored workflow. Returning a value also keeps the httpx error out of
DBOS's checkpoint: an `HTTPStatusError` doesn't survive pickling, so a recorded one
can't be raised again when the workflow replays.
"""

from dataclasses import dataclass
from typing import Final

import httpx

TOO_MANY_REQUESTS: Final = 429
FIRST_SERVER_ERROR: Final = 500


@dataclass(frozen=True)
class ProviderTrouble:
    """Why the provider gave no answer. The reason holds no URL or key, only what failed."""

    reason: str
    is_transient: bool  # True: down or busy, so ask again later. False: it refused.


def trouble_of(error: httpx.HTTPError) -> ProviderTrouble:
    """What an httpx error means for the payout: worth waiting out, or a refusal."""
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        is_transient = code == TOO_MANY_REQUESTS or code >= FIRST_SERVER_ERROR
        return ProviderTrouble(f"the provider answered HTTP {code}", is_transient)
    # Everything else is the request not getting an answer: connect, read, timeout.
    return ProviderTrouble(f"the provider couldn't be reached ({type(error).__name__})", True)
