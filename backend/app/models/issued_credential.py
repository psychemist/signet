from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.trust_score import TrustScore
    from app.models.user import User


class IssuedCredential(Base):
    """A verifiable credential issued by Signet to one of our users.

    The signed JWT-VC is the source of truth — `vc_payload` is a denormalised
    copy stored for fast list/render without re-parsing the JWT, and
    `revoked_at` lets us implement a simple status list (a holder presenting
    a revoked VC will fail verification at the verify endpoint even if the
    JWT signature itself is still valid).
    """

    __tablename__ = "issued_credentials"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    trust_score_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("trust_scores.id", ondelete="SET NULL"),
        nullable=True,
    )

    issuer_did: Mapped[str] = mapped_column(String(256), nullable=False)
    holder_did: Mapped[str] = mapped_column(String(256), nullable=False, index=True)

    # Compact-serialised JWS (header.payload.signature). Public — handing this
    # string to a verifier is the primary VC presentation flow.
    jwt: Mapped[str] = mapped_column(Text, nullable=False)

    # The decoded VC payload (without the JWS envelope) — used for listing
    # without paying the cost of re-decoding the JWT each render.
    vc_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped[User] = relationship("User", back_populates="issued_credentials")
    trust_score: Mapped[TrustScore | None] = relationship("TrustScore")
