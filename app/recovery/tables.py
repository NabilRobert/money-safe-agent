"""Money the provider paid beyond what was owed, and its return (D39). Rows are only
ever added: a recovery when the money is booked as owed back, a repayment when it comes in.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Recovery(Base):
    __tablename__ = "recoveries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["payout_id", "attempt_number"],
            ["payout_attempts.payout_id", "payout_attempts.attempt_number"],
        ),
        # The ledger posts an event once per attempt, so an attempt has one recovery.
        UniqueConstraint("payout_id", "attempt_number", name="one_recovery_per_attempt"),
        CheckConstraint("amount > 0", name="positive_amount"),
        CheckConstraint("length(reason) > 0", name="has_reason"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    payout_id: Mapped[UUID]
    attempt_number: Mapped[int] = mapped_column(Integer)
    # The reconciliation finding that showed the money, and so the amount.
    mismatch_id: Mapped[int] = mapped_column(ForeignKey("reconciliation_mismatches.id"))
    amount: Mapped[int] = mapped_column(BigInteger)  # Whole rupiah.
    reason: Mapped[str] = mapped_column(Text)
    opened_by: Mapped[str] = mapped_column(ForeignKey("users.username"))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RecoveryRepayment(Base):
    """The supplier's money back, in full: one per recovery."""

    __tablename__ = "recovery_repayments"
    __table_args__ = (CheckConstraint("length(note) > 0", name="has_note"),)

    recovery_id: Mapped[int] = mapped_column(ForeignKey("recoveries.id"), primary_key=True)
    note: Mapped[str] = mapped_column(Text)  # Where the money was seen, e.g. a bank line.
    received_by: Mapped[str] = mapped_column(ForeignKey("users.username"))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
