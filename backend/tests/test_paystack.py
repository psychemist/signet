from __future__ import annotations

import hashlib
import hmac

from pydantic import SecretStr

from app.core.config import get_settings
from app.services import paystack


def test_signature_round_trip() -> None:
    """A signature we generate must verify True."""
    settings = get_settings()
    settings.paystack_secret_key = SecretStr("sk_test_abc123")
    body = b'{"event":"charge.success","data":{"reference":"r-1"}}'
    expected = hmac.new(
        b"sk_test_abc123", body, hashlib.sha512
    ).hexdigest()
    assert paystack.verify_webhook_signature(
        raw_body=body, signature_header=expected
    )


def test_signature_rejects_tampered_body() -> None:
    settings = get_settings()
    settings.paystack_secret_key = SecretStr("sk_test_abc123")
    body = b'{"event":"charge.success"}'
    sig = hmac.new(b"sk_test_abc123", body, hashlib.sha512).hexdigest()
    assert not paystack.verify_webhook_signature(
        raw_body=b'{"event":"charge.failed"}', signature_header=sig
    )


def test_signature_rejects_missing_header() -> None:
    settings = get_settings()
    settings.paystack_secret_key = SecretStr("sk_test_abc123")
    assert not paystack.verify_webhook_signature(
        raw_body=b"{}", signature_header=None
    )


def test_signature_rejects_when_key_unset() -> None:
    settings = get_settings()
    settings.paystack_secret_key = SecretStr("")
    assert not paystack.verify_webhook_signature(
        raw_body=b"{}", signature_header="abc"
    )


def test_generate_reference_format() -> None:
    ref = paystack.generate_reference(prefix="signet")
    assert ref.startswith("signet-")
    # Paystack allows alphanumerics + - . =
    assert all(c.isalnum() or c in {"-", ".", "="} for c in ref)
