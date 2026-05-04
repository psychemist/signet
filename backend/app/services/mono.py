"""Mono.co API client.

Mono is the primary Nigerian bank-data integration. Access is via:
  - secret key in `mono-sec-key` header (NOT Bearer)
  - v2 base URL: https://api.withmono.com/v2
  - sandbox vs live is determined by the key, not the host

Income and statement endpoints are async — the GET kicks off processing and
the result arrives on a webhook (see app/api/v1/webhooks.py).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Final, Literal

import httpx

from app.core.config import settings

MONO_BASE_URL: Final[str] = "https://api.withmono.com/v2"
DEFAULT_TIMEOUT_SECS: Final[float] = 30.0
KOBO_PER_NGN: Final[int] = 100


class MonoError(Exception):
    """Raised when Mono returns a non-2xx response."""

    def __init__(
        self,
        status_code: int,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"Mono {status_code}: {message}")
        self.status_code = status_code
        self.message = message
        self.payload = payload or {}


def _format_mono_date(d: date) -> str:
    """Mono uses dd-mm-yyyy for query date filters."""
    return d.strftime("%d-%m-%Y")


def _headers() -> dict[str, str]:
    secret = settings.mono_secret_key.get_secret_value()
    if not secret:
        raise MonoError(503, "Mono not configured: set MONO_SECRET_KEY")
    return {
        "mono-sec-key": secret,
        "accept": "application/json",
        "Content-Type": "application/json",
    }


async def _request(
    method: Literal["GET", "POST"],
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    url = f"{MONO_BASE_URL}{path}"
    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECS) as client:
        response = await client.request(
            method=method,
            url=url,
            headers=_headers(),
            json=json_body,
            params=params,
        )

    try:
        body: dict[str, Any] = response.json()
    except ValueError:
        body = {"message": response.text}

    if response.status_code >= 400:
        message = str(body.get("message", "request failed"))
        raise MonoError(response.status_code, message, body)

    return body


async def exchange_code(code: str) -> str:
    """Exchange a Connect widget code for a persistent account_id.

    Endpoint: POST /v2/accounts/auth
    Returns the account_id (data.id) which is used in all subsequent calls.
    """
    body = await _request("POST", "/accounts/auth", json_body={"code": code})
    data = body.get("data") or {}
    account_id = data.get("id")
    if not isinstance(account_id, str) or not account_id:
        raise MonoError(502, "Mono /accounts/auth response missing data.id", body)
    return account_id


async def fetch_identity(account_id: str) -> dict[str, Any]:
    """GET /v2/accounts/{id}/identity — BVN/KYC for the connected account."""
    body = await _request("GET", f"/accounts/{account_id}/identity")
    data = body.get("data")
    if not isinstance(data, dict):
        raise MonoError(502, "Mono identity response missing data object", body)
    return data


async def fetch_transactions(
    account_id: str,
    *,
    start: date,
    end: date,
    page: int = 1,
    limit: int = 100,
    real_time: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """GET /v2/accounts/{id}/transactions — paginated transaction history.

    Returns (data, meta). Mono returns kobo amounts; callers should normalize.
    Pagination: caller iterates pages until meta.next is None.
    """
    params: dict[str, Any] = {
        "start": _format_mono_date(start),
        "end": _format_mono_date(end),
        "page": page,
        "limit": limit,
    }

    extra_headers: dict[str, str] = {"x-real-time": "true"} if real_time else {}

    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECS) as client:
        response = await client.get(
            f"{MONO_BASE_URL}/accounts/{account_id}/transactions",
            headers={**_headers(), **extra_headers},
            params=params,
        )

    try:
        body: dict[str, Any] = response.json()
    except ValueError:
        body = {"message": response.text}

    if response.status_code >= 400:
        raise MonoError(response.status_code, str(body.get("message", "fetch failed")), body)

    raw_data = body.get("data")
    data: list[dict[str, Any]] = raw_data if isinstance(raw_data, list) else []
    raw_meta = body.get("meta")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    return data, meta


async def fetch_all_transactions(
    account_id: str,
    *,
    months: int = 6,
    page_size: int = 100,
    max_pages: int = 50,
) -> list[dict[str, Any]]:
    """Convenience: page through transactions for the last N months.

    Hard cap on pages prevents runaway requests if pagination loops.
    """
    end = datetime.utcnow().date()
    start = end - timedelta(days=30 * months)
    all_records: list[dict[str, Any]] = []

    for page in range(1, max_pages + 1):
        records, meta = await fetch_transactions(
            account_id, start=start, end=end, page=page, limit=page_size
        )
        all_records.extend(records)
        if not meta.get("next"):
            break

    return all_records


async def request_income(account_id: str, *, period_months: int | None = None) -> dict[str, Any]:
    """GET /v2/accounts/{id}/income — kicks off async income analysis.

    The result is delivered via the `mono.events.account_income` webhook.
    The synchronous response is just an acknowledgement.
    """
    params: dict[str, Any] = {}
    if period_months is not None:
        params["period"] = period_months
    return await _request("GET", f"/accounts/{account_id}/income", params=params)


def normalize_transaction(record: dict[str, Any]) -> dict[str, Any]:
    """Normalize a raw Mono transaction into the shape used by FinancialSnapshot.

    Output shape:
        {
            "external_id": str,
            "date": "YYYY-MM-DD",
            "amount_minor": int,        # kobo (raw provider unit)
            "amount": float,            # NGN major unit (kobo / 100)
            "currency": "NGN",
            "type": "credit"|"debit",
            "narration": str,
            "category": str | None,
            "balance_minor": int | None,
            "source": "mono",
        }
    """
    raw_amount = record.get("amount")
    amount_minor: int = int(raw_amount) if isinstance(raw_amount, (int, float)) else 0

    raw_balance = record.get("balance")
    balance_minor: int | None = (
        int(raw_balance) if isinstance(raw_balance, (int, float)) else None
    )

    raw_date = record.get("date")
    if isinstance(raw_date, str):
        # Mono returns ISO 8601 like "2026-04-30T...Z" — keep just the date part.
        iso_date = raw_date[:10]
    else:
        iso_date = ""

    raw_type = record.get("type")
    txn_type: str = raw_type if raw_type in ("credit", "debit") else "unknown"

    return {
        "external_id": str(record.get("id", "")),
        "date": iso_date,
        "amount_minor": amount_minor,
        "amount": amount_minor / KOBO_PER_NGN,
        "currency": "NGN",
        "type": txn_type,
        "narration": str(record.get("narration", "")),
        "category": record.get("category"),
        "balance_minor": balance_minor,
        "source": "mono",
    }
