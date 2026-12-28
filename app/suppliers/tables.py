"""The supplier master record and the changes to its bank account (D23).

The account on the supplier row is the only account a payout is ever sent to (D26).
Nothing a supplier sends changes it: a new account goes through `bank_changes`, which
needs a phone check to the number already on file and a second person's approval, and
then holds that supplier's payouts for 24 hours.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

BankChangeStatus = Literal["proposed", "called", "approved", "rejected"]


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    name: Mapped[str] = mapped_column(Text)
    # None for a small trader with no NPWP; PPh 23 is then withheld at the higher rate.
    npwp: Mapped[str | None] = mapped_column(Text, unique=True)
    is_pkp: Mapped[bool] = mapped_column(Boolean)
    # The number AP phones to confirm a bank change; never one taken from a letter.
    phone: Mapped[str] = mapped_column(Text)
    bank_name: Mapped[str] = mapped_column(Text)
    bank_code: Mapped[str] = mapped_column(Text)
    bank_bic: Mapped[str] = mapped_column(Text)
    account_number: Mapped[str] = mapped_column(Text)
    account_holder_name: Mapped[str] = mapped_column(Text)
    # The provider asks for the recipient's address on every payout.
    street_address: Mapped[str] = mapped_column(Text)
    city: Mapped[str] = mapped_column(Text)
    # When the account last changed; None if it never has. Payouts wait 24 hours after.
    account_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BankChange(Base):
    __tablename__ = "bank_changes"
    __table_args__ = (
        CheckConstraint(
            "status IN ('proposed', 'called', 'approved', 'rejected')", name="known_status"
        ),
        # Maker-checker for bank details: the proposer can't approve their own change.
        CheckConstraint("decided_by IS NULL OR decided_by <> proposed_by", name="maker_checker"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("suppliers.id"), index=True)
    bank_name: Mapped[str] = mapped_column(Text)
    bank_code: Mapped[str] = mapped_column(Text)
    bank_bic: Mapped[str] = mapped_column(Text)
    account_number: Mapped[str] = mapped_column(Text)
    account_holder_name: Mapped[str] = mapped_column(Text)
    # Where the request came from, e.g. "letter dated 2026-10-03, pack 6f1c…".
    source: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    proposed_by: Mapped[str] = mapped_column(ForeignKey("users.username"))
    proposed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # The phone check; all None until someone records it.
    called_by: Mapped[str | None] = mapped_column(ForeignKey("users.username"))
    called_number: Mapped[str | None] = mapped_column(Text)
    call_note: Mapped[str | None] = mapped_column(Text)
    called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The approval or rejection; None until decided.
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.username"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
