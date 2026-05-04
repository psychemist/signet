from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import CurrentUser, CurrentUserDep
from app.models import PackStatus, User
from app.schemas.pack import PackList, PackPublic, PackPurchaseRequest
from app.services import packs as packs_svc
from app.services import paystack as paystack_svc
from app.services.users import get_or_create_user

router = APIRouter(prefix="/pack", tags=["pack"])


async def _resolve_user(db: AsyncSession, current: CurrentUser) -> User:
    email_raw = current.raw_payload.get("email")
    email: str | None = email_raw if isinstance(email_raw, str) else None
    return await get_or_create_user(db, clerk_user_id=current.clerk_user_id, email=email)


@router.post(
    "/purchase",
    response_model=PackPublic,
    status_code=status.HTTP_201_CREATED,
)
async def purchase(
    payload: PackPurchaseRequest,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PackPublic:
    user = await _resolve_user(db, current)
    if payload.trip_end < payload.trip_start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="trip_end must be on or after trip_start",
        )
    callback_url = f"{settings.frontend_origin.rstrip('/')}/pack/return"
    try:
        pack = await packs_svc.purchase(
            db,
            user=user,
            visa_type=payload.visa_type,
            travel_purpose=payload.travel_purpose,
            target_country=payload.target_country,
            trip_start=payload.trip_start,
            trip_end=payload.trip_end,
            callback_url=callback_url,
        )
    except packs_svc.PackError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except paystack_svc.PaystackError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Paystack initialize failed: {exc.message}",
        ) from exc
    return PackPublic.model_validate(pack)


@router.get("", response_model=PackList)
async def list_my_packs(
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PackList:
    user = await _resolve_user(db, current)
    rows = await packs_svc.list_user_packs(db, user_id=user.id)
    return PackList(items=[PackPublic.model_validate(r) for r in rows])


@router.get("/{pack_id}", response_model=PackPublic)
async def get_pack(
    pack_id: UUID,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PackPublic:
    user = await _resolve_user(db, current)
    pack = await packs_svc.get_user_pack(db, user_id=user.id, pack_id=pack_id)
    if pack is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pack not found")
    return PackPublic.model_validate(pack)


@router.get("/{pack_id}/download")
async def download_pack(
    pack_id: UUID,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    user = await _resolve_user(db, current)
    pack = await packs_svc.get_user_pack(db, user_id=user.id, pack_id=pack_id)
    if pack is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pack not found")
    if pack.status != PackStatus.READY or pack.pdf_bytes is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Pack is not ready for download (status={pack.status.value})",
        )
    filename = f"signet-{pack.visa_type.value}-{pack.id}.pdf"
    return Response(
        content=pack.pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
