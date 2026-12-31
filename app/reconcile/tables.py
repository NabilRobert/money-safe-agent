"""What each reconciliation run found: one row per run, one row per mismatch (D33).

A run is never edited after it ends and a re-run of the same period is a new run, so
the history shows when a mismatch first appeared and when it went away.
"""

from datetime import datetime
from typing import Final, Literal, get_args
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Identity, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# The mismatch classes of 02, §7 that this app can see, with what each one means:
MismatchKind = Literal[
    # The provider paid one payout more than once.
    "duplicate_payout",
    # The provider moved money out under a reference this app never sent.
    "not_in_books",
    # The books say paid, and the provider has no record of the reference.
    "missing_at_provider",
    # The provider's amount isn't the payout's amount.
    "amount_difference",
    # The provider charged a fee other than the agreed tariff.
    "fee_difference",
    # The provider has a final status that the books haven't caught up with yet.
    "late_status",
    # The books say paid; the provider says it failed.
    "booked_paid_but_failed",
    # The provider paid; the books say it failed and the supplier is still owed.
    "paid_but_booked_failed",
    # The provider reversed a payout the books still show as paid.
    "reversal_not_booked",
    # Any other disagreement between the two statuses.
    "status_mismatch",
    # The provider reported a status this app doesn't know.
    "unknown_provider_status",
]
MISMATCH_KINDS: Final[tuple[str, ...]] = get_args(MismatchKind)


class ReconciliationRun(Base):
    __tablename__ = "reconciliation_runs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # The period checked: transactions the provider created from starts_at up to, but
    # not including, ends_before. The nightly run checks one WIB day.
    period_starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_ends_before: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    provider_transactions: Mapped[int]  # How many the provider's report listed.
    # The balance check, whole rupiah: what the provider took out of our balance for the
    # period's payouts, and what the books show for the same payouts.
    provider_money_out: Mapped[int] = mapped_column(BigInteger)
    books_money_out: Mapped[int] = mapped_column(BigInteger)
    fees_booked: Mapped[int]  # Fee entries this run posted.
    finished_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReconciliationMismatch(Base):
    __tablename__ = "reconciliation_mismatches"
    __table_args__ = (
        CheckConstraint(
            "kind IN (" + ", ".join(f"'{kind}'" for kind in MISMATCH_KINDS) + ")",
            name="known_mismatch_kind",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("reconciliation_runs.id"), index=True)
    kind: Mapped[str] = mapped_column(Text)
    reference_id: Mapped[str] = mapped_column(Text)
    # None when the reference is none of ours.
    payout_id: Mapped[UUID | None] = mapped_column(ForeignKey("payouts.id"))
    # None when the provider has no transaction for the reference.
    provider_transaction_id: Mapped[str | None] = mapped_column(Text)
    # A fixed sentence written by the matching code, with both sides' values.
    detail: Mapped[str] = mapped_column(Text)
    # Whole rupiah paid beyond what was owed, which a recovery books (D39). None when the
    # finding shows none.
    overpaid: Mapped[int | None] = mapped_column(BigInteger)
