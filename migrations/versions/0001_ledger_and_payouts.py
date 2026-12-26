"""Ledger, payouts and attempts, with the rules that keep the money right in the database.

The database itself refuses (D7, D20, D22):
- a journal entry whose debits and credits differ, or that has fewer than two lines,
  checked at commit by a deferred constraint trigger, so lines can be added one by one;
- a second posting for the same (payout, attempt, event);
- any UPDATE, DELETE or TRUNCATE of posted entries: corrections are new entries;
- a second open attempt for a payout, and a second succeeded attempt;
- a payout approved by the person who drafted it (D19).

Revision ID: 0001
Revises:
"""

from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

BALANCE_CHECK_FUNCTION = """
CREATE FUNCTION refuse_unbalanced_entry() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    checked_entry_id bigint;
    line_count integer;
    total_debit numeric;
    total_credit numeric;
BEGIN
    IF TG_TABLE_NAME = 'journal_entries' THEN
        checked_entry_id := NEW.id;
    ELSE
        checked_entry_id := NEW.entry_id;
    END IF;
    SELECT count(*), coalesce(sum(debit), 0), coalesce(sum(credit), 0)
      INTO line_count, total_debit, total_credit
      FROM entry_lines WHERE entry_id = checked_entry_id;
    IF line_count < 2 OR total_debit <> total_credit THEN
        RAISE EXCEPTION
            'journal entry % is unbalanced: % lines, debits %, credits %',
            checked_entry_id, line_count, total_debit, total_credit
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END
$$;
"""

APPEND_ONLY_FUNCTION = """
CREATE FUNCTION refuse_ledger_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: post a correcting entry instead of %',
        TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$$;
"""


def created_now(name: str) -> sa.Column[datetime]:
    """A timestamp column the database fills with the time the row was written."""
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def create_ledger_rules() -> None:
    op.execute(BALANCE_CHECK_FUNCTION)
    # Both tables: an entry with no lines at all must be refused too.
    for table in ("journal_entries", "entry_lines"):
        op.execute(
            f"CREATE CONSTRAINT TRIGGER {table}_balanced AFTER INSERT ON {table} "
            "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
            "EXECUTE FUNCTION refuse_unbalanced_entry()"
        )
    op.execute(APPEND_ONLY_FUNCTION)
    for table in ("journal_entries", "entry_lines"):
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE "
            f"ON {table} FOR EACH STATEMENT EXECUTE FUNCTION refuse_ledger_change()"
        )


def create_payouts_table() -> None:
    op.create_table(
        "payouts",
        sa.Column("id", sa.Uuid(), server_default=sa.func.gen_random_uuid(), primary_key=True),
        sa.Column("supplier_name", sa.Text(), nullable=False),
        sa.Column("bank_bic", sa.Text(), nullable=False),
        sa.Column("account_number", sa.Text(), nullable=False),
        sa.Column("account_holder_name", sa.Text(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("drafted_by", sa.Text(), nullable=False),
        sa.Column("approved_by", sa.Text(), nullable=True),
        created_now("created_at"),
        created_now("updated_at"),
        sa.CheckConstraint("amount > 0", name="positive_amount"),
        sa.CheckConstraint(
            "approved_by IS NULL OR approved_by <> drafted_by", name="maker_checker"
        ),
        sa.CheckConstraint(
            "status IN ('drafted', 'flagged', 'rejected', 'approved', 'submitted', "
            "'in_flight', 'succeeded', 'failed', 'reversed', 'manual_review')",
            name="known_status",
        ),
    )


def create_attempts_table() -> None:
    op.create_table(
        "payout_attempts",
        sa.Column("payout_id", sa.Uuid(), sa.ForeignKey("payouts.id"), primary_key=True),
        sa.Column("attempt_number", sa.Integer(), primary_key=True),
        sa.Column(
            "reference_id",
            sa.Text(),
            sa.Computed("payout_id::text || '-' || attempt_number::text", persisted=True),
            nullable=False,
            unique=True,
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("provider_payout_id", sa.Text(), nullable=True),
        created_now("opened_at"),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("attempt_number >= 1", name="attempts_count_from_one"),
        sa.CheckConstraint("status IN ('open', 'succeeded', 'failed')", name="known_status"),
    )
    for status in ("open", "succeeded"):
        op.create_index(
            f"one_{status}_attempt_per_payout",
            "payout_attempts",
            ["payout_id"],
            unique=True,
            postgresql_where=sa.text(f"status = '{status}'"),
        )


def create_accounts_table() -> None:
    accounts = op.create_table(
        "accounts",
        sa.Column("code", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
    )
    op.bulk_insert(
        accounts,
        [
            {"code": "utang_usaha", "name": "Utang Usaha"},
            {"code": "kliring_payout", "name": "Kliring Payout"},
            {"code": "saldo_provider", "name": "Saldo Provider"},
        ],
    )


def create_journal_tables() -> None:
    op.create_table(
        "journal_entries",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("payout_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        created_now("posted_at"),
        sa.ForeignKeyConstraint(
            ["payout_id", "attempt_number"],
            ["payout_attempts.payout_id", "payout_attempts.attempt_number"],
        ),
        sa.UniqueConstraint(
            "payout_id", "attempt_number", "event", name="one_posting_per_attempt_event"
        ),
        sa.CheckConstraint("event IN ('reserved', 'settled', 'released')", name="known_event"),
    )
    op.create_table(
        "entry_lines",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("entry_id", sa.BigInteger(), sa.ForeignKey("journal_entries.id"), nullable=False),
        sa.Column("account_code", sa.Text(), sa.ForeignKey("accounts.code"), nullable=False),
        sa.Column("debit", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("credit", sa.BigInteger(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "(debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)", name="one_positive_side"
        ),
    )
    op.create_index("ix_entry_lines_entry_id", "entry_lines", ["entry_id"])


def upgrade() -> None:
    create_payouts_table()
    create_attempts_table()
    create_accounts_table()
    create_journal_tables()
    create_ledger_rules()


def downgrade() -> None:
    for table in ("entry_lines", "journal_entries", "accounts", "payout_attempts", "payouts"):
        op.drop_table(table)
    op.execute("DROP FUNCTION refuse_unbalanced_entry()")
    op.execute("DROP FUNCTION refuse_ledger_change()")
