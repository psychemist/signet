from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.connection import DataConnection
    from app.models.financial_snapshot import FinancialSnapshot
    from app.models.issued_credential import IssuedCredential
    from app.models.trust_score import TrustScore
    from app.models.visa_pack import VisaPack
    from app.models.wallet import WalletAddress


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    clerk_user_id: Mapped[str] = mapped_column(
        String(128), unique=True, index=True, nullable=False
    )
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    connections: Mapped[list[DataConnection]] = relationship(
        "DataConnection", back_populates="user", cascade="all, delete-orphan"
    )
    wallets: Mapped[list[WalletAddress]] = relationship(
        "WalletAddress", back_populates="user", cascade="all, delete-orphan"
    )
    snapshots: Mapped[list[FinancialSnapshot]] = relationship(
        "FinancialSnapshot", back_populates="user", cascade="all, delete-orphan"
    )
    trust_scores: Mapped[list[TrustScore]] = relationship(
        "TrustScore", back_populates="user", cascade="all, delete-orphan"
    )
    visa_packs: Mapped[list[VisaPack]] = relationship(
        "VisaPack", back_populates="user", cascade="all, delete-orphan"
    )
    issued_credentials: Mapped[list[IssuedCredential]] = relationship(
        "IssuedCredential", back_populates="user", cascade="all, delete-orphan"
    )
