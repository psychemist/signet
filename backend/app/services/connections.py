"""Service layer for DataConnection lifecycle and Mono-driven snapshots."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_json, encrypt_json
from app.models import (
    ConnectionSource,
    ConnectionStatus,
    DataConnection,
    FinancialSnapshot,
)
from app.services import binance, mono, onchain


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


async def sync_wallet_connection(
    db: AsyncSession,
    *,
    connection: DataConnection,
    months: int = 6,
) -> FinancialSnapshot:
    """Pull on-chain history across the wallet's known chains and snapshot it."""
    if connection.source != ConnectionSource.WALLET_ONCHAIN:
        raise ValueError("sync_wallet_connection called on non-wallet connection")
    if connection.external_account_id is None:
        raise ValueError("Wallet connection missing external_account_id")

    metadata = connection.metadata_json or {}
    raw_chain_ids = metadata.get("chain_ids")
    chain_ids: list[int] = (
        [c for c in raw_chain_ids if isinstance(c, int)]
        if isinstance(raw_chain_ids, list)
        else [1]
    )

    end: date = datetime.utcnow().date()
    start: date = end - timedelta(days=30 * months)
    address = connection.external_account_id

    raw_history_by_chain: dict[int, list[dict[str, object]]] = {}
    normalized: list[dict[str, object]] = []

    try:
        for chain_id in chain_ids:
            records = await onchain.fetch_wallet_history(
                address, chain_id=chain_id, from_date=start, to_date=end
            )
            raw_history_by_chain[chain_id] = records
            normalized.extend(
                onchain.normalize_history_item(r, chain_id=chain_id) for r in records
            )
        balances = await onchain.fetch_token_balances(address, chain_ids=chain_ids)
    except onchain.OnChainError as exc:
        connection.status = ConnectionStatus.ERROR
        connection.last_error = exc.message[:1024]
        await db.commit()
        raise

    snapshot = FinancialSnapshot(
        user_id=connection.user_id,
        connection_id=connection.id,
        source=ConnectionSource.WALLET_ONCHAIN.value,
        period_start=start,
        period_end=end,
        raw_data={
            "history_by_chain": {str(k): v for k, v in raw_history_by_chain.items()},
            "balances": balances,
        },
        normalized_transactions=normalized,
    )
    db.add(snapshot)

    connection.last_synced_at = datetime.utcnow()
    connection.status = ConnectionStatus.ACTIVE
    connection.last_error = None

    await db.commit()
    await db.refresh(snapshot)
    return snapshot


async def create_binance_connection(
    db: AsyncSession,
    *,
    user_id: UUID,
    api_key: str,
    secret: str,
) -> DataConnection:
    """Verify the credentials work, then encrypt and persist a Binance connection.

    We probe `/api/v3/account` first to (a) confirm the key is valid and
    (b) capture an opaque external_account_id (Binance UID) for idempotency.
    """
    client = binance.BinanceClient(api_key=api_key, secret=secret)
    try:
        account = await client.fetch_account()
    except binance.BinanceError:
        raise

    uid = account.get("uid")
    external_account_id = str(uid) if uid is not None else None

    # Pull permissions for visibility/auditing — never gate on this; some
    # accounts return reduced apiRestrictions payloads.
    permissions: dict[str, Any]
    try:
        permissions = await client.fetch_api_restrictions()
    except binance.BinanceError:
        permissions = {}

    encrypted = encrypt_json({"api_key": api_key, "secret": secret})
    metadata: dict[str, Any] = {
        "uid": uid,
        "account_type": account.get("accountType"),
        "permissions": permissions,
    }

    stmt = select(DataConnection).where(
        DataConnection.user_id == user_id,
        DataConnection.source == ConnectionSource.BINANCE,
    )
    if external_account_id:
        stmt = stmt.where(DataConnection.external_account_id == external_account_id)
    existing = (await db.execute(stmt)).scalar_one_or_none()

    if existing is not None:
        existing.status = ConnectionStatus.ACTIVE
        existing.credentials_encrypted = encrypted
        existing.metadata_json = metadata
        existing.external_account_id = external_account_id
        existing.last_error = None
        await db.commit()
        await db.refresh(existing)
        return existing

    connection = DataConnection(
        user_id=user_id,
        source=ConnectionSource.BINANCE,
        status=ConnectionStatus.ACTIVE,
        external_account_id=external_account_id,
        credentials_encrypted=encrypted,
        metadata_json=metadata,
    )
    db.add(connection)
    await db.commit()
    await db.refresh(connection)
    return connection


async def sync_binance_connection(
    db: AsyncSession,
    *,
    connection: DataConnection,
    months: int = 6,
) -> FinancialSnapshot:
    """Pull Pay/Convert/deposit/withdraw history for a Binance connection."""
    if connection.source != ConnectionSource.BINANCE:
        raise ValueError("sync_binance_connection called on non-Binance connection")
    if not connection.credentials_encrypted:
        raise ValueError("Binance connection missing encrypted credentials")

    creds = decrypt_json(connection.credentials_encrypted)
    api_key = creds.get("api_key")
    secret = creds.get("secret")
    if not isinstance(api_key, str) or not isinstance(secret, str):
        raise ValueError("Decrypted Binance credentials missing api_key/secret")

    client = binance.BinanceClient(api_key=api_key, secret=secret)

    end: date = datetime.utcnow().date()
    start: date = end - timedelta(days=30 * months)
    end_ms = int(datetime.combine(end, datetime.min.time()).timestamp() * 1000)
    start_ms = int(datetime.combine(start, datetime.min.time()).timestamp() * 1000)

    # Chunk by 90d for Pay/deposit/withdraw, 30d for Convert.
    pay_chunks = _chunk_ms(start_ms, end_ms, days=binance.PAY_MAX_WINDOW_DAYS)
    convert_chunks = _chunk_ms(start_ms, end_ms, days=binance.CONVERT_MAX_WINDOW_DAYS)
    capital_chunks = _chunk_ms(start_ms, end_ms, days=binance.DEPOSIT_MAX_WINDOW_DAYS)

    raw: dict[str, Any] = {"pay": [], "convert": [], "deposits": [], "withdrawals": []}
    normalized: list[dict[str, Any]] = []

    try:
        account = await client.fetch_account()
        raw["account"] = account

        for s, e in pay_chunks:
            pay = await client.fetch_pay_transactions(start_ms=s, end_ms=e)
            raw["pay"].extend(pay)
            normalized.extend(binance.normalize_pay_transaction(p) for p in pay)

        for s, e in convert_chunks:
            convert = await client.fetch_convert_history(start_ms=s, end_ms=e)
            raw["convert"].extend(convert)
            normalized.extend(binance.normalize_convert_record(c) for c in convert)

        for s, e in capital_chunks:
            deposits = await client.fetch_deposit_history(start_ms=s, end_ms=e)
            withdrawals = await client.fetch_withdraw_history(start_ms=s, end_ms=e)
            raw["deposits"].extend(deposits)
            raw["withdrawals"].extend(withdrawals)
            normalized.extend(binance.normalize_deposit(d) for d in deposits)
            normalized.extend(binance.normalize_withdrawal(w) for w in withdrawals)
    except binance.BinanceError as exc:
        connection.status = ConnectionStatus.ERROR
        connection.last_error = exc.message[:1024]
        await db.commit()
        raise

    snapshot = FinancialSnapshot(
        user_id=connection.user_id,
        connection_id=connection.id,
        source=ConnectionSource.BINANCE.value,
        period_start=start,
        period_end=end,
        raw_data=raw,
        normalized_transactions=normalized,
    )
    db.add(snapshot)

    connection.last_synced_at = datetime.utcnow()
    connection.status = ConnectionStatus.ACTIVE
    connection.last_error = None

    await db.commit()
    await db.refresh(snapshot)
    return snapshot


def _chunk_ms(start_ms: int, end_ms: int, *, days: int) -> list[tuple[int, int]]:
    """Split [start_ms, end_ms] into windows of at most `days` days each."""
    window_ms = days * 24 * 60 * 60 * 1000
    chunks: list[tuple[int, int]] = []
    cursor = start_ms
    while cursor < end_ms:
        chunk_end = min(cursor + window_ms, end_ms)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end
    return chunks


async def sync_connection(
    db: AsyncSession,
    *,
    connection: DataConnection,
    months: int = 6,
) -> FinancialSnapshot:
    """Dispatch sync based on connection.source."""
    if connection.source == ConnectionSource.MONO:
        return await sync_mono_connection(db, connection=connection, months=months)
    if connection.source == ConnectionSource.WALLET_ONCHAIN:
        return await sync_wallet_connection(db, connection=connection, months=months)
    if connection.source == ConnectionSource.BINANCE:
        return await sync_binance_connection(db, connection=connection, months=months)
    raise ValueError(f"Sync not implemented for source {connection.source}")
