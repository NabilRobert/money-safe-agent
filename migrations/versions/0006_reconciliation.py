"""Slice 7: the nightly reconciliation's runs and mismatches, and the provider's fee in
the ledger: two accounts for it and a `fee` event (D33).

Revision ID: 0006
Revises: 0005
"""

from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

LEDGER_EVENTS_BEFORE = "event IN ('reserved', 'settled', 'released', 'reversed')"
LEDGER_EVENTS_AFTER = "event IN ('reserved', 'settled', 'released', 'reversed', 'fee')"
FEE_ACCOUNTS = [
    {"code": "beban_administrasi_bank", "name": "Beban Administrasi Bank"},
    {"code": "ppn_masukan", "name": "PPN Masukan"},
]
MISMATCH_KINDS = (
    "duplicate_payout",
    "not_in_books",
    "missing_at_provider",
    "amount_difference",
    "fee_difference",
    "late_status",
    "booked_paid_but_failed",
    "paid_but_booked_failed",
    "reversal_not_booked",
    "status_mismatch",
    "unknown_provider_status",
)


def replace_event_check(condition: str) -> None:
    op.drop_constraint("known_event", "journal_entries", type_="check")
    op.create_check_constraint("known_event", "journal_entries", condition)


def timestamp(name: str, server_default: bool = False) -> sa.Column[datetime]:
    default = sa.func.now() if server_default else None
    return sa.Column(name, sa.DateTime(timezone=True), server_default=default, nullable=False)


def create_reconciliation_tables() -> None:
    op.create_table(
        "reconciliation_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        timestamp("period_starts_at"),
        timestamp("period_ends_before"),
        sa.Column("provider_transactions", sa.Integer(), nullable=False),
        sa.Column("provider_money_out", sa.BigInteger(), nullable=False),
        sa.Column("books_money_out", sa.BigInteger(), nullable=False),
        sa.Column("fees_booked", sa.Integer(), nullable=False),
        timestamp("finished_at", server_default=True),
    )
    kinds = ", ".join(f"'{kind}'" for kind in MISMATCH_KINDS)
    op.create_table(
        "reconciliation_mismatches",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "run_id", sa.BigInteger(), sa.ForeignKey("reconciliation_runs.id"), nullable=False
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("reference_id", sa.Text(), nullable=False),
        sa.Column("payout_id", sa.Uuid(), sa.ForeignKey("payouts.id"), nullable=True),
        sa.Column("provider_transaction_id", sa.Text(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.CheckConstraint(f"kind IN ({kinds})", name="known_mismatch_kind"),
    )
    op.create_index("ix_reconciliation_mismatches_run_id", "reconciliation_mismatches", ["run_id"])


def upgrade() -> None:
    op.bulk_insert(sa.table("accounts", sa.column("code"), sa.column("name")), FEE_ACCOUNTS)
    replace_event_check(LEDGER_EVENTS_AFTER)
    create_reconciliation_tables()


def downgrade() -> None:
    op.drop_table("reconciliation_mismatches")
    op.drop_table("reconciliation_runs")
    replace_event_check(LEDGER_EVENTS_BEFORE)
    op.execute("DELETE FROM accounts WHERE code IN ('beban_administrasi_bank', 'ppn_masukan')")
