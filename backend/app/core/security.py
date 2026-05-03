from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

import httpx
from clerk_backend_api import Clerk
from clerk_backend_api.security.types import AuthenticateRequestOptions
from fastapi import Depends, HTTPException, Request, status

from app.core.config import settings

_clerk_sdk: Clerk | None = None


def _get_clerk() -> Clerk:
    """Lazy singleton — avoids constructing the SDK at import time."""
    global _clerk_sdk
    if _clerk_sdk is None:
        secret = settings.clerk_secret_key.get_secret_value()
        if not secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Auth not configured: set CLERK_SECRET_KEY",
            )
        _clerk_sdk = Clerk(bearer_auth=secret)
    return _clerk_sdk


@dataclass(frozen=True, slots=True)
class CurrentUser:
    """Authenticated identity extracted from a verified Clerk JWT."""

    clerk_user_id: str
    session_id: str | None
    raw_payload: dict[str, Any]


def _build_httpx_request(request: Request) -> httpx.Request:
    """Adapt a FastAPI Request into an httpx.Request the Clerk SDK can verify.

    The SDK only inspects URL + headers; body is irrelevant for bearer auth.
    """
    return httpx.Request(
        method=request.method,
        url=str(request.url),
        headers=dict(request.headers),
    )


async def get_current_user(request: Request) -> CurrentUser:
    sdk = _get_clerk()
    state = sdk.authenticate_request(
        _build_httpx_request(request),
        AuthenticateRequestOptions(
            authorized_parties=settings.clerk_authorized_parties,
        ),
    )

    if not state.is_signed_in:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=state.reason or "Unauthenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload: dict[str, Any] = state.payload or {}
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject claim",
        )

    sid_raw = payload.get("sid")
    sid: str | None = sid_raw if isinstance(sid_raw, str) else None

    return CurrentUser(
        clerk_user_id=sub,
        session_id=sid,
        raw_payload=payload,
    )


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
