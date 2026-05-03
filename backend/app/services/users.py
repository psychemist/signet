from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User


async def get_or_create_user(
    db: AsyncSession,
    *,
    clerk_user_id: str,
    email: str | None = None,
) -> User:
    """Find a user by Clerk ID, creating a row on first sight.

    Called from any authenticated endpoint to make sure local user state
    exists before relating other rows to it.
    """
    stmt = select(User).where(User.clerk_user_id == clerk_user_id)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if user is not None:
        if email and user.email != email:
            user.email = email
            await db.commit()
            await db.refresh(user)
        return user

    user = User(clerk_user_id=clerk_user_id, email=email)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user
