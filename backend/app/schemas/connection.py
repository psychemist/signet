from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.models import ConnectionSource, ConnectionStatus
from app.schemas import StrictModel


class MonoExchangeRequest(StrictModel):
    code: str = Field(min_length=1, max_length=256)


class BinanceConnectRequest(StrictModel):
    api_key: str = Field(min_length=16, max_length=128)
    secret: str = Field(min_length=16, max_length=128)


class ConnectionPublic(StrictModel):
    id: UUID
    source: ConnectionSource
    status: ConnectionStatus
    external_account_id: str | None
    metadata_json: dict[str, Any] | None
    last_synced_at: datetime | None
    last_error: str | None
    created_at: datetime


class ConnectionList(StrictModel):
    items: list[ConnectionPublic]


class SyncResult(StrictModel):
    connection_id: UUID
    transactions_pulled: int
    snapshot_id: UUID
