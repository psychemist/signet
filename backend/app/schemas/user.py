from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import EmailStr, Field

from app.schemas import StrictModel


class UserPublic(StrictModel):
    id: UUID
    clerk_user_id: str = Field(min_length=1, max_length=128)
    email: EmailStr | None
    full_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    created_at: datetime
