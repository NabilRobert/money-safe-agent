"""Slice 4: who uses the API, the supplier master and its bank changes, the buyer's POs,
delivery notes and paid invoices, submitted packs and their readings, and on payouts the
draft, its flags and the checker's decisions.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_reads",
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("step", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "read_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("step IN ('pdf_text', 'ocr', 'agent')", name="known_step"),
        sa.PrimaryKeyConstraint("sha256"),
    )
    op.create_table(
        "suppliers",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("npwp", sa.Text(), nullable=True),
        sa.Column("is_pkp", sa.Boolean(), nullable=False),
        sa.Column("phone", sa.Text(), nullable=False),
        sa.Column("bank_name", sa.Text(), nullable=False),
        sa.Column("bank_code", sa.Text(), nullable=False),
        sa.Column("bank_bic", sa.Text(), nullable=False),
        sa.Column("account_number", sa.Text(), nullable=False),
        sa.Column("account_holder_name", sa.Text(), nullable=False),
        sa.Column("account_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("npwp"),
    )
    op.create_table(
        "users",
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('ap_staff', 'approver')", name="known_role"),
        sa.PrimaryKeyConstraint("username"),
    )
    op.create_table(
        "bank_changes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("bank_name", sa.Text(), nullable=False),
        sa.Column("bank_code", sa.Text(), nullable=False),
        sa.Column("bank_bic", sa.Text(), nullable=False),
        sa.Column("account_number", sa.Text(), nullable=False),
        sa.Column("account_holder_name", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("proposed_by", sa.Text(), nullable=False),
        sa.Column(
            "proposed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("called_by", sa.Text(), nullable=True),
        sa.Column("called_number", sa.Text(), nullable=True),
        sa.Column("call_note", sa.Text(), nullable=True),
        sa.Column("called_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('proposed', 'called', 'approved', 'rejected')", name="known_status"
        ),
        sa.CheckConstraint("decided_by IS NULL OR decided_by <> proposed_by", name="maker_checker"),
        sa.ForeignKeyConstraint(
            ["called_by"],
            ["users.username"],
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.username"],
        ),
        sa.ForeignKeyConstraint(
            ["proposed_by"],
            ["users.username"],
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"],
            ["suppliers.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_bank_changes_supplier_id"), "bank_changes", ["supplier_id"], unique=False
    )
    op.create_table(
        "packs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("submitted_by", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("status_reason", sa.Text(), nullable=True),
        sa.Column("model_calls", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('received', 'needs_agent', 'drafted', 'unreadable')", name="known_status"
        ),
        sa.ForeignKeyConstraint(
            ["submitted_by"],
            ["users.username"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "paid_invoices",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Text(), nullable=False),
        sa.Column("normalised_number", sa.Text(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"],
            ["suppliers.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_paid_invoices_supplier_id"), "paid_invoices", ["supplier_id"], unique=False
    )
    op.create_table(
        "purchase_orders",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Text(), nullable=False),
        sa.Column("issued_on", sa.Date(), nullable=False),
        sa.Column("payment_terms_days", sa.Integer(), nullable=False),
        sa.Column("supply_kind", sa.Text(), nullable=False),
        sa.CheckConstraint("supply_kind IN ('goods', 'service')", name="known_supply_kind"),
        sa.ForeignKeyConstraint(
            ["supplier_id"],
            ["suppliers.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("supplier_id", "number", name="one_po_number_per_supplier"),
    )
    op.create_table(
        "user_sessions",
        sa.Column("token_sha256", sa.Text(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["username"],
            ["users.username"],
        ),
        sa.PrimaryKeyConstraint("token_sha256"),
    )
    op.create_table(
        "delivery_notes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.CheckConstraint("kind IN ('surat_jalan', 'bast')", name="known_kind"),
        sa.ForeignKeyConstraint(
            ["purchase_order_id"],
            ["purchase_orders.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("purchase_order_id", "number", name="one_delivery_number_per_po"),
    )
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("pack_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('invoice', 'faktur', 'purchase_order', 'delivery_note', "
            "'credit_note', 'account_letter')",
            name="known_kind",
        ),
        sa.ForeignKeyConstraint(
            ["pack_id"],
            ["packs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_documents_pack_id"), "documents", ["pack_id"], unique=False)
    op.create_index(op.f("ix_documents_sha256"), "documents", ["sha256"], unique=False)
    op.create_table(
        "purchase_order_lines",
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("unit_price", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="positive_quantity"),
        sa.CheckConstraint("unit_price > 0", name="positive_unit_price"),
        sa.ForeignKeyConstraint(
            ["purchase_order_id"],
            ["purchase_orders.id"],
        ),
        sa.PrimaryKeyConstraint("purchase_order_id", "line_number"),
    )
    op.create_table(
        "delivery_note_lines",
        sa.Column("delivery_note_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="positive_quantity"),
        sa.ForeignKeyConstraint(
            ["delivery_note_id"],
            ["delivery_notes.id"],
        ),
        sa.PrimaryKeyConstraint("delivery_note_id", "line_number"),
    )
    op.create_table(
        "payout_decisions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("payout_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("decided_by", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("draft_version", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision = 'approved' OR reason IS NOT NULL", name="rejection_has_reason"
        ),
        sa.CheckConstraint("decision IN ('approved', 'rejected')", name="known_decision"),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.username"],
        ),
        sa.ForeignKeyConstraint(
            ["payout_id"],
            ["payouts.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index(
        op.f("ix_payout_decisions_payout_id"), "payout_decisions", ["payout_id"], unique=False
    )
    op.create_table(
        "payout_flags",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("payout_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "raised_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("resolved_by", sa.Text(), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["payout_id"],
            ["payouts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by"],
            ["users.username"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_payout_flags_payout_id"), "payout_flags", ["payout_id"], unique=False)
    op.add_column("payouts", sa.Column("supplier_id", sa.Uuid(), nullable=True))
    op.add_column("payouts", sa.Column("pack_id", sa.Uuid(), nullable=True))
    op.add_column("payouts", sa.Column("invoice_number", sa.Text(), nullable=True))
    op.add_column("payouts", sa.Column("normalised_invoice_number", sa.Text(), nullable=True))
    op.add_column("payouts", sa.Column("invoice_total", sa.BigInteger(), nullable=True))
    op.add_column(
        "payouts", sa.Column("withholding", sa.BigInteger(), server_default="0", nullable=False)
    )
    op.add_column(
        "payouts", sa.Column("draft_version", sa.Integer(), server_default="1", nullable=False)
    )
    op.create_unique_constraint("payouts_pack_id_key", "payouts", ["pack_id"])
    op.create_foreign_key("payouts_pack_id_fkey", "payouts", "packs", ["pack_id"], ["id"])
    op.create_foreign_key(
        "payouts_supplier_id_fkey", "payouts", "suppliers", ["supplier_id"], ["id"]
    )


def downgrade() -> None:
    op.drop_constraint("payouts_supplier_id_fkey", "payouts", type_="foreignkey")
    op.drop_constraint("payouts_pack_id_fkey", "payouts", type_="foreignkey")
    op.drop_constraint("payouts_pack_id_key", "payouts", type_="unique")
    op.drop_column("payouts", "draft_version")
    op.drop_column("payouts", "withholding")
    op.drop_column("payouts", "invoice_total")
    op.drop_column("payouts", "normalised_invoice_number")
    op.drop_column("payouts", "invoice_number")
    op.drop_column("payouts", "pack_id")
    op.drop_column("payouts", "supplier_id")
    op.drop_index(op.f("ix_payout_flags_payout_id"), table_name="payout_flags")
    op.drop_table("payout_flags")
    op.drop_index(op.f("ix_payout_decisions_payout_id"), table_name="payout_decisions")
    op.drop_table("payout_decisions")
    op.drop_table("delivery_note_lines")
    op.drop_table("purchase_order_lines")
    op.drop_index(op.f("ix_documents_sha256"), table_name="documents")
    op.drop_index(op.f("ix_documents_pack_id"), table_name="documents")
    op.drop_table("documents")
    op.drop_table("delivery_notes")
    op.drop_table("user_sessions")
    op.drop_table("purchase_orders")
    op.drop_index(op.f("ix_paid_invoices_supplier_id"), table_name="paid_invoices")
    op.drop_table("paid_invoices")
    op.drop_table("packs")
    op.drop_index(op.f("ix_bank_changes_supplier_id"), table_name="bank_changes")
    op.drop_table("bank_changes")
    op.drop_table("users")
    op.drop_table("suppliers")
    op.drop_table("document_reads")
