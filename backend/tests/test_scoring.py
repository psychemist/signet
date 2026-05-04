"""Synthetic profile tests for the rule-based scoring engine.

These exercise the pure-functional pieces (signal extractors, anti-gaming,
tier mapping). The DB-backed orchestrator (`compute_score` and
`compute_and_persist`) is exercised via integration tests against a real
Postgres elsewhere; here we keep things hermetic.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.models import ConnectionSource
from app.services import scoring


def _credit(d: str, amount: float, currency: str = "NGN") -> dict[str, Any]:
    return {
        "date": d,
        "amount": amount,
        "currency": currency,
        "type": "credit",
        "source": "mono" if currency == "NGN" else "binance",
    }


def _debit(d: str, amount: float, currency: str = "NGN") -> dict[str, Any]:
    return {
        "date": d,
        "amount": amount,
        "currency": currency,
        "type": "debit",
        "source": "mono" if currency == "NGN" else "binance",
    }


# ---------------------------------------------------------------------------
# Bucket / classify
# ---------------------------------------------------------------------------


def test_bucket_monthly_groups_by_yyyy_mm() -> None:
    rate = 1.0 / 1600.0
    txns = [
        _credit("2026-01-15", 1_600_000),  # ~$1000 USD
        _credit("2026-01-20", 1_600_000),
        _credit("2026-02-15", 1_600_000),
        _debit("2026-02-20", 800_000),
    ]
    monthly = scoring._bucket_monthly(txns, usd_per_ngn=rate)
    assert set(monthly.keys()) == {"2026-01", "2026-02"}
    assert round(monthly["2026-01"]["credit"], 2) == 2000.0
    assert round(monthly["2026-02"]["credit"], 2) == 1000.0
    assert round(monthly["2026-02"]["debit"], 2) == 500.0


def test_classify_skips_volatile_crypto() -> None:
    # ETH not stablecoin → excluded from income figures.
    txn = {"date": "2026-04-01", "amount": 1.5, "currency": "ETH", "type": "credit"}
    assert scoring._classify_currency_amount(txn, 1.0 / 1600.0) is None


def test_classify_includes_stablecoin() -> None:
    txn = {"date": "2026-04-01", "amount": 500.0, "currency": "USDT", "type": "credit"}
    out = scoring._classify_currency_amount(txn, 1.0 / 1600.0)
    assert out == ("2026-04-01", 500.0, "credit")


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------


def test_income_stability_perfectly_steady_scores_high() -> None:
    monthly = {
        "2026-01": {"credit": 2000.0, "debit": 0.0, "count": 4.0},
        "2026-02": {"credit": 2000.0, "debit": 0.0, "count": 4.0},
        "2026-03": {"credit": 2000.0, "debit": 0.0, "count": 4.0},
    }
    result = scoring.signal_income_stability(monthly)
    assert result.score == 100.0


def test_income_stability_volatile_scores_lower() -> None:
    monthly = {
        "2026-01": {"credit": 500.0, "debit": 0.0, "count": 2.0},
        "2026-02": {"credit": 5000.0, "debit": 0.0, "count": 2.0},
        "2026-03": {"credit": 200.0, "debit": 0.0, "count": 2.0},
    }
    result = scoring.signal_income_stability(monthly)
    assert result.score < 50.0


def test_income_stability_insufficient_history_neutral() -> None:
    result = scoring.signal_income_stability({})
    assert result.score == 50.0
    assert result.detail["reason"] == "insufficient_history"


def test_income_level_at_threshold_is_100() -> None:
    monthly = {
        "2026-01": {"credit": scoring.INCOME_THRESHOLD_USD, "debit": 0.0, "count": 1.0},
    }
    assert scoring.signal_income_level(monthly).score == 100.0


def test_income_level_half_threshold_is_50() -> None:
    monthly = {
        "2026-01": {"credit": scoring.INCOME_THRESHOLD_USD / 2, "debit": 0.0, "count": 1.0},
    }
    assert scoring.signal_income_level(monthly).score == 50.0


def test_savings_buffer_at_threshold_is_100() -> None:
    assert scoring.signal_savings_buffer(scoring.SAVINGS_THRESHOLD_USD).score == 100.0


def test_savings_buffer_zero_is_zero() -> None:
    assert scoring.signal_savings_buffer(0.0).score == 0.0


def test_source_diversity_tiers() -> None:
    assert scoring.signal_source_diversity([]).score == 0.0
    assert scoring.signal_source_diversity([ConnectionSource.MONO]).score == 30.0
    assert (
        scoring.signal_source_diversity(
            [ConnectionSource.MONO, ConnectionSource.WALLET_ONCHAIN]
        ).score
        == 60.0
    )
    assert (
        scoring.signal_source_diversity(
            [ConnectionSource.MONO, ConnectionSource.MONO]
        ).score
        == 30.0
    )


# ---------------------------------------------------------------------------
# Anti-gaming
# ---------------------------------------------------------------------------


def test_spike_deposit_flagged_inside_lookback_window() -> None:
    today = date(2026, 5, 1)
    rate = 1.0 / 1600.0
    monthly = {
        "2026-01": {"credit": 1000.0, "debit": 0.0, "count": 5.0},
        "2026-02": {"credit": 1000.0, "debit": 0.0, "count": 5.0},
        "2026-03": {"credit": 1000.0, "debit": 0.0, "count": 5.0},
    }
    spike_date = (today - timedelta(days=5)).isoformat()
    txns = [_credit(spike_date, 5000.0 * 1600.0)]  # ~$5000, 5x avg
    flags = scoring.detect_red_flags(txns, monthly, rate, today=today)
    assert any(f.code == "spike_deposit" for f in flags)


def test_spike_outside_window_not_flagged() -> None:
    today = date(2026, 5, 1)
    rate = 1.0 / 1600.0
    monthly = {
        "2026-01": {"credit": 1000.0, "debit": 0.0, "count": 5.0},
        "2026-02": {"credit": 1000.0, "debit": 0.0, "count": 5.0},
    }
    old = (today - timedelta(days=120)).isoformat()
    txns = [_credit(old, 5000.0 * 1600.0)]
    flags = scoring.detect_red_flags(txns, monthly, rate, today=today)
    assert not any(f.code == "spike_deposit" for f in flags)


def test_low_activity_flagged() -> None:
    monthly = {
        "2026-01": {"credit": 1000.0, "debit": 0.0, "count": 2.0},
        "2026-02": {"credit": 1000.0, "debit": 0.0, "count": 3.0},
    }
    flags = scoring.detect_red_flags([], monthly, 1.0 / 1600.0, today=date(2026, 5, 1))
    assert any(f.code == "low_activity" for f in flags)


def test_dormant_then_active_flagged() -> None:
    today = date(2026, 5, 1)
    monthly = {
        "2026-01": {"credit": 0.0, "debit": 0.0, "count": 1.0},
        "2026-02": {"credit": 0.0, "debit": 0.0, "count": 1.0},
        "2026-03": {"credit": 0.0, "debit": 0.0, "count": 2.0},
        "2026-05": {"credit": 50000.0, "debit": 0.0, "count": 25.0},
    }
    flags = scoring.detect_red_flags([], monthly, 1.0 / 1600.0, today=today)
    assert any(f.code == "dormant_then_active" for f in flags)


# ---------------------------------------------------------------------------
# Tiers
# ---------------------------------------------------------------------------


def test_tier_mapping() -> None:
    assert scoring.tier_for_score(95.0) == "gold"
    assert scoring.tier_for_score(80.0) == "gold"
    assert scoring.tier_for_score(70.0) == "silver"
    assert scoring.tier_for_score(50.0) == "bronze"
    assert scoring.tier_for_score(20.0) == "unrated"


def test_weights_sum_to_one() -> None:
    assert round(sum(scoring.WEIGHTS.values()), 6) == 1.0
