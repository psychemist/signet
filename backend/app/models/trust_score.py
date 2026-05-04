from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import Date, DateTime, Float, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.user import User


class TrustScore(Base):
    """A versioned trust score computation.

    Each compute() inserts a new row; we never overwrite. Past scores form
    an audit trail and let us A/B model versions.
    """

    __tablename__ = "trust_scores"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    score: Mapped[float] = mapped_column(Float, nullable=False)
    tier: Mapped[str] = mapped_column(String(16), nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), nullable=False)

    # Per-signal scores 0..100 keyed by signal name.
    signals: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    # Anti-gaming flags raised during computation.
    red_flags: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)

    # Snapshot of derived inputs (monthly income USD, savings USD, FX rate, etc.)
    inputs_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    fx_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped[User] = relationship("User", back_populates="trust_scores")
