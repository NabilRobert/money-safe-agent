"""Leaving manual review: a person's verdict on a payout, with who decided and why (D35).

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payout_reviews",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("payout_id", sa.Uuid(), sa.ForeignKey("payouts.id"), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("decided_by", sa.Text(), sa.ForeignKey("users.username"), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=True, unique=True),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("verdict IN ('succeeded', 'failed', 'retry')", name="known_verdict"),
        sa.CheckConstraint("length(reason) > 0", name="has_reason"),
    )
    op.create_index("ix_payout_reviews_payout_id", "payout_reviews", ["payout_id"])


def downgrade() -> None:
    op.drop_index("ix_payout_reviews_payout_id", table_name="payout_reviews")
    op.drop_table("payout_reviews")
