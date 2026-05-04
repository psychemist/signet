"""Paystack client for transaction initialization, verification, and webhook auth.

Reference: https://paystack.com/docs/api/transaction/

  POST /transaction/initialize
    body: {email, amount (int, kobo), reference, callback_url, currency, metadata}
    response.data: {authorization_url, access_code, reference}

  GET /transaction/verify/{reference}
    response.data: {status: "success"|"failed"|..., reference, amount, currency,
                    paid_at, customer, ...}

  Webhook signature: HMAC-SHA512 of the raw request body using the secret key,
  compared in constant time against the `x-paystack-signature` header.
  Successful charge event: `charge.success`.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Any, Final

import httpx

from app.core.config import get_settings

PAYSTACK_BASE_URL: Final[str] = "https://api.paystack.co"
DEFAULT_TIMEOUT_SECS: Final[float] = 20.0


class PaystackError(Exception):
    def __init__(
        self,
        status_code: int,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"Paystack {status_code}: {message}")
        self.status_code = status_code
        self.message = message
        self.payload = payload or {}


def _secret_key() -> str:
    key = get_settings().paystack_secret_key.get_secret_value()
    if not key:
        raise PaystackError(503, "Paystack not configured: set PAYSTACK_SECRET_KEY")
    return key


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {_secret_key()}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def generate_reference(prefix: str = "signet") -> str:
    """Paystack allows -, ., =, and alphanumerics in references."""
    return f"{prefix}-{secrets.token_urlsafe(12).replace('_', '-')}"


async def initialize_transaction(
    *,
    email: str,
    amount_minor: int,
    reference: str,
    callback_url: str,
    currency: str = "NGN",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Initialize a Paystack transaction. `amount_minor` is kobo for NGN."""
    body: dict[str, Any] = {
        "email": email,
        "amount": amount_minor,
        "reference": reference,
        "callback_url": callback_url,
        "currency": currency,
    }
    if metadata is not None:
        body["metadata"] = metadata

    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECS) as client:
        response = await client.post(
            f"{PAYSTACK_BASE_URL}/transaction/initialize",
            headers=_headers(),
            json=body,
        )

    payload = _safe_json(response)
    if response.status_code >= 400 or not payload.get("status"):
        raise PaystackError(
            response.status_code,
            str(payload.get("message", "initialize failed")),
            payload,
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PaystackError(502, "Paystack initialize: missing data object", payload)
    return data


async def verify_transaction(reference: str) -> dict[str, Any]:
    """GET /transaction/verify/{reference}. Returns the `data` object."""
    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECS) as client:
        response = await client.get(
            f"{PAYSTACK_BASE_URL}/transaction/verify/{reference}",
            headers=_headers(),
        )

    payload = _safe_json(response)
    if response.status_code >= 400 or not payload.get("status"):
        raise PaystackError(
            response.status_code,
            str(payload.get("message", "verify failed")),
            payload,
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PaystackError(502, "Paystack verify: missing data object", payload)
    return data


def verify_webhook_signature(*, raw_body: bytes, signature_header: str | None) -> bool:
    """Constant-time check of x-paystack-signature against HMAC-SHA512 of body.

    Returns False on missing header, mis-formatted signature, or missing key.
    Callers must reject the request with 401 on a False return.
    """
    if not signature_header:
        return False
    secret = get_settings().paystack_secret_key.get_secret_value()
    if not secret:
        return False
    expected = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha512,
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {"message": response.text}
    return body if isinstance(body, dict) else {"message": str(body)}
