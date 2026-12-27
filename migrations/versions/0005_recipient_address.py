"""Slice 6: the supplier's street and city, on the supplier record and copied onto each
payout like its bank details. Xendit refuses a payout whose recipient has no street or
city (found in test mode, D32).

Rows from before get an empty address, which Xendit would refuse; no deployed database
held any when this ran. The demo snapshot is rebuilt from seed.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

ADDRESS_COLUMNS = ("street_address", "city")
TABLES = ("suppliers", "payouts")


def upgrade() -> None:
    for table in TABLES:
        for column in ADDRESS_COLUMNS:
            # The default fills existing rows only; new rows must give a value.
            op.add_column(table, sa.Column(column, sa.Text(), nullable=False, server_default=""))
            op.alter_column(table, column, server_default=None)


def downgrade() -> None:
    for table in TABLES:
        for column in ADDRESS_COLUMNS:
            op.drop_column(table, column)
