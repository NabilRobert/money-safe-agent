"""Payout routes (docs/api.md, "Payouts"): the queue, one payout, and the decisions on
it. Each decision is a record created by POST; no route edits a status directly.

An approval queues the payout workflow after it commits. A retried approval with the
same Idempotency-Key queues it again, which is harmless: the workflow id is fixed per
payout, so DBOS runs it once. A review's retry verdict does the same under the review's
own workflow id (D35).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, status
from pydantic import BaseModel, Field

from app.api.dependencies import SessionDependency
from app.api.problems import ProblemError
from app.api.signed_in import CurrentUser
from app.payouts.approvals import approve, reject, resolve_flag
from app.payouts.dbos_client import enqueue_payout
from app.payouts.reviews import Verdict, review
from app.payouts.service import (
    DecisionView,
    PayoutSummary,
    PayoutView,
    ReviewView,
    list_decisions,
    list_payouts,
    read_payout,
)
from app.payouts.tables import PayoutStatus, ReviewVerdict
from app.payouts.trace import trace_context_of_payout
from app.payouts.workflow import review_workflow_id
from app.tracing import PAYOUT_ID, span_under

router = APIRouter(prefix="/v1/payouts", tags=["payouts"])

IdempotencyKey = Annotated[str | None, Header(max_length=200)]


class Approval(BaseModel):
    draft_version: int  # The version the approver reviewed; a newer draft is refused.


class Rejection(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class Resolution(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class Review(BaseModel):
    verdict: ReviewVerdict
    reason: str = Field(min_length=1, max_length=2000)  # What the provider showed.


@router.get("")
def get_queue(
    session: SessionDependency, _user: CurrentUser, status: PayoutStatus | None = None
) -> list[PayoutSummary]:
    return list_payouts(session, status)


@router.get("/{payout_id}")
def get_payout(payout_id: UUID, session: SessionDependency, _user: CurrentUser) -> PayoutView:
    payout = read_payout(session, payout_id)
    if payout is None:
        raise ProblemError(404, "Payout not found", f"No payout has id {payout_id}: check the id.")
    return payout


@router.post("/{payout_id}/approvals", status_code=status.HTTP_201_CREATED)
def create_approval(
    payout_id: UUID,
    body: Approval,
    session: SessionDependency,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
) -> DecisionView:
    traceparent = trace_context_of_payout(session, payout_id)
    with span_under("approve payout", traceparent, attributes={PAYOUT_ID: str(payout_id)}) as span:
        decision = approve(session, payout_id, user, idempotency_key, body.draft_version)
        session.commit()
        span.set_attribute("money_safe.decision", decision.decision)
        if decision.decision == "approved":
            # Queued from inside this span, so the workflow's spans hang off the approval.
            enqueue_payout(payout_id)
    return DecisionView.model_validate(decision, from_attributes=True)


@router.get("/{payout_id}/approvals")
def get_decisions(
    payout_id: UUID, session: SessionDependency, _user: CurrentUser
) -> list[DecisionView]:
    return list_decisions(session, payout_id)


@router.post("/{payout_id}/rejections", status_code=status.HTTP_201_CREATED)
def create_rejection(
    payout_id: UUID,
    body: Rejection,
    session: SessionDependency,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
) -> DecisionView:
    traceparent = trace_context_of_payout(session, payout_id)
    with span_under("reject payout", traceparent, attributes={PAYOUT_ID: str(payout_id)}):
        decision = reject(session, payout_id, user, body.reason, idempotency_key)
        session.commit()
    return DecisionView.model_validate(decision, from_attributes=True)


@router.post("/{payout_id}/flags/{flag_id}/resolutions", status_code=status.HTTP_201_CREATED)
def create_resolution(
    payout_id: UUID, flag_id: int, body: Resolution, session: SessionDependency, user: CurrentUser
) -> PayoutView:
    resolve_flag(session, payout_id, flag_id, user, body.note)
    session.commit()
    view = read_payout(session, payout_id)
    assert view is not None  # resolve_flag found it.
    return view


@router.post("/{payout_id}/reviews", status_code=status.HTTP_201_CREATED)
def create_review(
    payout_id: UUID,
    body: Review,
    session: SessionDependency,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
) -> ReviewView:
    traceparent = trace_context_of_payout(session, payout_id)
    with span_under("review payout", traceparent, attributes={PAYOUT_ID: str(payout_id)}) as span:
        row = review(session, payout_id, user, Verdict(body.verdict, body.reason), idempotency_key)
        session.commit()
        span.set_attribute("money_safe.review.verdict", row.verdict)
        if row.verdict == "retry":
            enqueue_payout(payout_id, workflow_id=review_workflow_id(payout_id, row.id))
    return ReviewView.model_validate(row, from_attributes=True)
