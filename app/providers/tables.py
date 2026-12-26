"""Raw events the provider sent us by webhook, kept exactly as received.

One row per (provider payout id, status): Xendit retries a webhook up to six times and
may send duplicates, and a repeat of the same status carries no new information.
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Identity, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ProviderEvent(Base):
    __tablename__ = "provider_events"
    __table_args__ = (
        UniqueConstraint("provider_payout_id", "status", name="one_event_per_payout_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    provider_payout_id: Mapped[str] = mapped_column(Text)
    reference_id: Mapped[str] = mapped_column(Text, index=True)
    status: Mapped[str] = mapped_column(Text)
    # The request body byte for byte, for audit and replay; parsed fields sit beside it.
    raw_body: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
