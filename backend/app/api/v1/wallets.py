from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, CurrentUserDep
from app.models import User
from app.schemas.wallet import (
    NonceRequest,
    NonceResponse,
    VerifyRequest,
    WalletList,
    WalletPublic,
)
from app.services import wallets as wallets_svc
from app.services.users import get_or_create_user

router = APIRouter(prefix="/wallets", tags=["wallets"])


async def _resolve_user(db: AsyncSession, current: CurrentUser) -> User:
    email_raw = current.raw_payload.get("email")
    email: str | None = email_raw if isinstance(email_raw, str) else None
    return await get_or_create_user(db, clerk_user_id=current.clerk_user_id, email=email)


@router.post("/nonce", response_model=NonceResponse, status_code=status.HTTP_201_CREATED)
async def issue_nonce(
    payload: NonceRequest,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> NonceResponse:
    """Issue a SIWE message for the user to sign with their wallet."""
    user = await _resolve_user(db, current)
    try:
        row = await wallets_svc.create_nonce(
            db, user=user, address=payload.address, chain_id=payload.chain_id
        )
    except wallets_svc.WalletVerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return NonceResponse(nonce=row.nonce, message=row.message, expires_at=row.expires_at)


@router.post("/verify", response_model=WalletPublic)
async def verify_signature(
    payload: VerifyRequest,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WalletPublic:
    """Verify a SIWE signature; on success, persist a verified WalletAddress."""
    user = await _resolve_user(db, current)
    try:
        wallet = await wallets_svc.verify_and_link(
            db,
            user=user,
            address=payload.address,
            chain_id=payload.chain_id,
            message=payload.message,
            signature=payload.signature,
        )
    except wallets_svc.WalletVerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return WalletPublic.model_validate(wallet)


@router.get("", response_model=WalletList)
async def list_my_wallets(
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WalletList:
    user = await _resolve_user(db, current)
    rows = await wallets_svc.list_verified_wallets(db, user_id=user.id)
    return WalletList(items=[WalletPublic.model_validate(r) for r in rows])
