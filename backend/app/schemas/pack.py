from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.models import PackStatus, VisaType
from app.schemas import StrictModel


class PackPurchaseRequest(StrictModel):
    visa_type: VisaType
    target_country: str = Field(min_length=2, max_length=64)
    travel_purpose: str = Field(min_length=2, max_length=256)
    trip_start: date
    trip_end: date


class PackPublic(StrictModel):
    id: UUID
    visa_type: VisaType
    status: PackStatus
    inputs: dict[str, Any]
    price_minor: int
    currency: str
    paystack_authorization_url: str | None
    paystack_reference: str | None
    paid_at: datetime | None
    pdf_size: int | None
    pdf_sha256: str | None
    narrative_text: str | None
    narrative_grounding: dict[str, Any] | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


class PackList(StrictModel):
    items: list[PackPublic]
