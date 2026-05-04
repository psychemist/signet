from __future__ import annotations

from app.services.onchain import (
    chain_string,
    is_stablecoin,
    normalize_history_item,
)


def test_chain_string_known_chains() -> None:
    assert chain_string(1) == "eth"
    assert chain_string(137) == "polygon"
    assert chain_string(8453) == "base"
    assert chain_string(42161) == "arbitrum"


def test_is_stablecoin_canonical_addresses() -> None:
    # Tether on Ethereum
    assert is_stablecoin(1, "0xdAC17F958D2ee523a2206206994597C13D831ec7") == "USDT"
    # Native USDC on Base
    assert is_stablecoin(8453, "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913") == "USDC"
    # DAI on Polygon
    assert is_stablecoin(137, "0x8f3cf7ad23cd3cadbd9735aff958023239c6a063") == "DAI"


def test_is_stablecoin_unknown_returns_none() -> None:
    assert is_stablecoin(1, "0x0000000000000000000000000000000000000000") is None
    # Right symbol on the wrong chain — must NOT match the allowlist
    assert is_stablecoin(137, "0xdac17f958d2ee523a2206206994597c13d831ec7") is None


def test_normalize_history_item_receive_with_erc20_stablecoin() -> None:
    item = {
        "hash": "0xabc",
        "block_timestamp": "2026-04-30T12:00:00.000Z",
        "value": "0",
        "category": "receive",
        "summary": "Received 100 USDC",
        "from_address": "0xfrom",
        "to_address": "0xto",
        "method_label": None,
        "possible_spam": False,
        "erc20_transfers": [
            {
                "address": "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",  # USDC mainnet
                "token_symbol": "USDC",
                "value": "100000000",
                "value_formatted": "100",
                "from_address": "0xfrom",
                "to_address": "0xto",
            }
        ],
    }

    out = normalize_history_item(item, chain_id=1)

    assert out["external_id"] == "0xabc"
    assert out["date"] == "2026-04-30"
    assert out["type"] == "credit"
    assert out["chain_id"] == 1
    assert out["currency"] == "ETH"
    assert out["narration"] == "Received 100 USDC"
    assert out["source"] == "wallet_onchain"
    transfers = out["erc20_transfers"]
    assert isinstance(transfers, list) and len(transfers) == 1
    transfer = transfers[0]
    assert transfer["is_stablecoin"] is True
    assert transfer["stablecoin_symbol"] == "USDC"


def test_normalize_history_item_swap_classification() -> None:
    item = {
        "hash": "0xdef",
        "block_timestamp": "2026-04-30T...",
        "value": "1000000000000000000",
        "category": "token swap",
        "summary": "Swapped 1 ETH for 3000 USDC",
        "from_address": "0xa",
        "to_address": "0xrouter",
    }
    out = normalize_history_item(item, chain_id=1)
    assert out["type"] == "swap"


def test_normalize_history_item_handles_missing_fields() -> None:
    out = normalize_history_item({}, chain_id=1)
    assert out["external_id"] == ""
    assert out["date"] == ""
    assert out["type"] == "unknown"
    assert out["erc20_transfers"] == []
    assert out["amount_usd"] is None
