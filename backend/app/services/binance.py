"""Binance read-only API client.

Targeted at Nigerian users holding their own read-only API keys (Binance has
no OAuth2). NGN P2P was halted in March 2024, so the high-signal endpoints
for our market are: account balances, Binance Pay history (USDT salaries),
Convert history, deposits, withdrawals.

Auth: HMAC-SHA256 of the request query string (concatenated to body without
separator). Sent as `signature=<hex>` query param. The API key is sent in the
`X-MBX-APIKEY` header. Every signed request requires a `timestamp` (ms);
`recvWindow` is optional, default 5000 ms.

Heavy endpoints to budget for: `/sapi/v1/pay/transactions` (3000 UID weight),
`/sapi/v1/convert/tradeFlow` (3000 UID weight). One full pull burns roughly
half a minute of UID budget — cache aggressively at the snapshot layer.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from datetime import UTC, datetime
from typing import Any, Final, Literal
from urllib.parse import urlencode

import httpx

BINANCE_BASE_URL: Final[str] = "https://api.binance.com"
DEFAULT_TIMEOUT_SECS: Final[float] = 30.0
DEFAULT_RECV_WINDOW_MS: Final[int] = 5000
PAY_MAX_WINDOW_DAYS: Final[int] = 90
CONVERT_MAX_WINDOW_DAYS: Final[int] = 30
DEPOSIT_MAX_WINDOW_DAYS: Final[int] = 90


class BinanceError(Exception):
    """Raised on any Binance API failure (network, auth, signed-request error)."""

    def __init__(
        self,
        status_code: int,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"Binance {status_code}: {message}")
        self.status_code = status_code
        self.message = message
        self.payload = payload or {}


def _sign(params: dict[str, Any], secret: str) -> str:
    """HMAC-SHA256 over the URL-encoded query string."""
    query = urlencode(params, doseq=True)
    digest = hmac.new(secret.encode("utf-8"), query.encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()


class BinanceClient:
    """Per-request client carrying a single user's API key + secret."""

    def __init__(self, *, api_key: str, secret: str) -> None:
        if not api_key or not secret:
            raise BinanceError(400, "Binance api_key and secret are required")
        self._api_key = api_key
        self._secret = secret

    def _signed_params(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {
            "timestamp": int(time.time() * 1000),
            "recvWindow": DEFAULT_RECV_WINDOW_MS,
        }
        if extra:
            params.update(extra)
        params["signature"] = _sign(params, self._secret)
        return params

    async def _request(
        self,
        method: Literal["GET"],
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{BINANCE_BASE_URL}{path}"
        signed = self._signed_params(params)
        headers = {"X-MBX-APIKEY": self._api_key, "accept": "application/json"}

        async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECS) as client:
            response = await client.request(method, url, headers=headers, params=signed)

        try:
            body: Any = response.json()
        except ValueError:
            body = {"msg": response.text}

        if response.status_code >= 400:
            payload = body if isinstance(body, dict) else {"raw": body}
            msg = str(payload.get("msg") or payload.get("message") or "request failed")
            raise BinanceError(response.status_code, msg, payload)
        return body

    # ── Account ───────────────────────────────────────────────────────────────

    async def fetch_account(self) -> dict[str, Any]:
        """GET /api/v3/account — balances + permissions snapshot."""
        body = await self._request("GET", "/api/v3/account")
        if not isinstance(body, dict):
            raise BinanceError(502, "Unexpected account response shape")
        return body

    async def fetch_api_restrictions(self) -> dict[str, Any]:
        """GET /sapi/v1/account/apiRestrictions — confirm key is read-only."""
        body = await self._request("GET", "/sapi/v1/account/apiRestrictions")
        if not isinstance(body, dict):
            raise BinanceError(502, "Unexpected apiRestrictions response shape")
        return body

    # ── Pay (Binance Pay transactions) ────────────────────────────────────────

    async def fetch_pay_transactions(
        self,
        *,
        start_ms: int,
        end_ms: int,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """GET /sapi/v1/pay/transactions — last 90d window per call.

        Caller chunks longer ranges. Heavy weight (3000 UID).
        """
        body = await self._request(
            "GET",
            "/sapi/v1/pay/transactions",
            params={"startTime": start_ms, "endTime": end_ms, "limit": limit},
        )
        if not isinstance(body, dict):
            return []
        data = body.get("data")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    # ── Convert history ───────────────────────────────────────────────────────

    async def fetch_convert_history(
        self,
        *,
        start_ms: int,
        end_ms: int,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """GET /sapi/v1/convert/tradeFlow — 30d window per call. Heavy (3000 UID)."""
        body = await self._request(
            "GET",
            "/sapi/v1/convert/tradeFlow",
            params={"startTime": start_ms, "endTime": end_ms, "limit": limit},
        )
        if not isinstance(body, dict):
            return []
        data = body.get("list")
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    # ── Capital flows (deposits / withdrawals) ────────────────────────────────

    async def fetch_deposit_history(
        self,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """GET /sapi/v1/capital/deposit/hisrec — 90d window per call."""
        params: dict[str, Any] = {"limit": limit}
        if start_ms is not None:
            params["startTime"] = start_ms
        if end_ms is not None:
            params["endTime"] = end_ms
        body = await self._request("GET", "/sapi/v1/capital/deposit/hisrec", params=params)
        return [item for item in body if isinstance(item, dict)] if isinstance(body, list) else []

    async def fetch_withdraw_history(
        self,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """GET /sapi/v1/capital/withdraw/history — 90d window per call."""
        params: dict[str, Any] = {"limit": limit}
        if start_ms is not None:
            params["startTime"] = start_ms
        if end_ms is not None:
            params["endTime"] = end_ms
        body = await self._request("GET", "/sapi/v1/capital/withdraw/history", params=params)
        return [item for item in body if isinstance(item, dict)] if isinstance(body, list) else []


# ── Normalizers ───────────────────────────────────────────────────────────────


def _iso_from_ms(ms: int | str | None) -> str:
    if ms is None:
        return ""
    try:
        seconds = int(ms) / 1000.0
    except (TypeError, ValueError):
        return ""
    return datetime.fromtimestamp(seconds, tz=UTC).date().isoformat()


def normalize_pay_transaction(record: dict[str, Any]) -> dict[str, Any]:
    """Binance Pay → snapshot shape.

    Pay events are typed as PAY/C2C/CRYPTO_BOX/etc. We treat the user's
    perspective: orderType + payerInfo/receiverInfo determine credit/debit.
    """
    raw_amount = record.get("amount")
    try:
        amount = float(raw_amount) if raw_amount is not None else 0.0
    except (TypeError, ValueError):
        amount = 0.0

    payer_raw = record.get("payerInfo")
    payer: dict[str, Any] = payer_raw if isinstance(payer_raw, dict) else {}
    receiver_raw = record.get("receiverInfo")
    receiver: dict[str, Any] = receiver_raw if isinstance(receiver_raw, dict) else {}

    return {
        "external_id": str(record.get("transactionId", "")),
        "date": _iso_from_ms(record.get("transactionTime")),
        "amount": amount,
        "currency": record.get("currency", ""),
        "type": "credit" if record.get("orderType") in {"PAY", "C2C"} else "transfer",
        "narration": f"Binance Pay {record.get('orderType', '')}".strip(),
        "category": "pay",
        "counterparty": payer.get("name") or receiver.get("name"),
        "wallet_type": record.get("walletType"),
        "source": "binance",
    }


def normalize_convert_record(record: dict[str, Any]) -> dict[str, Any]:
    """Convert tradeFlow → snapshot shape (a swap, not a P&L event)."""
    return {
        "external_id": str(record.get("quoteId", "")),
        "date": _iso_from_ms(record.get("createTime")),
        "from_asset": record.get("fromAsset"),
        "to_asset": record.get("toAsset"),
        "from_amount": _safe_float(record.get("fromAmount")),
        "to_amount": _safe_float(record.get("toAmount")),
        "type": "swap",
        "narration": (
            f"Convert {record.get('fromAmount')} {record.get('fromAsset')} "
            f"→ {record.get('toAmount')} {record.get('toAsset')}"
        ),
        "category": "convert",
        "source": "binance",
    }


def normalize_deposit(record: dict[str, Any]) -> dict[str, Any]:
    """Capital deposit → snapshot shape (incoming credit, strong income signal)."""
    return {
        "external_id": str(record.get("txId") or record.get("id") or ""),
        "date": _iso_from_ms(record.get("insertTime")),
        "amount": _safe_float(record.get("amount")),
        "currency": record.get("coin", ""),
        "type": "credit",
        "narration": f"Deposit {record.get('coin', '')} via {record.get('network', '')}".strip(),
        "category": "deposit",
        "network": record.get("network"),
        "address": record.get("address"),
        "status": record.get("status"),
        "source": "binance",
    }


def normalize_withdrawal(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "external_id": str(record.get("id") or record.get("txId") or ""),
        "date": _iso_from_ms(record.get("applyTime")),
        "amount": _safe_float(record.get("amount")),
        "currency": record.get("coin", ""),
        "type": "debit",
        "narration": f"Withdraw {record.get('coin', '')} via {record.get('network', '')}".strip(),
        "category": "withdrawal",
        "network": record.get("network"),
        "address": record.get("address"),
        "status": record.get("status"),
        "source": "binance",
    }


def _safe_float(value: Any) -> float:
    if value is None:
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
