from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from app.schemas import StrictModel


class RedFlagPublic(StrictModel):
    code: str
    message: str
    severity: str


class TrustScorePublic(StrictModel):
    id: UUID
    score: float
    tier: str
    model_version: str
    signals: dict[str, Any]
    red_flags: list[dict[str, Any]]
    inputs_summary: dict[str, Any]
    fx_date: date | None
    computed_at: datetime
