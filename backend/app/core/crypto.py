"""Envelope encryption helpers for user-supplied secrets at rest.

We persist exchange API keys (Binance, Luno) and OAuth refresh tokens
(Coinbase) inside `data_connections.credentials_encrypted` as a
versioned envelope:

    {"v": 1, "ciphertext": "<fernet-token>"}

Why Fernet (AES-128-CBC + HMAC-SHA256, with timestamp): it's standardized,
authenticated, and ships in `cryptography` which is already a transitive
dep. We expect to graduate to KMS-backed envelope encryption in Phase 5.

Generate a key for production with:

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""
from __future__ import annotations

import json
from typing import Any, Final

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

ENVELOPE_VERSION: Final[int] = 1


class CryptoError(Exception):
    """Raised when encryption/decryption fails."""


_fernet_singleton: Fernet | None = None


def _fernet() -> Fernet:
    global _fernet_singleton
    if _fernet_singleton is None:
        key = get_settings().backend_encryption_key.get_secret_value()
        if not key:
            raise CryptoError("BACKEND_ENCRYPTION_KEY is not set")
        try:
            _fernet_singleton = Fernet(key.encode())
        except (ValueError, TypeError) as exc:
            raise CryptoError(
                "BACKEND_ENCRYPTION_KEY is not a valid Fernet key (32-byte url-safe base64)"
            ) from exc
    return _fernet_singleton


def encrypt_json(data: dict[str, Any]) -> dict[str, Any]:
    """Encrypt a JSON-serializable dict into a versioned envelope."""
    plaintext = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    token = _fernet().encrypt(plaintext).decode("ascii")
    return {"v": ENVELOPE_VERSION, "ciphertext": token}


def decrypt_json(envelope: dict[str, Any]) -> dict[str, Any]:
    """Decrypt and parse a versioned envelope produced by `encrypt_json`."""
    if not isinstance(envelope, dict):
        raise CryptoError("Envelope must be a dict")
    version = envelope.get("v")
    if version != ENVELOPE_VERSION:
        raise CryptoError(f"Unsupported envelope version: {version!r}")
    token = envelope.get("ciphertext")
    if not isinstance(token, str) or not token:
        raise CryptoError("Envelope missing ciphertext")
    try:
        plaintext = _fernet().decrypt(token.encode("ascii"))
    except InvalidToken as exc:
        raise CryptoError("Decryption failed (key mismatch or tampered token)") from exc
    try:
        result = json.loads(plaintext.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise CryptoError("Decrypted payload is not valid JSON") from exc
    if not isinstance(result, dict):
        raise CryptoError("Decrypted payload is not a JSON object")
    return result
