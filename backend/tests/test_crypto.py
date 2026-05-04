from __future__ import annotations

import os

import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _set_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND_ENCRYPTION_KEY", Fernet.generate_key().decode())
    # Reset cached settings + fernet so each test sees the fresh key.
    from app.core import config, crypto

    config.get_settings.cache_clear()
    config.settings = config.get_settings()
    crypto._fernet_singleton = None  # type: ignore[attr-defined]


def test_round_trip_encrypts_and_decrypts() -> None:
    from app.core.crypto import decrypt_json, encrypt_json

    secret = {"api_key": "abc-key", "secret": "shh", "nested": {"x": 1}}
    envelope = encrypt_json(secret)
    assert envelope["v"] == 1
    assert isinstance(envelope["ciphertext"], str)
    assert envelope["ciphertext"] != "abc-key"

    out = decrypt_json(envelope)
    assert out == secret


def test_decrypt_rejects_bad_envelope() -> None:
    from app.core.crypto import CryptoError, decrypt_json

    with pytest.raises(CryptoError):
        decrypt_json({})
    with pytest.raises(CryptoError):
        decrypt_json({"v": 99, "ciphertext": "xx"})
    with pytest.raises(CryptoError):
        decrypt_json({"v": 1, "ciphertext": "not-a-real-token"})


def test_decrypt_rejects_wrong_key() -> None:
    from app.core import config, crypto
    from app.core.crypto import CryptoError, decrypt_json, encrypt_json

    envelope = encrypt_json({"api_key": "abc"})

    # Rotate the key without informing the cache → decryption must fail.
    new_key = Fernet.generate_key().decode()
    os.environ["BACKEND_ENCRYPTION_KEY"] = new_key
    config.get_settings.cache_clear()
    config.settings = config.get_settings()
    crypto._fernet_singleton = None  # type: ignore[attr-defined]

    with pytest.raises(CryptoError):
        decrypt_json(envelope)
