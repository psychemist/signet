"""W3C Verifiable Credential issuance + verification.

We use the JWT-VC encoding (W3C VC Data Model 1.1 §6.3.1) — the credential
is the payload of a compact JWS, signed with EdDSA over our issuer's
Ed25519 key. Both issuer and (current) holder DIDs are `did:key`, which
keeps the system fully self-contained — verification only needs the JWT
plus the resolver in `app.core.did`. No DNS, no domain, no on-chain
registry required.

Why JWT-VC over Linked-Data Proofs:
- Smaller, easier to render in plain HTTP demos
- Native verification path with `pyjwt[crypto]`
- Maps 1:1 onto presentation flows (VP-JWT) we'll add in Phase 4B

The VC payload itself follows the W3C v1.1 context. We deliberately do not
embed the full credentialStatus list in-band; revocation is enforced by
the verify endpoint via a DB lookup on `jti` (the credential row id).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, cast
from uuid import UUID, uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.did import (
    decode_ed25519_did_key,
    did_key_verification_method,
    encode_ed25519_did_key,
)
from app.models import IssuedCredential, TrustScore, User

VC_CONTEXT: Final[list[str]] = [
    "https://www.w3.org/2018/credentials/v1",
    "https://signet.trust/contexts/trust-score/v1",
]
VC_TYPE: Final[list[str]] = ["VerifiableCredential", "SignetTrustScore"]
JWT_ALG: Final[str] = "EdDSA"


# --------------------------------------------------------------------------- #
# Issuer key handling
# --------------------------------------------------------------------------- #

_issuer_cache: tuple[Ed25519PrivateKey, str] | None = None


def _load_issuer() -> tuple[Ed25519PrivateKey, str]:
    """Load the issuer Ed25519 key from settings, derive its did:key.

    Cached for process lifetime — the key is stable and reading PEM on every
    issuance is wasteful.
    """
    global _issuer_cache
    if _issuer_cache is not None:
        return _issuer_cache
    pem = settings.signet_issuer_private_key.get_secret_value().encode("utf-8")
    if not pem.strip():
        raise RuntimeError(
            "SIGNET_ISSUER_PRIVATE_KEY is unset — cannot issue credentials. "
            "Generate one with the snippet in app/core/config.py."
        )
    loaded = load_pem_private_key(pem, password=None)
    if not isinstance(loaded, Ed25519PrivateKey):
        raise RuntimeError(
            "SIGNET_ISSUER_PRIVATE_KEY must be an Ed25519 PKCS8 PEM."
        )
    issuer_did = encode_ed25519_did_key(loaded.public_key())
    _issuer_cache = (loaded, issuer_did)
    return _issuer_cache


def issuer_did() -> str:
    """Public — exposed via /v1/credentials/issuer for verifier discovery."""
    _, did = _load_issuer()
    return did


# --------------------------------------------------------------------------- #
# Issuance
# --------------------------------------------------------------------------- #


def _trust_score_to_subject(score: TrustScore, holder_did: str) -> dict[str, Any]:
    return {
        "id": holder_did,
        "trustScore": {
            "score": score.score,
            "tier": score.tier,
            "modelVersion": score.model_version,
            "computedAt": score.computed_at.isoformat(),
            "fxDate": score.fx_date.isoformat() if score.fx_date else None,
            "signals": score.signals,
            "redFlags": score.red_flags,
        },
    }


def _build_vc_payload(
    *,
    credential_id: UUID,
    issuer_did_str: str,
    holder_did: str,
    issued_at: datetime,
    expires_at: datetime,
    score: TrustScore,
) -> dict[str, Any]:
    return {
        "@context": VC_CONTEXT,
        "id": f"urn:uuid:{credential_id}",
        "type": VC_TYPE,
        "issuer": issuer_did_str,
        "issuanceDate": issued_at.isoformat().replace("+00:00", "Z"),
        "expirationDate": expires_at.isoformat().replace("+00:00", "Z"),
        "credentialSubject": _trust_score_to_subject(score, holder_did),
    }


def _sign_vc_jwt(
    *,
    private_key: Ed25519PrivateKey,
    issuer_did_str: str,
    holder_did: str,
    issued_at: datetime,
    expires_at: datetime,
    credential_id: UUID,
    vc_payload: dict[str, Any],
) -> str:
    """Encode the VC as a compact JWS per W3C VC-JWT (§6.3.1).

    Top-level JWT claims (iss, sub, nbf, exp, jti) are duplicated with the
    embedded `vc` claim — verifiers may check either, and the spec prefers
    both being consistent.
    """
    headers = {
        "alg": JWT_ALG,
        "typ": "JWT",
        "kid": did_key_verification_method(issuer_did_str),
    }
    claims: dict[str, Any] = {
        "iss": issuer_did_str,
        "sub": holder_did,
        "nbf": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": f"urn:uuid:{credential_id}",
        "vc": vc_payload,
    }
    return jwt.encode(claims, private_key, algorithm=JWT_ALG, headers=headers)


@dataclass(frozen=True, slots=True)
class IssuanceResult:
    record: IssuedCredential
    jwt: str
    vc_payload: dict[str, Any]


async def issue_trust_score_credential(
    db: AsyncSession,
    *,
    user: User,
    score: TrustScore,
    holder_did: str,
) -> IssuanceResult:
    """Issue a SignetTrustScore VC binding the score to the holder DID."""
    # Validate the holder DID is a well-formed Ed25519 did:key.
    decode_ed25519_did_key(holder_did)

    private_key, issuer_did_str = _load_issuer()
    credential_id = uuid4()
    issued_at = datetime.now(UTC).replace(microsecond=0)
    expires_at = issued_at + timedelta(days=settings.credential_validity_days)

    vc_payload = _build_vc_payload(
        credential_id=credential_id,
        issuer_did_str=issuer_did_str,
        holder_did=holder_did,
        issued_at=issued_at,
        expires_at=expires_at,
        score=score,
    )
    token = _sign_vc_jwt(
        private_key=private_key,
        issuer_did_str=issuer_did_str,
        holder_did=holder_did,
        issued_at=issued_at,
        expires_at=expires_at,
        credential_id=credential_id,
        vc_payload=vc_payload,
    )

    record = IssuedCredential(
        id=credential_id,
        user_id=user.id,
        trust_score_id=score.id,
        issuer_did=issuer_did_str,
        holder_did=holder_did,
        jwt=token,
        vc_payload=vc_payload,
        issued_at=issued_at,
        expires_at=expires_at,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return IssuanceResult(record=record, jwt=token, vc_payload=vc_payload)


# --------------------------------------------------------------------------- #
# Verification
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class VerificationResult:
    valid: bool
    reason: str | None
    issuer: str | None
    holder: str | None
    expires_at: datetime | None
    revoked: bool
    payload: dict[str, Any] | None


def _resolve_issuer_public_key(unverified_header: dict[str, Any]) -> Ed25519PublicKey:
    """Pull the issuer key from the JWT `kid`.

    `kid` is `did:key:zXYZ#zXYZ` per spec — the part before `#` is the DID.
    Resolving it gives us the Ed25519 public key without any external lookup.
    """
    kid = unverified_header.get("kid")
    if not isinstance(kid, str):
        raise jwt.InvalidTokenError("Missing 'kid' header")
    issuer_did_str = kid.split("#", 1)[0]
    return decode_ed25519_did_key(issuer_did_str)


async def verify_credential_jwt(
    db: AsyncSession, *, token: str
) -> VerificationResult:
    """Verify a SignetTrustScore JWT-VC. Pure function w.r.t. the JWT —
    additionally checks our revocation table by `jti`."""
    try:
        unverified_header: dict[str, Any] = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        return VerificationResult(
            valid=False, reason=f"Malformed JWT header: {exc}",
            issuer=None, holder=None, expires_at=None, revoked=False, payload=None,
        )

    if unverified_header.get("alg") != JWT_ALG:
        return VerificationResult(
            valid=False,
            reason=f"Unexpected algorithm — only {JWT_ALG} is accepted",
            issuer=None, holder=None, expires_at=None, revoked=False, payload=None,
        )

    try:
        public_key = _resolve_issuer_public_key(unverified_header)
    except (jwt.InvalidTokenError, ValueError) as exc:
        return VerificationResult(
            valid=False, reason=f"Cannot resolve issuer key: {exc}",
            issuer=None, holder=None, expires_at=None, revoked=False, payload=None,
        )

    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            public_key,
            algorithms=[JWT_ALG],
            options={"require": ["iss", "sub", "exp", "nbf", "jti"]},
        )
    except jwt.ExpiredSignatureError:
        return VerificationResult(
            valid=False, reason="Credential expired",
            issuer=None, holder=None, expires_at=None, revoked=False, payload=None,
        )
    except jwt.PyJWTError as exc:
        return VerificationResult(
            valid=False, reason=f"Signature/claims invalid: {exc}",
            issuer=None, holder=None, expires_at=None, revoked=False, payload=None,
        )

    # Check our revocation table by jti.
    jti = cast(str, claims["jti"])
    if jti.startswith("urn:uuid:"):
        try:
            cred_uuid = UUID(jti.removeprefix("urn:uuid:"))
        except ValueError:
            cred_uuid = None
    else:
        cred_uuid = None

    revoked = False
    if cred_uuid is not None:
        stmt = select(IssuedCredential).where(IssuedCredential.id == cred_uuid)
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is not None and row.revoked_at is not None:
            revoked = True

    if revoked:
        return VerificationResult(
            valid=False, reason="Credential has been revoked",
            issuer=cast(str, claims.get("iss")),
            holder=cast(str, claims.get("sub")),
            expires_at=datetime.fromtimestamp(int(claims["exp"]), tz=UTC),
            revoked=True,
            payload=claims.get("vc") if isinstance(claims.get("vc"), dict) else None,
        )

    vc_claim = claims.get("vc")
    return VerificationResult(
        valid=True, reason=None,
        issuer=cast(str, claims["iss"]),
        holder=cast(str, claims["sub"]),
        expires_at=datetime.fromtimestamp(int(claims["exp"]), tz=UTC),
        revoked=False,
        payload=vc_claim if isinstance(vc_claim, dict) else None,
    )


# --------------------------------------------------------------------------- #
# Listing / lookup
# --------------------------------------------------------------------------- #


async def list_for_user(
    db: AsyncSession, *, user_id: UUID
) -> list[IssuedCredential]:
    stmt = (
        select(IssuedCredential)
        .where(IssuedCredential.user_id == user_id)
        .order_by(IssuedCredential.issued_at.desc())
    )
    return list((await db.execute(stmt)).scalars().all())


async def get_for_user(
    db: AsyncSession, *, user_id: UUID, credential_id: UUID
) -> IssuedCredential | None:
    stmt = select(IssuedCredential).where(
        IssuedCredential.id == credential_id,
        IssuedCredential.user_id == user_id,
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def revoke_for_user(
    db: AsyncSession, *, user_id: UUID, credential_id: UUID
) -> IssuedCredential | None:
    record = await get_for_user(
        db, user_id=user_id, credential_id=credential_id
    )
    if record is None or record.revoked_at is not None:
        return record
    record.revoked_at = datetime.now(UTC).replace(microsecond=0)
    await db.commit()
    await db.refresh(record)
    return record
