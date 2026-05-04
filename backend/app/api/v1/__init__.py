from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    auth,
    connections,
    credentials,
    pack,
    score,
    wallets,
    webhooks,
)

api_router: APIRouter = APIRouter(prefix="/v1")
api_router.include_router(auth.router)
api_router.include_router(connections.router)
api_router.include_router(credentials.router)
api_router.include_router(pack.router)
api_router.include_router(score.router)
api_router.include_router(wallets.router)
api_router.include_router(webhooks.router)

__all__ = ["api_router"]
