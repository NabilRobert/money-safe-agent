"""Reversals and manual review: a succeeded attempt can be reversed, and a payout sent to
manual review says why.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

ATTEMPT_STATUSES_BEFORE = "status IN ('open', 'succeeded', 'failed')"
ATTEMPT_STATUSES_AFTER = "status IN ('open', 'succeeded', 'failed', 'reversed')"
LEDGER_EVENTS_BEFORE = "event IN ('reserved', 'settled', 'released')"
LEDGER_EVENTS_AFTER = "event IN ('reserved', 'settled', 'released', 'reversed')"


def replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, condition)


def upgrade() -> None:
    replace_check("payout_attempts", "known_status", ATTEMPT_STATUSES_AFTER)
    replace_check("journal_entries", "known_event", LEDGER_EVENTS_AFTER)
    op.add_column("payouts", sa.Column("review_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("payouts", "review_reason")
    replace_check("journal_entries", "known_event", LEDGER_EVENTS_BEFORE)
    replace_check("payout_attempts", "known_status", ATTEMPT_STATUSES_BEFORE)
