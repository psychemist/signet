"""Moralis Wallet API client for on-chain data.

We pull a wallet's transaction history (`/wallets/{address}/history`) and
token balances with USD prices (`/wallets/{address}/tokens`) and normalize
them into the FinancialSnapshot transaction shape used by the scoring engine.

Stablecoin detection is allowlist-based: Moralis does NOT publish a
stablecoin classification, and `verifiedContract` is not enough on its own
because token symbols can be spoofed. We compare `(chain_id, contract_address)`
against a curated list of canonical stablecoin contracts.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Final, Literal

import httpx

from app.core.config import settings

MORALIS_BASE_URL: Final[str] = "https://deep-index.moralis.io/api/v2.2"
DEFAULT_TIMEOUT_SECS: Final[float] = 30.0


# Canonical chain id → Moralis chain string.
CHAIN_ID_TO_MORALIS: Final[dict[int, str]] = {
    1: "eth",
    10: "optimism",
    56: "bsc",
    137: "polygon",
    8453: "base",
    42161: "arbitrum",
}

# Native symbol per chain id (for normalization narration).
NATIVE_SYMBOL: Final[dict[int, str]] = {
    1: "ETH",
    10: "ETH",
    56: "BNB",
    137: "MATIC",
    8453: "ETH",
    42161: "ETH",
}

# Canonical stablecoin contracts: (chain_id, lowercased contract address) → symbol.
# Source: official deployer addresses published by Tether, Circle, MakerDAO.
STABLECOINS: Final[dict[tuple[int, str], str]] = {
    # Ethereum mainnet
    (1, "0xdac17f958d2ee523a2206206994597c13d831ec7"): "USDT",
    (1, "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"): "USDC",
    (1, "0x6b175474e89094c44da98b954eedeac495271d0f"): "DAI",
    # Polygon
    (137, "0xc2132d05d31c914a87c6611c10748aeb04b58e8f"): "USDT",
    (137, "0x3c499c542cef5e3811e1192ce70d8cc03d5c3359"): "USDC",
    (137, "0x8f3cf7ad23cd3cadbd9735aff958023239c6a063"): "DAI",
    # Optimism
    (10, "0x94b008aa00579c1307b0ef2c499ad98a8ce58e58"): "USDT",
    (10, "0x0b2c639c533813f4aa9d7837caf62653d097ff85"): "USDC",
    (10, "0xda10009cbd5d07dd0cecc66161fc93d7c9000da1"): "DAI",
    # Arbitrum
    (42161, "0xfd086bc7cd5c481dcc9c85ebe478a1c0b69fcbb9"): "USDT",
    (42161, "0xaf88d065e77c8cc2239327c5edb3a432268e5831"): "USDC",
    (42161, "0xda10009cbd5d07dd0cecc66161fc93d7c9000da1"): "DAI",
    # Base
    (8453, "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"): "USDC",
    # BSC
    (56, "0x55d398326f99059ff775485246999027b3197955"): "USDT",
    (56, "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d"): "USDC",
    (56, "0x1af3f329e8be154074d8769d1ffa4ee058b1dbc3"): "DAI",
}


class OnChainError(Exception):
    """Raised on any Moralis call failure."""

    def __init__(
        self,
        status_code: int,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"Moralis {status_code}: {message}")
        self.status_code = status_code
        self.message = message
        self.payload = payload or {}


def chain_string(chain_id: int) -> str:
    """Map an EVM chain id to the Moralis chain string."""
    moralis_chain = CHAIN_ID_TO_MORALIS.get(chain_id)
    if moralis_chain is None:
        raise OnChainError(400, f"Unsupported chain_id: {chain_id}")
    return moralis_chain


def is_stablecoin(chain_id: int, contract_address: str) -> str | None:
    """Return the canonical stablecoin symbol if known, else None."""
    return STABLECOINS.get((chain_id, contract_address.lower()))


def _headers() -> dict[str, str]:
    secret = settings.moralis_api_key.get_secret_value()
    if not secret:
        raise OnChainError(503, "Moralis not configured: set MORALIS_API_KEY")
    return {"X-API-Key": secret, "accept": "application/json"}


async def _request(
    method: Literal["GET"],
    path: str,
    *,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    url = f"{MORALIS_BASE_URL}{path}"
    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECS) as client:
        response = await client.request(method, url, headers=_headers(), params=params)

    try:
        body: dict[str, Any] = response.json()
    except ValueError:
        body = {"message": response.text}

    if response.status_code >= 400:
        msg = str(body.get("message", "request failed"))
        raise OnChainError(response.status_code, msg, body)
    return body


async def fetch_wallet_history(
    address: str,
    *,
    chain_id: int,
    from_date: date,
    to_date: date,
    page_size: int = 100,
    max_pages: int = 20,
) -> list[dict[str, Any]]:
    """Page through `/wallets/{address}/history` for one chain.

    Note: Moralis only takes one chain per call; callers fan out per chain
    and merge in `sync_wallet_connection`.
    """
    chain = chain_string(chain_id)
    cursor: str | None = None
    all_records: list[dict[str, Any]] = []

    for _ in range(max_pages):
        params: dict[str, Any] = {
            "chain": chain,
            "from_date": int(datetime.combine(from_date, datetime.min.time()).timestamp()),
            "to_date": int(datetime.combine(to_date, datetime.min.time()).timestamp()),
            "limit": page_size,
            "order": "DESC",
        }
        if cursor:
            params["cursor"] = cursor

        body = await _request("GET", f"/wallets/{address}/history", params=params)
        result = body.get("result")
        if isinstance(result, list):
            all_records.extend(result)
        cursor = body.get("cursor") if isinstance(body.get("cursor"), str) else None
        if not cursor:
            break

    return all_records


async def fetch_token_balances(
    address: str,
    *,
    chain_ids: list[int],
    exclude_spam: bool = True,
) -> list[dict[str, Any]]:
    """GET /wallets/{address}/tokens — multi-chain balances with USD prices."""
    if not chain_ids:
        return []
    chains = [chain_string(cid) for cid in chain_ids]
    params: dict[str, Any] = {
        "chains": chains,
        "exclude_spam": str(exclude_spam).lower(),
        "exclude_unverified_contracts": "true",
        "limit": 200,
    }
    body = await _request("GET", f"/wallets/{address}/tokens", params=params)
    result = body.get("result")
    if not isinstance(result, list):
        return []
    return [item for item in result if isinstance(item, dict)]


async def fetch_native_balance(address: str, *, chain_id: int) -> int:
    """Native (e.g. ETH) balance in wei. Returns 0 if Moralis returns no balance."""
    chain = chain_string(chain_id)
    body = await _request("GET", f"/{address}/balance", params={"chain": chain})
    raw = body.get("balance")
    if not isinstance(raw, str):
        return 0
    try:
        return int(raw)
    except ValueError:
        return 0


def _classify_history_type(category: str | None, item: dict[str, Any]) -> str:
    """Coarse-grain a Moralis category into our normalized 'type'."""
    if category in {"send", "receive"}:
        return "credit" if category == "receive" else "debit"
    if category == "token swap":
        return "swap"
    if category == "airdrop":
        return "airdrop"
    if category in {"mint", "burn"}:
        return category
    if category == "contract interaction":
        return "contract"
    # Fall back to value direction if category is missing.
    value = item.get("value")
    if isinstance(value, str) and value not in {"0", ""}:
        return "transfer"
    return "unknown"


def normalize_history_item(item: dict[str, Any], *, chain_id: int) -> dict[str, Any]:
    """Normalize a Moralis history item into the shared snapshot shape.

    The `amount_usd` field is best-effort: Moralis history doesn't include
    USD valuations, so we leave it null here and compute it later in the
    scoring layer using token balances + prices.
    """
    tx_hash = item.get("hash")
    block_ts = item.get("block_timestamp")
    iso_date = block_ts[:10] if isinstance(block_ts, str) else ""
    category = item.get("category")
    category_str: str | None = category if isinstance(category, str) else None

    erc20: list[dict[str, Any]] = []
    raw_erc20 = item.get("erc20_transfers")
    if isinstance(raw_erc20, list):
        for transfer in raw_erc20:
            if not isinstance(transfer, dict):
                continue
            contract = transfer.get("address")
            symbol = transfer.get("token_symbol")
            stable = (
                is_stablecoin(chain_id, contract)
                if isinstance(contract, str)
                else None
            )
            erc20.append(
                {
                    "contract_address": contract,
                    "symbol": symbol,
                    "value": transfer.get("value"),
                    "value_formatted": transfer.get("value_formatted"),
                    "from": transfer.get("from_address"),
                    "to": transfer.get("to_address"),
                    "is_stablecoin": stable is not None,
                    "stablecoin_symbol": stable,
                }
            )

    return {
        "external_id": tx_hash if isinstance(tx_hash, str) else "",
        "date": iso_date,
        "value_native_wei": item.get("value", "0"),
        "currency": NATIVE_SYMBOL.get(chain_id, "?"),
        "type": _classify_history_type(category_str, item),
        "narration": item.get("summary") or item.get("method_label") or "",
        "category": category_str,
        "from": item.get("from_address"),
        "to": item.get("to_address"),
        "chain_id": chain_id,
        "erc20_transfers": erc20,
        "possible_spam": bool(item.get("possible_spam")),
        "amount_usd": None,
        "source": "wallet_onchain",
    }
