"""Money paid beyond a payout: what each finding overpaid, the recovery and its repayment,
two ledger accounts and two events (D39).

Revision ID: 0010
Revises: 0009
"""

from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

LEDGER_EVENTS_BEFORE = "event IN ('reserved', 'settled', 'released', 'reversed', 'fee')"
LEDGER_EVENTS_AFTER = (
    "event IN ('reserved', 'settled', 'released', 'reversed', 'fee', 'overpaid', 'recovered')"
)
ACCOUNTS = [
    {"code": "piutang_supplier", "name": "Piutang Supplier"},
    {"code": "bank", "name": "Bank"},
]


def replace_event_check(condition: str) -> None:
    op.drop_constraint("known_event", "journal_entries", type_="check")
    op.create_check_constraint("known_event", "journal_entries", condition)


def now_column(name: str) -> sa.Column[datetime]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def create_tables() -> None:
    op.create_table(
        "recoveries",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("payout_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column(
            "mismatch_id",
            sa.BigInteger(),
            sa.ForeignKey("reconciliation_mismatches.id"),
            nullable=False,
        ),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("opened_by", sa.Text(), sa.ForeignKey("users.username"), nullable=False),
        now_column("opened_at"),
        sa.ForeignKeyConstraint(
            ["payout_id", "attempt_number"],
            ["payout_attempts.payout_id", "payout_attempts.attempt_number"],
        ),
        sa.UniqueConstraint("payout_id", "attempt_number", name="one_recovery_per_attempt"),
        sa.CheckConstraint("amount > 0", name="positive_amount"),
        sa.CheckConstraint("length(reason) > 0", name="has_reason"),
    )
    op.create_table(
        "recovery_repayments",
        sa.Column("recovery_id", sa.BigInteger(), sa.ForeignKey("recoveries.id"), primary_key=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("received_by", sa.Text(), sa.ForeignKey("users.username"), nullable=False),
        now_column("received_at"),
        sa.CheckConstraint("length(note) > 0", name="has_note"),
    )


def upgrade() -> None:
    op.bulk_insert(sa.table("accounts", sa.column("code"), sa.column("name")), ACCOUNTS)
    replace_event_check(LEDGER_EVENTS_AFTER)
    op.add_column("reconciliation_mismatches", sa.Column("overpaid", sa.BigInteger()))
    create_tables()


def downgrade() -> None:
    op.drop_table("recovery_repayments")
    op.drop_table("recoveries")
    op.drop_column("reconciliation_mismatches", "overpaid")
    replace_event_check(LEDGER_EVENTS_BEFORE)
    op.execute("DELETE FROM accounts WHERE code IN ('piutang_supplier', 'bank')")
