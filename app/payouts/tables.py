"""Payouts and their attempts (D22).

A payout is one amount owed to one supplier. Hand-entered payouts start approved. A
payout drafted from a pack starts drafted or flagged, carries its flags and the
checker's decision, and can't be approved while a flag is open (03, step 4).

Each time a payout is sent to the provider is an attempt, numbered from 1. The attempt's
`reference_id`, which is also its idempotency key, is `<payout id>-<attempt number>`,
computed by the database so no code path can send a different one. The migration adds two
partial unique indexes: one open attempt per payout, and at most one succeeded attempt per
payout.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# Every state in the payout state diagram (03). `app/payouts/states.py` lists the moves
# between them.
PayoutStatus = Literal[
    "drafted",
    "flagged",
    "rejected",
    "approved",
    "submitted",
    "in_flight",
    "succeeded",
    "failed",
    "reversed",
    "manual_review",
]

AttemptStatus = Literal["open", "succeeded", "failed", "reversed"]


class Payout(Base):
    __tablename__ = "payouts"
    __table_args__ = (
        CheckConstraint("amount > 0", name="positive_amount"),
        # Maker-checker (D19): the person who drafted a payout can't approve it.
        CheckConstraint("approved_by IS NULL OR approved_by <> drafted_by", name="maker_checker"),
        CheckConstraint(
            "status IN ('drafted', 'flagged', 'rejected', 'approved', 'submitted', "
            "'in_flight', 'succeeded', 'failed', 'reversed', 'manual_review')",
            name="known_status",
        ),
    )

    # A UUID, not a counter: after a demo reset a counter would restart and reuse
    # reference ids the provider has already seen.
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    supplier_name: Mapped[str] = mapped_column(Text)
    bank_bic: Mapped[str] = mapped_column(Text)
    account_number: Mapped[str] = mapped_column(Text)
    account_holder_name: Mapped[str] = mapped_column(Text)
    # The recipient's address, copied from the supplier with the bank details; the
    # provider asks for it on every payout.
    street_address: Mapped[str] = mapped_column(Text)
    city: Mapped[str] = mapped_column(Text)
    amount: Mapped[int] = mapped_column(BigInteger)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    drafted_by: Mapped[str] = mapped_column(Text)
    # None while the payout waits for a checker.
    approved_by: Mapped[str | None] = mapped_column(Text)
    # Why the payout is in manual_review; None when it never went there.
    review_reason: Mapped[str | None] = mapped_column(Text)
    # These five are None for a hand-entered payout, which has no pack or supplier record.
    supplier_id: Mapped[UUID | None] = mapped_column(ForeignKey("suppliers.id"))
    pack_id: Mapped[UUID | None] = mapped_column(ForeignKey("packs.id"), unique=True)
    invoice_number: Mapped[str | None] = mapped_column(Text)
    normalised_invoice_number: Mapped[str | None] = mapped_column(Text)
    # The total the invoice printed, before any credit note or withholding: what a re-sent
    # copy of the same invoice would print, for the duplicate check (D24).
    invoice_total: Mapped[int | None] = mapped_column(BigInteger)
    # PPh 23 the buyer keeps and deposits with the tax office; 0 for goods.
    withholding: Mapped[int] = mapped_column(BigInteger, server_default="0")
    # Goes up each time the draft changes, so an approval names the version it saw.
    draft_version: Mapped[int] = mapped_column(Integer, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PayoutAttempt(Base):
    __tablename__ = "payout_attempts"
    __table_args__ = (
        CheckConstraint("attempt_number >= 1", name="attempts_count_from_one"),
        CheckConstraint(
            "status IN ('open', 'succeeded', 'failed', 'reversed')", name="known_status"
        ),
        Index(
            "one_open_attempt_per_payout",
            "payout_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index(
            "one_succeeded_attempt_per_payout",
            "payout_id",
            unique=True,
            postgresql_where=text("status = 'succeeded'"),
        ),
    )

    payout_id: Mapped[UUID] = mapped_column(ForeignKey("payouts.id"), primary_key=True)
    attempt_number: Mapped[int] = mapped_column(primary_key=True)
    reference_id: Mapped[str] = mapped_column(
        Text,
        Computed("payout_id::text || '-' || attempt_number::text", persisted=True),
        unique=True,
    )
    status: Mapped[str] = mapped_column(Text)
    # None until the provider has accepted this attempt and given it an id.
    provider_payout_id: Mapped[str | None] = mapped_column(Text)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # None while the attempt is open.
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PayoutFlag(Base):
    """A check that failed on a draft. Its reason is a fixed sentence written by the check,
    never by the model; a person must resolve it before the payout can be approved."""

    __tablename__ = "payout_flags"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    payout_id: Mapped[UUID] = mapped_column(ForeignKey("payouts.id"), index=True)
    code: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    raised_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # The three below are None while the flag is open.
    resolved_by: Mapped[str | None] = mapped_column(ForeignKey("users.username"))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PayoutDecision(Base):
    """A checker's approval or rejection: the record the API creates instead of a status
    edit (docs/api.md). The idempotency key makes a repeated request return the first."""

    __tablename__ = "payout_decisions"
    __table_args__ = (
        CheckConstraint("decision IN ('approved', 'rejected')", name="known_decision"),
        CheckConstraint("decision = 'approved' OR reason IS NOT NULL", name="rejection_has_reason"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    payout_id: Mapped[UUID] = mapped_column(ForeignKey("payouts.id"), index=True)
    decision: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(ForeignKey("users.username"))
    # Required for a rejection; optional for an approval.
    reason: Mapped[str | None] = mapped_column(Text)
    draft_version: Mapped[int] = mapped_column(Integer)
    # None when the client sent no Idempotency-Key header.
    idempotency_key: Mapped[str | None] = mapped_column(Text, unique=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# A person's verdict on a payout in manual_review (D35), after checking it at the
# provider: the open attempt succeeded, failed, or failed and should be sent again.
ReviewVerdict = Literal["succeeded", "failed", "retry"]


class PayoutReview(Base):
    """A person's verdict that took a payout out of manual_review, with who and why. One
    per manual_review visit: a payout reviewed, retried and stuck again gets a second."""

    __tablename__ = "payout_reviews"
    __table_args__ = (
        CheckConstraint("verdict IN ('succeeded', 'failed', 'retry')", name="known_verdict"),
        CheckConstraint("length(reason) > 0", name="has_reason"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    payout_id: Mapped[UUID] = mapped_column(ForeignKey("payouts.id"), index=True)
    # The attempt that was open in manual_review, which the verdict closes.
    attempt_number: Mapped[int] = mapped_column(Integer)
    verdict: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(ForeignKey("users.username"))
    # None when the client sent no Idempotency-Key header.
    idempotency_key: Mapped[str | None] = mapped_column(Text, unique=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
