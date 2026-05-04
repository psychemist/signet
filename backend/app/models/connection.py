from __future__ import annotations

import enum
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.user import User


class ConnectionSource(enum.StrEnum):
    MONO = "mono"
    WALLET_ONCHAIN = "wallet_onchain"
    BINANCE = "binance"
    COINBASE = "coinbase"
    LUNO = "luno"


class ConnectionStatus(enum.StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    REVOKED = "revoked"
    ERROR = "error"


class DataConnection(Base):
    __tablename__ = "data_connections"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source: Mapped[ConnectionSource] = mapped_column(
        Enum(
            ConnectionSource,
            name="connection_source",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
        ),
        nullable=False,
    )
    status: Mapped[ConnectionStatus] = mapped_column(
        Enum(
            ConnectionStatus,
            name="connection_status",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
        ),
        default=ConnectionStatus.PENDING,
        nullable=False,
    )

    # External account identifier (Mono account ID, Coinbase user ID, etc.)
    external_account_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Encrypted credentials/tokens — JSON for shape flexibility per source.
    # MUST be encrypted at rest in production (envelope encryption planned).
    credentials_encrypted: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    # Provider-supplied metadata (account name, mask, currency, etc.)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped[User] = relationship("User", back_populates="connections")
