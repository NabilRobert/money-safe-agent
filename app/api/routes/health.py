"""Housekeeping: is the process up (`/healthz`), and can it reach the database (`/readyz`)."""

from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError

router = APIRouter(tags=["housekeeping"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
def readyz(session: SessionDependency) -> dict[str, str]:
    try:
        session.execute(text("SELECT 1"))
    except OperationalError as error:
        raise ProblemError(
            503, "Database unreachable", "The API can't reach Postgres: check the db service."
        ) from error
    return {"status": "ready"}
