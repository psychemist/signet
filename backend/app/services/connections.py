"""Service layer for DataConnection lifecycle and Mono-driven snapshots."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ConnectionSource,
    ConnectionStatus,
    DataConnection,
    FinancialSnapshot,
)
from app.services import mono


async def create_mono_connection(
    db: AsyncSession,
    *,
    user_id: UUID,
    code: str,
) -> DataConnection:
    """Exchange a Mono Connect code for an account_id and persist a connection.

    Idempotent: if a row already exists for (user, source=mono, account_id)
    we update it in place rather than creating a duplicate.
    """
    account_id = await mono.exchange_code(code)

    stmt = select(DataConnection).where(
        DataConnection.user_id == user_id,
        DataConnection.source == ConnectionSource.MONO,
        DataConnection.external_account_id == account_id,
    )
    result = await db.execute(stmt)
    existing = result.scalar_one_or_none()

    metadata: dict[str, Any]
    try:
        identity = await mono.fetch_identity(account_id)
        metadata = {
            "full_name": identity.get("full_name"),
            "bvn": identity.get("bvn"),
            "phone": identity.get("phone"),
            "email": identity.get("email"),
        }
    except mono.MonoError:
        metadata = {}

    if existing is not None:
        existing.status = ConnectionStatus.ACTIVE
        existing.metadata_json = metadata
        existing.last_error = None
        await db.commit()
        await db.refresh(existing)
        return existing

    connection = DataConnection(
        user_id=user_id,
        source=ConnectionSource.MONO,
        status=ConnectionStatus.ACTIVE,
        external_account_id=account_id,
        metadata_json=metadata,
    )
    db.add(connection)
    await db.commit()
    await db.refresh(connection)
    return connection


async def list_connections(db: AsyncSession, *, user_id: UUID) -> list[DataConnection]:
    stmt = (
        select(DataConnection)
        .where(DataConnection.user_id == user_id)
        .order_by(DataConnection.created_at.desc())
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def sync_mono_connection(
    db: AsyncSession,
    *,
    connection: DataConnection,
    months: int = 6,
) -> FinancialSnapshot:
    """Pull the last N months of transactions from Mono and persist a snapshot."""
    if connection.source != ConnectionSource.MONO:
        raise ValueError("sync_mono_connection called on non-Mono connection")
    if connection.external_account_id is None:
        raise ValueError("Mono connection missing external_account_id")

    end: date = datetime.utcnow().date()
    start: date = end - timedelta(days=30 * months)

    try:
        records = await mono.fetch_all_transactions(
            connection.external_account_id, months=months
        )
    except mono.MonoError as exc:
        connection.status = ConnectionStatus.ERROR
        connection.last_error = exc.message[:1024]
        await db.commit()
        raise

    normalized = [mono.normalize_transaction(r) for r in records]

    snapshot = FinancialSnapshot(
        user_id=connection.user_id,
        connection_id=connection.id,
        source=ConnectionSource.MONO.value,
        period_start=start,
        period_end=end,
        raw_data={"transactions": records},
        normalized_transactions=normalized,
    )
    db.add(snapshot)

    connection.last_synced_at = datetime.utcnow()
    connection.status = ConnectionStatus.ACTIVE
    connection.last_error = None

    await db.commit()
    await db.refresh(snapshot)
    return snapshot


async def get_user_connection(
    db: AsyncSession, *, user_id: UUID, connection_id: UUID
) -> DataConnection | None:
    stmt = select(DataConnection).where(
        DataConnection.id == connection_id,
        DataConnection.user_id == user_id,
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()
