"""Errors as `application/problem+json` (RFC 9457), each saying what happened and what to do.

Routes raise `ProblemError` and services raise `Refusal`; the handlers installed by
`install_problem_handlers` turn them, and FastAPI's own validation errors, into problem
responses.
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.refusal import Refusal

PROBLEM_MEDIA_TYPE = "application/problem+json"


class Problem(BaseModel):
    """The body of a problem response (RFC 9457)."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str


class ProblemError(Exception):
    """Raised by a route to answer with a problem response."""

    def __init__(self, status: int, title: str, detail: str) -> None:
        super().__init__(detail)
        self.problem = Problem(status=status, title=title, detail=detail)


def problem_response(problem: Problem) -> JSONResponse:
    return JSONResponse(
        status_code=problem.status, content=problem.model_dump(), media_type=PROBLEM_MEDIA_TYPE
    )


async def handle_problem(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ProblemError)  # Registered for ProblemError only.
    return problem_response(error.problem)


async def handle_refusal(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, Refusal)  # Registered for Refusal only.
    return problem_response(Problem(status=error.status, title=error.title, detail=error.detail))


async def handle_validation(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)  # Registered for it only.
    # Each error's location, such as "body.draft_version".
    paths = [".".join(str(part) for part in item["loc"]) for item in error.errors()]
    fields = ", ".join(paths)
    return problem_response(
        Problem(
            status=422,
            title="Invalid request",
            detail=f"These fields are missing or invalid: {fields}. Fix them and send again.",
        )
    )


def install_problem_handlers(api: FastAPI) -> None:
    api.add_exception_handler(ProblemError, handle_problem)
    api.add_exception_handler(Refusal, handle_refusal)
    api.add_exception_handler(RequestValidationError, handle_validation)
