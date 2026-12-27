"""The people who use the API, and their signed-in sessions.

Two roles (docs/api.md): AP staff submit packs, clear flags and propose bank changes;
approvers approve payouts and bank changes. Maker-checker (D19) is a rule about *which*
person acts, checked per payout, so an approver who submitted a pack still can't approve
its payout.

Passwords are stored as scrypt hashes and session tokens as SHA-256 hashes, so a copy of
the database lets nobody sign in.
"""

from datetime import datetime
from typing import Literal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

Role = Literal["ap_staff", "approver"]


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('ap_staff', 'approver')", name="known_role"),)

    # The short name payouts record as drafted_by and approved_by, e.g. "sari".
    username: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserSession(Base):
    __tablename__ = "user_sessions"

    token_sha256: Mapped[str] = mapped_column(Text, primary_key=True)
    username: Mapped[str] = mapped_column(ForeignKey("users.username"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
