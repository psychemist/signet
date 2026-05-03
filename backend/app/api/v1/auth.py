from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUserDep
from app.schemas.user import UserPublic
from app.services.users import get_or_create_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=UserPublic)
async def me(
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserPublic:
    """Return (and lazily create) the local user record for the caller."""
    email_raw = current.raw_payload.get("email")
    email: str | None = email_raw if isinstance(email_raw, str) else None
    user = await get_or_create_user(db, clerk_user_id=current.clerk_user_id, email=email)
    return UserPublic.model_validate(user)
