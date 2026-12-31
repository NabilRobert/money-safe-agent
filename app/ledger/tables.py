"""The double-entry ledger's tables: accounts, journal entries and their lines (D7).

The rules that keep the books right live in the database, not here (see the first
migration): an entry whose debits and credits differ is refused at commit, a second
posting for the same (payout, attempt, event) is refused, and posted rows can't be
edited or deleted. These classes only describe the shape, for queries and for Alembic.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class AccountCode(StrEnum):
    """The accounts a payout touches (02, §6). The migration seeds one row for each."""

    UTANG_USAHA = "utang_usaha"  # Accounts payable: what we owe suppliers.
    KLIRING_PAYOUT = "kliring_payout"  # Clearing: sent to the provider, result not yet known.
    SALDO_PROVIDER = "saldo_provider"  # Our balance held at the payout provider.
    # The provider's fee for a payout, and the VAT on it, which can be claimed back.
    BEBAN_ADMINISTRASI_BANK = "beban_administrasi_bank"
    PPN_MASUKAN = "ppn_masukan"
    PIUTANG_SUPPLIER = "piutang_supplier"  # Paid beyond what was owed: to get back (D39).
    BANK = "bank"  # Our own bank account, where a supplier repays.


# What happened to one payout attempt: reserved when it is sent, then settled on
# SUCCEEDED or released on FAILED, and reversed if the bank sends the money back. The
# nightly reconciliation books the provider's fee (D33). Money paid twice is `overpaid`,
# then `recovered` when the supplier returns it (D39).
PayoutEvent = Literal["reserved", "settled", "released", "reversed", "overpaid", "recovered"]
LedgerEvent = PayoutEvent | Literal["fee"]


class Account(Base):
    __tablename__ = "accounts"

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)


class JournalEntry(Base):
    __tablename__ = "journal_entries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["payout_id", "attempt_number"],
            ["payout_attempts.payout_id", "payout_attempts.attempt_number"],
        ),
        UniqueConstraint(
            "payout_id", "attempt_number", "event", name="one_posting_per_attempt_event"
        ),
        CheckConstraint(
            "event IN ('reserved', 'settled', 'released', 'reversed', 'fee', "
            "'overpaid', 'recovered')",
            name="known_event",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    payout_id: Mapped[UUID]
    attempt_number: Mapped[int]
    event: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EntryLine(Base):
    """One side of an entry. Amounts are whole rupiah: IDR has no minor unit in use."""

    __tablename__ = "entry_lines"
    __table_args__ = (
        CheckConstraint(
            "(debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)",
            name="one_positive_side",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id"), index=True)
    account_code: Mapped[str] = mapped_column(ForeignKey("accounts.code"))
    debit: Mapped[int] = mapped_column(BigInteger, server_default="0")
    credit: Mapped[int] = mapped_column(BigInteger, server_default="0")
