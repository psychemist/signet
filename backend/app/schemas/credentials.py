from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.schemas import StrictModel


class CredentialIssueRequest(StrictModel):
    """Holder-supplied did:key the score will be bound to."""

    holder_did: str = Field(min_length=10, max_length=256)


class CredentialPublic(StrictModel):
    id: UUID
    issuer_did: str
    holder_did: str
    jwt: str
    vc_payload: dict[str, Any]
    issued_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    is_expired: bool
    is_active: bool


class CredentialList(StrictModel):
    items: list[CredentialPublic]


class CredentialVerifyRequest(StrictModel):
    jwt: str = Field(min_length=20, max_length=8192)


class CredentialVerifyResponse(StrictModel):
    valid: bool
    reason: str | None
    issuer: str | None
    holder: str | None
    expires_at: datetime | None
    revoked: bool
    payload: dict[str, Any] | None


class IssuerInfo(StrictModel):
    did: str
    algorithm: str
    credential_validity_days: int
