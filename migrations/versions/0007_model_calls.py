"""Slice 8: one row per paid model call, for the cost cap (D14).

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_calls",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("pack_id", sa.Uuid(), sa.ForeignKey("packs.id"), nullable=False),
        sa.Column("price_id", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_microusd", sa.BigInteger(), nullable=False),
        sa.Column(
            "called_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND cost_microusd >= 0",
            name="counts_not_negative",
        ),
    )
    op.create_index("ix_model_calls_pack_id", "model_calls", ["pack_id"])
    op.create_index("ix_model_calls_called_at", "model_calls", ["called_at"])


def downgrade() -> None:
    op.drop_table("model_calls")
