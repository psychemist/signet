from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, CurrentUserDep
from app.models import User
from app.schemas.connection import (
    BinanceConnectRequest,
    ConnectionList,
    ConnectionPublic,
    MonoExchangeRequest,
    SyncResult,
)
from app.services import binance as binance_svc
from app.services import connections as connections_svc
from app.services import mono as mono_svc
from app.services import onchain as onchain_svc
from app.services.users import get_or_create_user

router = APIRouter(prefix="/connections", tags=["connections"])


async def _resolve_user(db: AsyncSession, current: CurrentUser) -> User:
    email_raw = current.raw_payload.get("email")
    email: str | None = email_raw if isinstance(email_raw, str) else None
    return await get_or_create_user(db, clerk_user_id=current.clerk_user_id, email=email)


@router.post(
    "/mono/exchange",
    response_model=ConnectionPublic,
    status_code=status.HTTP_201_CREATED,
)
async def exchange_mono_code(
    payload: MonoExchangeRequest,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ConnectionPublic:
    """Exchange a Mono Connect widget code for a persistent account_id."""
    user = await _resolve_user(db, current)
    try:
        connection = await connections_svc.create_mono_connection(
            db, user_id=user.id, code=payload.code
        )
    except mono_svc.MonoError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Mono exchange failed: {exc.message}",
        ) from exc
    return ConnectionPublic.model_validate(connection)


@router.post(
    "/binance",
    response_model=ConnectionPublic,
    status_code=status.HTTP_201_CREATED,
)
async def connect_binance(
    payload: BinanceConnectRequest,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ConnectionPublic:
    """Verify a read-only Binance API key + secret and persist the connection.

    Credentials are encrypted at rest via Fernet before being stored.
    """
    user = await _resolve_user(db, current)
    try:
        connection = await connections_svc.create_binance_connection(
            db, user_id=user.id, api_key=payload.api_key, secret=payload.secret
        )
    except binance_svc.BinanceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Binance verification failed: {exc.message}",
        ) from exc
    return ConnectionPublic.model_validate(connection)


@router.get("", response_model=ConnectionList)
async def list_my_connections(
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ConnectionList:
    user = await _resolve_user(db, current)
    rows = await connections_svc.list_connections(db, user_id=user.id)
    return ConnectionList(items=[ConnectionPublic.model_validate(r) for r in rows])


@router.post("/{connection_id}/sync", response_model=SyncResult)
async def sync_connection(
    connection_id: UUID,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SyncResult:
    user = await _resolve_user(db, current)
    connection = await connections_svc.get_user_connection(
        db, user_id=user.id, connection_id=connection_id
    )
    if connection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")

    try:
        snapshot = await connections_svc.sync_connection(db, connection=connection)
    except mono_svc.MonoError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Mono sync failed: {exc.message}",
        ) from exc
    except onchain_svc.OnChainError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"On-chain sync failed: {exc.message}",
        ) from exc
    except binance_svc.BinanceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Binance sync failed: {exc.message}",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    return SyncResult(
        connection_id=connection.id,
        transactions_pulled=len(snapshot.normalized_transactions),
        snapshot_id=snapshot.id,
    )
