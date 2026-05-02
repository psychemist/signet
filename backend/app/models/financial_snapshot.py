from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Date, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.connection import ConnectionSource


class FinancialSnapshot(Base):
    """Normalized snapshot of financial data pulled from a single source.

    Raw provider response is preserved in `raw_data`; analytics consume
    `normalized_transactions` (a list of records with shape:
        {date, amount_usd, type, counterparty_hash, source}
    ).
    """

    __tablename__ = "financial_snapshots"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    connection_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("data_connections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source: Mapped[ConnectionSource] = mapped_column(
        String(32), nullable=False, index=True
    )

    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)

    raw_data: Mapped[dict] = mapped_column(JSONB, nullable=False)
    normalized_transactions: Mapped[list[dict]] = mapped_column(JSONB, nullable=False)

    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship("User", back_populates="snapshots")
