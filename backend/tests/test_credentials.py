"""Unit tests for did:key encoding and VC-JWT issuance/verification.

These do not touch the database — they exercise the pure-crypto paths
(`app.core.did`, signing, signature verification, expiry, kid resolution).
The DB-bound pieces (issuance persistence, revocation) are exercised
indirectly by the API integration tests.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core import did as did_mod
from app.services import credentials as cred_svc

# --------------------------------------------------------------------------- #
# did:key
# --------------------------------------------------------------------------- #


def test_did_key_roundtrip() -> None:
    sk = Ed25519PrivateKey.generate()
    pk = sk.public_key()
    did = did_mod.encode_ed25519_did_key(pk)
    assert did.startswith("did:key:z")

    resolved = did_mod.decode_ed25519_did_key(did)
    assert resolved.public_bytes_raw() == pk.public_bytes_raw()


def test_did_key_rejects_wrong_prefix() -> None:
    with pytest.raises(ValueError, match="did:key:"):
        did_mod.decode_ed25519_did_key("did:web:example.com")


def test_did_key_rejects_non_multibase() -> None:
    with pytest.raises(ValueError, match="multibase 'z'"):
        did_mod.decode_ed25519_did_key("did:key:Q123")


def test_did_key_rejects_wrong_multicodec() -> None:
    # Valid base58 but wrong leading bytes (not 0xed 0x01).
    import base58

    bogus = base58.b58encode(b"\x00\x00" + b"\x00" * 32).decode()
    with pytest.raises(ValueError, match="not Ed25519"):
        did_mod.decode_ed25519_did_key(f"did:key:z{bogus}")


def test_did_key_verification_method() -> None:
    sk = Ed25519PrivateKey.generate()
    did = did_mod.encode_ed25519_did_key(sk.public_key())
    vm = did_mod.did_key_verification_method(did)
    assert vm == f"{did}#{did.removeprefix('did:key:')}"


# --------------------------------------------------------------------------- #
# VC-JWT signing + verifying (pure path, no DB)
# --------------------------------------------------------------------------- #


def _make_jwt(
    *,
    issuer_sk: Ed25519PrivateKey,
    issuer_did: str,
    holder_did: str,
    issued_at: datetime,
    expires_at: datetime,
    extra_claims: dict[str, object] | None = None,
) -> str:
    credential_id = uuid4()
    claims: dict[str, object] = {
        "iss": issuer_did,
        "sub": holder_did,
        "nbf": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": f"urn:uuid:{credential_id}",
        "vc": {"@context": cred_svc.VC_CONTEXT, "type": cred_svc.VC_TYPE},
    }
    if extra_claims:
        claims.update(extra_claims)
    headers = {
        "alg": cred_svc.JWT_ALG,
        "typ": "JWT",
        "kid": did_mod.did_key_verification_method(issuer_did),
    }
    return jwt.encode(
        claims, issuer_sk, algorithm=cred_svc.JWT_ALG, headers=headers
    )


def test_vc_jwt_verifies_with_kid_resolution() -> None:
    sk = Ed25519PrivateKey.generate()
    issuer_did = did_mod.encode_ed25519_did_key(sk.public_key())
    holder_did = did_mod.encode_ed25519_did_key(
        Ed25519PrivateKey.generate().public_key()
    )
    now = datetime.now(UTC)
    token = _make_jwt(
        issuer_sk=sk,
        issuer_did=issuer_did,
        holder_did=holder_did,
        issued_at=now,
        expires_at=now + timedelta(days=90),
    )

    # Independently resolve and verify — same path the verify endpoint takes
    # before consulting the DB for revocation.
    header = jwt.get_unverified_header(token)
    pk = cred_svc._resolve_issuer_public_key(header)
    assert pk.public_bytes_raw() == sk.public_key().public_bytes_raw()

    decoded = jwt.decode(token, pk, algorithms=[cred_svc.JWT_ALG])
    assert decoded["iss"] == issuer_did
    assert decoded["sub"] == holder_did


def test_vc_jwt_rejects_tampered_payload() -> None:
    sk = Ed25519PrivateKey.generate()
    issuer_did = did_mod.encode_ed25519_did_key(sk.public_key())
    holder_did = did_mod.encode_ed25519_did_key(
        Ed25519PrivateKey.generate().public_key()
    )
    now = datetime.now(UTC)
    token = _make_jwt(
        issuer_sk=sk,
        issuer_did=issuer_did,
        holder_did=holder_did,
        issued_at=now,
        expires_at=now + timedelta(days=90),
    )

    # Flip a character in the payload segment.
    head, payload, sig = token.split(".")
    flipped = "A" if payload[0] != "A" else "B"
    tampered = f"{head}.{flipped}{payload[1:]}.{sig}"

    pk = sk.public_key()
    with pytest.raises(jwt.InvalidTokenError):
        jwt.decode(tampered, pk, algorithms=[cred_svc.JWT_ALG])


def test_vc_jwt_rejects_expired() -> None:
    sk = Ed25519PrivateKey.generate()
    issuer_did = did_mod.encode_ed25519_did_key(sk.public_key())
    holder_did = did_mod.encode_ed25519_did_key(
        Ed25519PrivateKey.generate().public_key()
    )
    now = datetime.now(UTC)
    token = _make_jwt(
        issuer_sk=sk,
        issuer_did=issuer_did,
        holder_did=holder_did,
        issued_at=now - timedelta(days=120),
        expires_at=now - timedelta(days=30),
    )

    with pytest.raises(jwt.ExpiredSignatureError):
        jwt.decode(token, sk.public_key(), algorithms=[cred_svc.JWT_ALG])


def test_vc_jwt_wrong_issuer_key_fails() -> None:
    real_sk = Ed25519PrivateKey.generate()
    other_pk = Ed25519PrivateKey.generate().public_key()
    issuer_did = did_mod.encode_ed25519_did_key(real_sk.public_key())
    holder_did = did_mod.encode_ed25519_did_key(
        Ed25519PrivateKey.generate().public_key()
    )
    now = datetime.now(UTC)
    token = _make_jwt(
        issuer_sk=real_sk,
        issuer_did=issuer_did,
        holder_did=holder_did,
        issued_at=now,
        expires_at=now + timedelta(days=90),
    )
    with pytest.raises(jwt.InvalidTokenError):
        jwt.decode(token, other_pk, algorithms=[cred_svc.JWT_ALG])


# --------------------------------------------------------------------------- #
# Issuer key loading
# --------------------------------------------------------------------------- #


def test_issuer_key_loads_from_pem(monkeypatch: pytest.MonkeyPatch) -> None:
    sk = Ed25519PrivateKey.generate()
    pem = sk.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()

    from pydantic import SecretStr

    from app.core.config import settings

    monkeypatch.setattr(settings, "signet_issuer_private_key", SecretStr(pem))
    # Reset module cache so the fresh key is read.
    monkeypatch.setattr(cred_svc, "_issuer_cache", None)

    did = cred_svc.issuer_did()
    assert did.startswith("did:key:z")

    # Same DID on second call (cached).
    assert cred_svc.issuer_did() == did


def test_issuer_unset_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import SecretStr

    from app.core.config import settings

    monkeypatch.setattr(settings, "signet_issuer_private_key", SecretStr(""))
    monkeypatch.setattr(cred_svc, "_issuer_cache", None)

    with pytest.raises(RuntimeError, match="SIGNET_ISSUER_PRIVATE_KEY"):
        cred_svc.issuer_did()
