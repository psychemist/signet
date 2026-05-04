"""did:key encoding/decoding for Ed25519 keys.

Spec: https://w3c-ccg.github.io/did-method-key/

A did:key identifier for Ed25519 is:

    did:key:z<base58btc(multicodec_prefix || raw_public_key)>

Where:
- multicodec prefix for Ed25519 is the varint 0xed 0x01 (two bytes)
- raw public key is 32 bytes
- 'z' is the multibase prefix for base58btc

This module is intentionally dependency-light (just `base58` + `cryptography`).
We do *not* implement other key types — Ed25519 only, which keeps the
verification surface small and matches the issuer key we hold.
"""
from __future__ import annotations

import base58
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
)

# Multicodec varint for Ed25519 public key (registered code 0xed).
_ED25519_MULTICODEC: bytes = b"\xed\x01"

DID_KEY_PREFIX: str = "did:key:"


def encode_ed25519_did_key(public_key: Ed25519PublicKey) -> str:
    raw = public_key.public_bytes(
        encoding=Encoding.Raw, format=PublicFormat.Raw
    )
    if len(raw) != 32:
        raise ValueError(f"Ed25519 public key must be 32 bytes, got {len(raw)}")
    encoded = base58.b58encode(_ED25519_MULTICODEC + raw).decode("ascii")
    return f"{DID_KEY_PREFIX}z{encoded}"


def decode_ed25519_did_key(did: str) -> Ed25519PublicKey:
    """Resolve a did:key string to its Ed25519 public key.

    Raises ValueError on any malformed input (wrong prefix, wrong multibase,
    wrong multicodec, wrong key length). Callers should treat this as the
    authoritative validator for incoming holder DIDs.
    """
    if not did.startswith(DID_KEY_PREFIX):
        raise ValueError("DID must start with 'did:key:'")
    identifier = did[len(DID_KEY_PREFIX) :]
    if not identifier.startswith("z"):
        raise ValueError("did:key identifier must use multibase 'z' (base58btc)")
    try:
        decoded = base58.b58decode(identifier[1:])
    except ValueError as exc:
        raise ValueError(f"did:key identifier is not valid base58btc: {exc}") from exc
    if not decoded.startswith(_ED25519_MULTICODEC):
        raise ValueError(
            "did:key is not Ed25519 (multicodec prefix 0xed 0x01 missing)"
        )
    raw = decoded[len(_ED25519_MULTICODEC) :]
    if len(raw) != 32:
        raise ValueError(f"Ed25519 raw key must be 32 bytes, got {len(raw)}")
    return Ed25519PublicKey.from_public_bytes(raw)


def did_key_verification_method(did: str) -> str:
    """Return the canonical verification method id for a did:key.

    Per spec the fragment equals the identifier suffix, e.g.
    `did:key:zABC#zABC` — same key referenced as a verificationMethod.
    """
    if not did.startswith(DID_KEY_PREFIX):
        raise ValueError("DID must start with 'did:key:'")
    identifier = did[len(DID_KEY_PREFIX) :]
    return f"{did}#{identifier}"
