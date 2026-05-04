from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.schemas import StrictModel

# 0x + 40 hex chars
ETH_ADDRESS_PATTERN = r"^0x[0-9a-fA-F]{40}$"


class NonceRequest(StrictModel):
    address: str = Field(pattern=ETH_ADDRESS_PATTERN)
    chain_id: int = Field(gt=0)


class NonceResponse(StrictModel):
    nonce: str
    message: str
    expires_at: datetime


class VerifyRequest(StrictModel):
    address: str = Field(pattern=ETH_ADDRESS_PATTERN)
    chain_id: int = Field(gt=0)
    message: str = Field(min_length=1, max_length=2048)
    signature: str = Field(pattern=r"^0x[0-9a-fA-F]+$")


class WalletPublic(StrictModel):
    id: UUID
    address: str
    chain_id: int
    verified_at: datetime | None
    created_at: datetime


class WalletList(StrictModel):
    items: list[WalletPublic]
