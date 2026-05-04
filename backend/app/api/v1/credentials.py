from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.did import decode_ed25519_did_key
from app.core.security import CurrentUser, CurrentUserDep
from app.models import IssuedCredential, User
from app.schemas.credentials import (
    CredentialIssueRequest,
    CredentialList,
    CredentialPublic,
    CredentialVerifyRequest,
    CredentialVerifyResponse,
    IssuerInfo,
)
from app.services import credentials as cred_svc
from app.services import scoring as scoring_svc
from app.services.users import get_or_create_user

router = APIRouter(prefix="/credentials", tags=["credentials"])


def _to_public(row: IssuedCredential) -> CredentialPublic:
    now = datetime.now(UTC)
    is_expired = row.expires_at < now
    return CredentialPublic.model_validate(
        {
            "id": row.id,
            "issuer_did": row.issuer_did,
            "holder_did": row.holder_did,
            "jwt": row.jwt,
            "vc_payload": row.vc_payload,
            "issued_at": row.issued_at,
            "expires_at": row.expires_at,
            "revoked_at": row.revoked_at,
            "is_expired": is_expired,
            "is_active": (row.revoked_at is None) and (not is_expired),
        }
    )


async def _resolve_user(db: AsyncSession, current: CurrentUser) -> User:
    email_raw = current.raw_payload.get("email")
    email: str | None = email_raw if isinstance(email_raw, str) else None
    return await get_or_create_user(
        db, clerk_user_id=current.clerk_user_id, email=email
    )


@router.get("/issuer", response_model=IssuerInfo)
async def issuer_info() -> IssuerInfo:
    """Public — used by external verifiers to confirm Signet's issuer DID."""
    try:
        did = cred_svc.issuer_did()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return IssuerInfo(
        did=did,
        algorithm="EdDSA",
        credential_validity_days=settings.credential_validity_days,
    )


@router.post(
    "/issue",
    response_model=CredentialPublic,
    status_code=status.HTTP_201_CREATED,
)
async def issue(
    body: CredentialIssueRequest,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CredentialPublic:
    """Issue a SignetTrustScore VC for the user's latest score."""
    try:
        decode_ed25519_did_key(body.holder_did)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid holder DID: {exc}",
        ) from exc

    user = await _resolve_user(db, current)
    score = await scoring_svc.latest_score(db, user_id=user.id)
    if score is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No trust score yet — POST /v1/score/compute first.",
        )

    try:
        result = await cred_svc.issue_trust_score_credential(
            db, user=user, score=score, holder_did=body.holder_did
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return _to_public(result.record)


@router.get("", response_model=CredentialList)
async def list_credentials(
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CredentialList:
    user = await _resolve_user(db, current)
    rows = await cred_svc.list_for_user(db, user_id=user.id)
    return CredentialList(items=[_to_public(r) for r in rows])


@router.get("/{credential_id}", response_model=CredentialPublic)
async def get_credential(
    credential_id: UUID,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CredentialPublic:
    user = await _resolve_user(db, current)
    row = await cred_svc.get_for_user(
        db, user_id=user.id, credential_id=credential_id
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return _to_public(row)


@router.post("/{credential_id}/revoke", response_model=CredentialPublic)
async def revoke(
    credential_id: UUID,
    current: CurrentUserDep,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CredentialPublic:
    user = await _resolve_user(db, current)
    row = await cred_svc.revoke_for_user(
        db, user_id=user.id, credential_id=credential_id
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return _to_public(row)


@router.post("/verify", response_model=CredentialVerifyResponse)
async def verify(
    body: CredentialVerifyRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CredentialVerifyResponse:
    """Public — anyone can post a JWT-VC and get a verification result.

    No auth: this is the verifier-facing surface. Until the public verifier
    portal lands (Phase 4B, blocked on domain), this is how third parties
    check a Signet credential.
    """
    result = await cred_svc.verify_credential_jwt(db, token=body.jwt)
    return CredentialVerifyResponse(
        valid=result.valid,
        reason=result.reason,
        issuer=result.issuer,
        holder=result.holder,
        expires_at=result.expires_at,
        revoked=result.revoked,
        payload=result.payload,
    )
