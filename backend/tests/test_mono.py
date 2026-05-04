from __future__ import annotations

from datetime import date

from app.services.mono import (
    KOBO_PER_NGN,
    _format_mono_date,  # type: ignore[attr-defined]
    normalize_transaction,
)


def test_format_mono_date_uses_dd_mm_yyyy() -> None:
    assert _format_mono_date(date(2026, 4, 30)) == "30-04-2026"
    assert _format_mono_date(date(2026, 1, 1)) == "01-01-2026"


def test_normalize_transaction_credit_in_kobo() -> None:
    record = {
        "id": "txn_abc",
        "narration": "Salary - Acme Corp",
        "amount": 1_500_000,  # NGN 15,000.00 in kobo
        "type": "credit",
        "balance": 50_000_000,
        "date": "2026-04-30T10:11:12.000Z",
        "category": "income",
    }
    out = normalize_transaction(record)

    assert out["external_id"] == "txn_abc"
    assert out["date"] == "2026-04-30"
    assert out["amount_minor"] == 1_500_000
    assert out["amount"] == 1_500_000 / KOBO_PER_NGN
    assert out["currency"] == "NGN"
    assert out["type"] == "credit"
    assert out["narration"] == "Salary - Acme Corp"
    assert out["balance_minor"] == 50_000_000
    assert out["source"] == "mono"


def test_normalize_transaction_handles_missing_fields() -> None:
    out = normalize_transaction({})
    assert out["external_id"] == ""
    assert out["amount_minor"] == 0
    assert out["amount"] == 0
    assert out["balance_minor"] is None
    assert out["type"] == "unknown"
    assert out["date"] == ""


def test_normalize_transaction_unexpected_type_falls_back() -> None:
    out = normalize_transaction({"type": "REFUND", "amount": 100})
    assert out["type"] == "unknown"
    assert out["amount_minor"] == 100
