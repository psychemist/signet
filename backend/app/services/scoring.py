"""Trust score computation engine.

The MVP scorer is rule-based + weighted aggregation. We deliberately avoid
XGBoost until we have real labelled outcomes; a transparent rule-based score
is also easier for embassies and users to interrogate, which matters more
than marginal accuracy at this stage.

Inputs: the user's `FinancialSnapshot` rows (from Mono, wallet, Binance) plus
the `DataConnection` metadata (BVN flag, account permissions, etc.).

Output: a 0-100 score, per-signal breakdown, list of red flags, and an
`inputs_summary` recording the derived figures (monthly USD income, savings
balance, FX rate used) that feed the score. Every claim a downstream
narrative generator makes must trace back to one of these inputs or a
specific transaction record.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ConnectionSource,
    DataConnection,
    FinancialSnapshot,
    TrustScore,
)
from app.services import fx

MODEL_VERSION: Final[str] = "rule-v1"

# Weights MUST sum to 1.0.
WEIGHTS: Final[dict[str, float]] = {
    "income_stability": 0.25,
    "income_level": 0.20,
    "savings_buffer": 0.15,
    "transaction_pattern_health": 0.15,
    "on_chain_credibility": 0.10,
    "source_diversity": 0.10,
    "identity_strength": 0.05,
}

# Thresholds calibrated for Schengen/UK adjudication norms.
# Monthly income benchmark (USD): broadly aligns with Portugal D8 (~€3.7k)
# discounted for visitor visas; meant as a "credible remote-worker" floor.
INCOME_THRESHOLD_USD: Final[float] = 2_500.0
# Savings benchmark (USD): typical 30-day Schengen trip budget for a
# Nigerian applicant (~EUR 100/day x 30) plus a buffer.
SAVINGS_THRESHOLD_USD: Final[float] = 5_000.0

# Stablecoins held on-chain count as USD savings 1:1; volatile assets are
# excluded from the savings figure but still contribute to on-chain credibility.
STABLECOIN_SYMBOLS: Final[frozenset[str]] = frozenset({"USDT", "USDC", "DAI", "BUSD"})

# Anti-gaming thresholds.
SPIKE_DEPOSIT_RATIO: Final[float] = 3.0
SPIKE_LOOKBACK_DAYS: Final[int] = 30
DORMANCY_TX_PER_MONTH_MAX: Final[int] = 5


@dataclass(frozen=True)
class SignalResult:
    score: float  # 0..100
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RedFlag:
    code: str
    message: str
    severity: str  # "low" | "medium" | "high"

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "severity": self.severity}


@dataclass(frozen=True)
class ScoreResult:
    score: float
    tier: str
    signals: dict[str, SignalResult]
    red_flags: list[RedFlag]
    inputs_summary: dict[str, Any]
    fx_date: date | None
    model_version: str = MODEL_VERSION

    def to_db_kwargs(self, *, user_id: UUID) -> dict[str, Any]:
        return {
            "user_id": user_id,
            "score": self.score,
            "tier": self.tier,
            "model_version": self.model_version,
            "signals": {
                name: {"score": s.score, **s.detail} for name, s in self.signals.items()
            },
            "red_flags": [f.as_dict() for f in self.red_flags],
            "inputs_summary": self.inputs_summary,
            "fx_date": self.fx_date,
        }


# ---------------------------------------------------------------------------
# Conversion helpers
# ---------------------------------------------------------------------------


def _classify_currency_amount(
    txn: dict[str, Any], usd_per_ngn: float
) -> tuple[str, float, str] | None:
    """Pull (date_str, usd_amount, type) from a normalized transaction.

    Returns None if the transaction lacks a parseable date or amount, or if
    its currency is one we don't price (volatile crypto, unknown). For
    non-stablecoin crypto we deliberately return None so it doesn't pollute
    the income figure — those are counted in on_chain_credibility instead.
    """
    date_str = txn.get("date")
    if not isinstance(date_str, str) or not date_str:
        return None
    txn_type = txn.get("type")
    if not isinstance(txn_type, str):
        return None

    raw_amount = txn.get("amount")
    if isinstance(raw_amount, (int, float)):
        amount = float(raw_amount)
    else:
        return None

    currency_raw = txn.get("currency")
    currency = currency_raw.upper() if isinstance(currency_raw, str) else ""

    if currency == "NGN":
        return date_str, amount * usd_per_ngn, txn_type
    if currency == "USD":
        return date_str, amount, txn_type
    if currency in STABLECOIN_SYMBOLS:
        return date_str, amount, txn_type
    return None


def _bucket_monthly(
    transactions: list[dict[str, Any]], usd_per_ngn: float
) -> dict[str, dict[str, float]]:
    """Bucket transactions by YYYY-MM, summing credits and debits in USD."""
    buckets: dict[str, dict[str, float]] = defaultdict(
        lambda: {"credit": 0.0, "debit": 0.0, "count": 0.0}
    )
    for txn in transactions:
        priced = _classify_currency_amount(txn, usd_per_ngn)
        if priced is None:
            continue
        date_str, usd, txn_type = priced
        month_key = date_str[:7]
        if txn_type == "credit":
            buckets[month_key]["credit"] += usd
        elif txn_type == "debit":
            buckets[month_key]["debit"] += usd
        buckets[month_key]["count"] += 1
    return dict(buckets)


# ---------------------------------------------------------------------------
# Signal extractors
# ---------------------------------------------------------------------------


def signal_income_stability(monthly: dict[str, dict[str, float]]) -> SignalResult:
    """Coefficient of variation across monthly inflows. Lower CV = more stable.

    With <2 months of data we can't measure variation; we score 50 (neutral).
    With ≥2 months: score = 100 * (1 - CV), clamped to [0, 100].
    """
    credits = [m["credit"] for m in monthly.values() if m["credit"] > 0]
    if len(credits) < 2:
        return SignalResult(
            score=50.0,
            detail={
                "months_observed": len(credits),
                "reason": "insufficient_history",
            },
        )
    mean = statistics.fmean(credits)
    if mean == 0.0:
        return SignalResult(score=0.0, detail={"months_observed": len(credits)})
    stdev = statistics.pstdev(credits)
    cv = stdev / mean
    score = max(0.0, min(100.0, 100.0 * (1.0 - cv)))
    return SignalResult(
        score=score,
        detail={
            "months_observed": len(credits),
            "monthly_credit_usd_mean": round(mean, 2),
            "monthly_credit_usd_stdev": round(stdev, 2),
            "coefficient_of_variation": round(cv, 4),
        },
    )


def signal_income_level(monthly: dict[str, dict[str, float]]) -> SignalResult:
    """Mean monthly USD income vs. visa-credible threshold."""
    credits = [m["credit"] for m in monthly.values() if m["credit"] > 0]
    if not credits:
        return SignalResult(score=0.0, detail={"avg_monthly_usd": 0.0})
    avg = statistics.fmean(credits)
    score = min(100.0, (avg / INCOME_THRESHOLD_USD) * 100.0)
    return SignalResult(
        score=score,
        detail={
            "avg_monthly_usd": round(avg, 2),
            "threshold_usd": INCOME_THRESHOLD_USD,
        },
    )


def signal_savings_buffer(savings_usd: float) -> SignalResult:
    """Current liquid balance (NGN bank + on-chain stablecoins) vs. trip-cost."""
    score = min(100.0, (savings_usd / SAVINGS_THRESHOLD_USD) * 100.0) if savings_usd > 0 else 0.0
    return SignalResult(
        score=score,
        detail={
            "savings_usd": round(savings_usd, 2),
            "threshold_usd": SAVINGS_THRESHOLD_USD,
        },
    )


def signal_transaction_pattern_health(
    transactions: list[dict[str, Any]],
    monthly: dict[str, dict[str, float]],
    usd_per_ngn: float,
    *,
    today: date,
) -> SignalResult:
    """Penalise spike deposits, dormancy, and dormant-then-active patterns."""
    score = 100.0
    flags: list[str] = []

    credits = [m["credit"] for m in monthly.values() if m["credit"] > 0]
    avg_monthly_credit = statistics.fmean(credits) if credits else 0.0

    if avg_monthly_credit > 0:
        cutoff = today - timedelta(days=SPIKE_LOOKBACK_DAYS)
        for txn in transactions:
            priced = _classify_currency_amount(txn, usd_per_ngn)
            if priced is None:
                continue
            date_str, usd, txn_type = priced
            if txn_type != "credit":
                continue
            try:
                txn_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            except ValueError:
                continue
            if txn_date >= cutoff and usd > avg_monthly_credit * SPIKE_DEPOSIT_RATIO:
                score -= 25.0
                flags.append(f"spike_deposit:{date_str}:{round(usd, 2)}")
                break  # one penalty is enough — flag captures specifics

    counts = [m["count"] for m in monthly.values()]
    if counts:
        avg_count = statistics.fmean(counts)
        if avg_count <= DORMANCY_TX_PER_MONTH_MAX:
            score -= 15.0
            flags.append("low_activity")

    return SignalResult(
        score=max(0.0, score),
        detail={"penalties": flags, "avg_monthly_credit_usd": round(avg_monthly_credit, 2)},
    )


def signal_on_chain_credibility(
    wallet_snapshot: FinancialSnapshot | None,
) -> SignalResult:
    """Wallet age, stablecoin presence, low spam ratio."""
    if wallet_snapshot is None:
        return SignalResult(score=0.0, detail={"reason": "no_wallet"})

    txns = wallet_snapshot.normalized_transactions
    if not txns:
        return SignalResult(score=20.0, detail={"reason": "wallet_empty_history"})

    dates: list[date] = []
    spam_count = 0
    stablecoin_tx = 0
    for txn in txns:
        date_str = txn.get("date")
        if isinstance(date_str, str) and date_str:
            try:
                dates.append(datetime.strptime(date_str, "%Y-%m-%d").date())
            except ValueError:
                pass
        if txn.get("possible_spam"):
            spam_count += 1
        erc20 = txn.get("erc20_transfers")
        if isinstance(erc20, list):
            for transfer in erc20:
                if isinstance(transfer, dict) and transfer.get("is_stablecoin"):
                    stablecoin_tx += 1
                    break

    today = date.today()
    if dates:
        wallet_age_days = (today - min(dates)).days
    else:
        wallet_age_days = 0

    age_score = min(50.0, (wallet_age_days / 365.0) * 25.0)  # cap at 2y → 50
    stable_score = min(40.0, stablecoin_tx * 4.0)
    spam_penalty = min(20.0, spam_count * 2.0)
    score = max(0.0, age_score + stable_score + 10.0 - spam_penalty)

    return SignalResult(
        score=min(100.0, score),
        detail={
            "wallet_age_days": wallet_age_days,
            "stablecoin_tx_count": stablecoin_tx,
            "spam_tx_count": spam_count,
        },
    )


def signal_source_diversity(active_sources: list[ConnectionSource]) -> SignalResult:
    n = len({s for s in active_sources})
    if n == 0:
        return SignalResult(score=0.0, detail={"sources": 0})
    if n == 1:
        return SignalResult(score=30.0, detail={"sources": n})
    if n == 2:
        return SignalResult(score=60.0, detail={"sources": n})
    if n == 3:
        return SignalResult(score=85.0, detail={"sources": n})
    return SignalResult(score=100.0, detail={"sources": n})


def signal_identity_strength(
    connections: list[DataConnection],
) -> SignalResult:
    """BVN-verified Mono account = 100; any active source = 50; else 0."""
    has_bvn = False
    has_any = False
    for conn in connections:
        has_any = True
        if conn.source == ConnectionSource.MONO:
            metadata = conn.metadata_json or {}
            if metadata.get("bvn"):
                has_bvn = True
                break
    if has_bvn:
        return SignalResult(score=100.0, detail={"bvn_verified": True})
    if has_any:
        return SignalResult(score=50.0, detail={"bvn_verified": False})
    return SignalResult(score=0.0, detail={"bvn_verified": False})


# ---------------------------------------------------------------------------
# Anti-gaming
# ---------------------------------------------------------------------------


def detect_red_flags(
    transactions: list[dict[str, Any]],
    monthly: dict[str, dict[str, float]],
    usd_per_ngn: float,
    *,
    today: date,
    wallet_snapshot: FinancialSnapshot | None = None,
) -> list[RedFlag]:
    flags: list[RedFlag] = []

    credits = [m["credit"] for m in monthly.values() if m["credit"] > 0]
    avg_monthly_credit = statistics.fmean(credits) if credits else 0.0

    if avg_monthly_credit > 0:
        cutoff = today - timedelta(days=SPIKE_LOOKBACK_DAYS)
        for txn in transactions:
            priced = _classify_currency_amount(txn, usd_per_ngn)
            if priced is None:
                continue
            date_str, usd, txn_type = priced
            if txn_type != "credit":
                continue
            try:
                txn_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            except ValueError:
                continue
            if txn_date >= cutoff and usd > avg_monthly_credit * SPIKE_DEPOSIT_RATIO:
                flags.append(
                    RedFlag(
                        code="spike_deposit",
                        message=(
                            f"Deposit on {date_str} (~${usd:,.2f}) is over "
                            f"{SPIKE_DEPOSIT_RATIO}x the average monthly inflow "
                            f"(~${avg_monthly_credit:,.2f}) and lands inside the "
                            f"{SPIKE_LOOKBACK_DAYS}-day pre-application window."
                        ),
                        severity="medium",
                    )
                )

    counts = [m["count"] for m in monthly.values()]
    if counts and statistics.fmean(counts) <= DORMANCY_TX_PER_MONTH_MAX:
        flags.append(
            RedFlag(
                code="low_activity",
                message=(
                    "Average monthly transaction count is "
                    f"≤{DORMANCY_TX_PER_MONTH_MAX}; embassies treat "
                    "lightly-used accounts as weak evidence of active income."
                ),
                severity="low",
            )
        )

    if _detect_dormant_then_active(monthly, today=today):
        flags.append(
            RedFlag(
                code="dormant_then_active",
                message=(
                    "Account was effectively dormant for the historical period "
                    "and only activated within the last 60 days. Adjudicators "
                    "treat this as a signal of pre-application engineering."
                ),
                severity="high",
            )
        )

    if wallet_snapshot is not None and _detect_circular_onchain_flow(wallet_snapshot):
        flags.append(
            RedFlag(
                code="circular_onchain_flow",
                message=(
                    "On-chain activity contains tokens cycling repeatedly "
                    "between a small set of addresses, a common wash-trading "
                    "pattern."
                ),
                severity="high",
            )
        )

    return flags


def _detect_dormant_then_active(
    monthly: dict[str, dict[str, float]], *, today: date
) -> bool:
    """True if all but the last 1-2 months had ≤2 transactions and recent ≥10."""
    if len(monthly) < 3:
        return False
    sorted_keys = sorted(monthly.keys())
    recent_cutoff = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    historical = [monthly[k]["count"] for k in sorted_keys if k < recent_cutoff]
    recent = [monthly[k]["count"] for k in sorted_keys if k >= recent_cutoff]
    if not historical or not recent:
        return False
    historical_avg = statistics.fmean(historical)
    recent_max = max(recent)
    return historical_avg <= 2.0 and recent_max >= 10.0


def _detect_circular_onchain_flow(snapshot: FinancialSnapshot) -> bool:
    """Heuristic: a small address cluster that repeatedly transfers among itself.

    Counts directed edges (from→to) per pair; flags if the same pair appears
    in both directions ≥3 times each (round-tripping) within the wallet's
    history.
    """
    pair_counts: dict[tuple[str, str], int] = defaultdict(int)
    for txn in snapshot.normalized_transactions:
        src = txn.get("from")
        dst = txn.get("to")
        if isinstance(src, str) and isinstance(dst, str) and src and dst:
            pair_counts[(src.lower(), dst.lower())] += 1
    for (a, b), forward in pair_counts.items():
        reverse = pair_counts.get((b, a), 0)
        if forward >= 3 and reverse >= 3:
            return True
    return False


# ---------------------------------------------------------------------------
# Tier
# ---------------------------------------------------------------------------


def tier_for_score(score: float) -> str:
    if score >= 80.0:
        return "gold"
    if score >= 60.0:
        return "silver"
    if score >= 40.0:
        return "bronze"
    return "unrated"


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


async def _latest_snapshot_per_connection(
    db: AsyncSession, *, user_id: UUID
) -> list[FinancialSnapshot]:
    """Return the most-recent snapshot for each of a user's connections."""
    stmt = (
        select(FinancialSnapshot)
        .where(FinancialSnapshot.user_id == user_id)
        .order_by(FinancialSnapshot.connection_id, FinancialSnapshot.captured_at.desc())
    )
    rows = list((await db.execute(stmt)).scalars().all())
    seen: set[UUID] = set()
    out: list[FinancialSnapshot] = []
    for row in rows:
        if row.connection_id in seen:
            continue
        seen.add(row.connection_id)
        out.append(row)
    return out


async def _user_connections(
    db: AsyncSession, *, user_id: UUID
) -> list[DataConnection]:
    stmt = select(DataConnection).where(DataConnection.user_id == user_id)
    return list((await db.execute(stmt)).scalars().all())


def _latest_balance_usd(
    snapshots: list[FinancialSnapshot], usd_per_ngn: float
) -> float:
    """Sum the most recent balance from each Mono snapshot + stablecoin holdings."""
    total = 0.0
    for snap in snapshots:
        if snap.source == ConnectionSource.MONO.value:
            latest_balance_minor: int | None = None
            latest_date = ""
            for txn in snap.normalized_transactions:
                bal = txn.get("balance_minor")
                d = txn.get("date")
                if isinstance(bal, int) and isinstance(d, str) and d > latest_date:
                    latest_balance_minor = bal
                    latest_date = d
            if latest_balance_minor is not None:
                total += (latest_balance_minor / 100.0) * usd_per_ngn
        elif snap.source == ConnectionSource.WALLET_ONCHAIN.value:
            balances = (snap.raw_data or {}).get("balances")
            if isinstance(balances, list):
                for token in balances:
                    if not isinstance(token, dict):
                        continue
                    symbol_raw = token.get("symbol") or token.get("token_symbol")
                    symbol = symbol_raw.upper() if isinstance(symbol_raw, str) else ""
                    if symbol in STABLECOIN_SYMBOLS:
                        bal_str = token.get("balance_formatted") or token.get("balance")
                        try:
                            total += float(bal_str) if bal_str is not None else 0.0
                        except (TypeError, ValueError):
                            pass
    return total


async def compute_score(
    db: AsyncSession, *, user_id: UUID, today: date | None = None
) -> ScoreResult:
    today = today or date.today()

    connections = await _user_connections(db, user_id=user_id)
    snapshots = await _latest_snapshot_per_connection(db, user_id=user_id)

    rate, fx_date = await fx.get_rate(db, base="NGN", quote="USD", as_of=today)

    # Merge transactions across snapshots.
    all_txns: list[dict[str, Any]] = []
    wallet_snap: FinancialSnapshot | None = None
    for snap in snapshots:
        all_txns.extend(t for t in snap.normalized_transactions if isinstance(t, dict))
        if snap.source == ConnectionSource.WALLET_ONCHAIN.value:
            wallet_snap = snap

    monthly = _bucket_monthly(all_txns, usd_per_ngn=rate)
    savings_usd = _latest_balance_usd(snapshots, usd_per_ngn=rate)
    active_sources = [c.source for c in connections if c.status.value == "active"]

    signals: dict[str, SignalResult] = {
        "income_stability": signal_income_stability(monthly),
        "income_level": signal_income_level(monthly),
        "savings_buffer": signal_savings_buffer(savings_usd),
        "transaction_pattern_health": signal_transaction_pattern_health(
            all_txns, monthly, rate, today=today
        ),
        "on_chain_credibility": signal_on_chain_credibility(wallet_snap),
        "source_diversity": signal_source_diversity(active_sources),
        "identity_strength": signal_identity_strength(connections),
    }

    composite = sum(WEIGHTS[name] * result.score for name, result in signals.items())
    composite = max(0.0, min(100.0, composite))

    red_flags = detect_red_flags(
        all_txns, monthly, rate, today=today, wallet_snapshot=wallet_snap
    )

    inputs_summary = {
        "ngn_to_usd_rate": rate,
        "savings_usd": round(savings_usd, 2),
        "months_observed": len(monthly),
        "tx_count": len(all_txns),
        "active_source_count": len(set(active_sources)),
    }

    return ScoreResult(
        score=round(composite, 2),
        tier=tier_for_score(composite),
        signals=signals,
        red_flags=red_flags,
        inputs_summary=inputs_summary,
        fx_date=fx_date,
    )


async def compute_and_persist(
    db: AsyncSession, *, user_id: UUID
) -> TrustScore:
    """Compute a score for `user_id` and insert a new TrustScore row."""
    result = await compute_score(db, user_id=user_id)
    score_row = TrustScore(**result.to_db_kwargs(user_id=user_id))
    db.add(score_row)
    await db.commit()
    await db.refresh(score_row)
    return score_row


async def latest_score(
    db: AsyncSession, *, user_id: UUID
) -> TrustScore | None:
    stmt = (
        select(TrustScore)
        .where(TrustScore.user_id == user_id)
        .order_by(TrustScore.computed_at.desc())
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()
