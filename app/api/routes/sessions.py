"""Signing in and out, and who is signed in (docs/api.md, "Housekeeping")."""

from datetime import datetime

from fastapi import APIRouter, status
from pydantic import BaseModel

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError
from app.api.signed_in import BearerToken, CurrentUser
from app.people.auth import sign_in, sign_out

router = APIRouter(prefix="/v1", tags=["sessions"])


class SignIn(BaseModel):
    username: str
    password: str


class SignedIn(BaseModel):
    token: str  # Shown once; send it as "Authorization: Bearer <token>".
    expires_at: datetime


class Me(BaseModel):
    username: str
    display_name: str
    role: str


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_session(body: SignIn, session: SessionDependency) -> SignedIn:
    signed_in = sign_in(session, body.username, body.password)
    if signed_in is None:
        raise ProblemError(401, "Wrong name or password", "Check both and try again.")
    session.commit()
    token, expires_at = signed_in
    return SignedIn(token=token, expires_at=expires_at)


@router.delete("/sessions/current", status_code=status.HTTP_204_NO_CONTENT)
def end_session(session: SessionDependency, token: BearerToken) -> None:
    sign_out(session, token)
    session.commit()


@router.get("/me")
def me(user: CurrentUser) -> Me:
    return Me(username=user.username, display_name=user.display_name, role=user.role)
