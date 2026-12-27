"""Who is calling: the bearer session token turned into a user, or a 401.

Every `/v1` route takes `CurrentUser`, except signing in itself. The token is the one
`POST /v1/sessions` returned; only its SHA-256 is stored (app/people/auth.py).
"""

from typing import Annotated

from fastapi import Depends, Header

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError
from app.people.auth import user_for_token
from app.people.tables import User

BEARER_PREFIX = "Bearer "


def bearer_token(authorization: Annotated[str | None, Header()] = None) -> str:
    if authorization is None or not authorization.startswith(BEARER_PREFIX):
        raise ProblemError(
            401, "Not signed in", "Send 'Authorization: Bearer <token>' from POST /v1/sessions."
        )
    return authorization.removeprefix(BEARER_PREFIX)


def current_user(session: SessionDependency, token: Annotated[str, Depends(bearer_token)]) -> User:
    user = user_for_token(session, token)
    if user is None:
        raise ProblemError(401, "Session expired", "Sign in again with POST /v1/sessions.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
BearerToken = Annotated[str, Depends(bearer_token)]
