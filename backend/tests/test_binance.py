from __future__ import annotations

import hashlib
import hmac
from urllib.parse import urlencode

from app.services.binance import (
    _sign,  # type: ignore[attr-defined]
    normalize_convert_record,
    normalize_deposit,
    normalize_pay_transaction,
    normalize_withdrawal,
)


def test_signature_matches_binance_spec() -> None:
    """HMAC-SHA256 of urlencoded params, secret as key — the canonical Binance signing."""
    params: dict[str, object] = {
        "symbol": "BTCUSDT",
        "side": "BUY",
        "timestamp": 1234567890123,
        "recvWindow": 5000,
    }
    secret = "test_secret_key"
    expected = hmac.new(
        secret.encode(),
        urlencode(params, doseq=True).encode(),
        hashlib.sha256,
    ).hexdigest()
    assert _sign(params, secret) == expected


def test_signature_is_deterministic() -> None:
    p = {"a": 1, "timestamp": 1000}
    assert _sign(p, "secret") == _sign(p, "secret")


def test_signature_different_secret_changes_output() -> None:
    p = {"timestamp": 1}
    assert _sign(p, "secret_a") != _sign(p, "secret_b")


def test_normalize_pay_transaction_credit_inflow() -> None:
    record = {
        "transactionId": "binance-tx-1",
        "transactionTime": 1714478400000,  # 2024-04-30
        "amount": "150.50",
        "currency": "USDT",
        "orderType": "PAY",
        "walletType": 1,
        "payerInfo": {"name": "Acme Corp"},
        "receiverInfo": {"name": "User"},
    }
    out = normalize_pay_transaction(record)
    assert out["external_id"] == "binance-tx-1"
    assert out["date"] == "2024-04-30"
    assert out["amount"] == 150.50
    assert out["currency"] == "USDT"
    assert out["type"] == "credit"
    assert out["counterparty"] == "Acme Corp"
    assert out["source"] == "binance"


def test_normalize_pay_transaction_unknown_type_falls_back() -> None:
    record = {
        "transactionId": "x",
        "transactionTime": 0,
        "amount": "1",
        "currency": "USDT",
        "orderType": "WEIRD_TYPE",
    }
    out = normalize_pay_transaction(record)
    assert out["type"] == "transfer"


def test_normalize_convert_swap() -> None:
    record = {
        "quoteId": "q1",
        "createTime": 1714478400000,
        "fromAsset": "USDT",
        "fromAmount": "100",
        "toAsset": "BTC",
        "toAmount": "0.0015",
    }
    out = normalize_convert_record(record)
    assert out["type"] == "swap"
    assert out["from_asset"] == "USDT"
    assert out["to_asset"] == "BTC"
    assert out["from_amount"] == 100.0
    assert out["to_amount"] == 0.0015


def test_normalize_deposit_credit() -> None:
    record = {
        "txId": "0xabc",
        "insertTime": 1714478400000,
        "amount": "500",
        "coin": "USDT",
        "network": "TRX",
        "address": "T...",
        "status": 1,
    }
    out = normalize_deposit(record)
    assert out["type"] == "credit"
    assert out["currency"] == "USDT"
    assert out["amount"] == 500.0
    assert out["network"] == "TRX"


def test_normalize_withdrawal_debit() -> None:
    record = {
        "id": "w-1",
        "applyTime": 1714478400000,
        "amount": "100",
        "coin": "USDT",
        "network": "TRX",
    }
    out = normalize_withdrawal(record)
    assert out["type"] == "debit"
    assert out["amount"] == 100.0
