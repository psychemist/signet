from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, CurrentUserDep
from app.models import User
from app.schemas.score import TrustScorePublic
from app.services import scoring as scoring_svc
from app.services.users import get_or_create_user

router = APIRouter(prefix="/score", tags=["score"])


async def _resolve_user(db: AsyncSession, current: CurrentUser) -> User:
    email_raw = current.raw_payload.get("email")
    email: str | None = email_raw if isinstance(email_raw, str) else None
    return await get_or_create_user(db, clerk_user_id=current.clerk_user_id, email=email)


@router.post(
    "/compute",
    response_model=TrustScorePublic,
    status_code=status.HTTP_201_CREATED,
)
async def compute(
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TrustScorePublic:
    """Compute a fresh trust score from the user's latest snapshots."""
    user = await _resolve_user(db, current)
    row = await scoring_svc.compute_and_persist(db, user_id=user.id)
    return TrustScorePublic.model_validate(row)


@router.get("", response_model=TrustScorePublic)
async def latest(
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TrustScorePublic:
    user = await _resolve_user(db, current)
    row = await scoring_svc.latest_score(db, user_id=user.id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No trust score yet — POST /v1/score/compute first.",
        )
    return TrustScorePublic.model_validate(row)
