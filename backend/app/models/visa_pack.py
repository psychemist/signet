from __future__ import annotations

import enum
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.trust_score import TrustScore
    from app.models.user import User


class VisaType(enum.StrEnum):
    UK_STANDARD_VISITOR = "uk_standard_visitor"
    SCHENGEN_FRANCE = "schengen_france"
    PORTUGAL_D8 = "portugal_d8"
    UAE_FREELANCE = "uae_freelance"
    CANADA_VISITOR = "canada_visitor"


class PackStatus(enum.StrEnum):
    DRAFT = "draft"
    AWAITING_PAYMENT = "awaiting_payment"
    PAID = "paid"
    GENERATING = "generating"
    READY = "ready"
    FAILED = "failed"


class VisaPack(Base):
    """A user-purchased visa document pack.

    Lifecycle:
        draft -> (preview) -> awaiting_payment -> (paystack charge.success)
              -> paid -> generating -> ready  (or -> failed)

    `inputs` captures the user-supplied trip metadata so re-rendering and
    embassy verification queries are deterministic. `narrative_text` is the
    Claude-generated prose; `narrative_grounding` records the {claim -> source}
    mapping the validator checked. `pdf_bytes` holds the rendered PDF; for
    production scale this should move to object storage with a signed URL.
    """

    __tablename__ = "visa_packs"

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

    visa_type: Mapped[VisaType] = mapped_column(
        Enum(
            VisaType,
            name="visa_type",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
        ),
        nullable=False,
    )
    status: Mapped[PackStatus] = mapped_column(
        Enum(
            PackStatus,
            name="pack_status",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
        ),
        default=PackStatus.DRAFT,
        nullable=False,
    )

    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    narrative_text: Mapped[str | None] = mapped_column(String(20_000), nullable=True)
    narrative_grounding: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    pdf_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    pdf_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pdf_size: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Pricing snapshot (in NGN kobo) at the time the pack was created.
    price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="NGN")

    # Paystack
    paystack_reference: Mapped[str | None] = mapped_column(
        String(128), unique=True, nullable=True
    )
    paystack_authorization_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    paystack_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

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

    user: Mapped[User] = relationship("User", back_populates="visa_packs")
    trust_score: Mapped[TrustScore | None] = relationship("TrustScore")
