"""Payouts and their attempts (D22).

A payout is one approved amount owed to one supplier. Each time it is sent to the
provider is an attempt, numbered from 1. The attempt's `reference_id`, which is also its
idempotency key, is `<payout id>-<attempt number>`, computed by the database so no code
path can send a different one. The migration adds two partial unique indexes: one open
attempt per payout, and at most one succeeded attempt per payout.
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
    Index,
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
    amount: Mapped[int] = mapped_column(BigInteger)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    drafted_by: Mapped[str] = mapped_column(Text)
    # None while the payout waits for a checker.
    approved_by: Mapped[str | None] = mapped_column(Text)
    # Why the payout is in manual_review; None when it never went there.
    review_reason: Mapped[str | None] = mapped_column(Text)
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
