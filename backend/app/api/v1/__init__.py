from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import auth

api_router: APIRouter = APIRouter(prefix="/v1")
api_router.include_router(auth.router)

__all__ = ["api_router"]
