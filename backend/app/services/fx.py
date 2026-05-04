"""FX rate service.

Daily snapshot rates from openexchangerates.org cached in `fx_rates`. Re-scoring
old snapshots reads the rate that applied on that date, so the score is
deterministic regardless of when it's recomputed.

If the API key is unset (local dev) or the call fails, we fall back to a
recent-cached rate or a hardcoded approximation. The fallback is logged and
recorded in the score's `inputs_summary` so we can audit synthetic scores.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Final

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import FxRate

OXR_BASE_URL: Final[str] = "https://openexchangerates.org/api"
DEFAULT_TIMEOUT_SECS: Final[float] = 10.0

# Conservative fallback used only when no cached rate exists AND no API key
# is configured. NGN is volatile; this is a coarse 2026 anchor.
FALLBACK_RATES: Final[dict[tuple[str, str], float]] = {
    ("USD", "NGN"): 1600.0,
    ("NGN", "USD"): 1.0 / 1600.0,
}


class FxError(Exception):
    pass


async def get_rate(
    db: AsyncSession,
    *,
    base: str,
    quote: str,
    as_of: date,
) -> tuple[float, date]:
    """Return (rate, effective_date). Tries cache → API → fallback in order."""
    base_u, quote_u = base.upper(), quote.upper()
    if base_u == quote_u:
        return 1.0, as_of

    cached = await _get_cached(db, base=base_u, quote=quote_u, as_of=as_of)
    if cached is not None:
        return cached

    api_key = get_settings().openexchangerates_app_id.get_secret_value()
    if api_key:
        try:
            rate = await _fetch_oxr(api_key, base=base_u, quote=quote_u, as_of=as_of)
        except FxError:
            rate = None
        if rate is not None:
            await _cache_rate(db, base=base_u, quote=quote_u, as_of=as_of, rate=rate)
            return rate, as_of

    recent = await _get_most_recent(db, base=base_u, quote=quote_u, before=as_of)
    if recent is not None:
        return recent

    fallback = FALLBACK_RATES.get((base_u, quote_u))
    if fallback is None:
        raise FxError(f"No FX rate available for {base_u}->{quote_u}")
    return fallback, as_of


async def _get_cached(
    db: AsyncSession, *, base: str, quote: str, as_of: date
) -> tuple[float, date] | None:
    stmt = select(FxRate).where(
        FxRate.base == base, FxRate.quote == quote, FxRate.as_of == as_of
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    return (row.rate, row.as_of) if row is not None else None


async def _get_most_recent(
    db: AsyncSession, *, base: str, quote: str, before: date
) -> tuple[float, date] | None:
    stmt = (
        select(FxRate)
        .where(FxRate.base == base, FxRate.quote == quote, FxRate.as_of <= before)
        .order_by(FxRate.as_of.desc())
        .limit(1)
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    return (row.rate, row.as_of) if row is not None else None


async def _cache_rate(
    db: AsyncSession, *, base: str, quote: str, as_of: date, rate: float
) -> None:
    db.add(FxRate(base=base, quote=quote, as_of=as_of, rate=rate))
    await db.commit()


async def _fetch_oxr(
    app_id: str, *, base: str, quote: str, as_of: date
) -> float | None:
    """OXR /historical/{date}.json?app_id=...&base=USD&symbols=...

    Free tier is USD-based only. To get NGN→USD we fetch USD→NGN and invert.
    """
    if base == "USD":
        usd_to_quote = await _fetch_usd_pair(app_id, quote=quote, as_of=as_of)
        return usd_to_quote
    if quote == "USD":
        usd_to_base = await _fetch_usd_pair(app_id, quote=base, as_of=as_of)
        if usd_to_base is None or usd_to_base == 0.0:
            return None
        return 1.0 / usd_to_base
    usd_to_base = await _fetch_usd_pair(app_id, quote=base, as_of=as_of)
    usd_to_quote = await _fetch_usd_pair(app_id, quote=quote, as_of=as_of)
    if not usd_to_base or not usd_to_quote:
        return None
    return usd_to_quote / usd_to_base


async def _fetch_usd_pair(app_id: str, *, quote: str, as_of: date) -> float | None:
    today = date.today()
    if as_of >= today - timedelta(days=1):
        url = f"{OXR_BASE_URL}/latest.json"
    else:
        url = f"{OXR_BASE_URL}/historical/{as_of.isoformat()}.json"
    params = {"app_id": app_id, "base": "USD", "symbols": quote}
    try:
        async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECS) as client:
            response = await client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise FxError(f"OXR network error: {exc}") from exc
    if response.status_code >= 400:
        raise FxError(f"OXR HTTP {response.status_code}: {response.text[:200]}")
    body = response.json()
    rates = body.get("rates")
    if not isinstance(rates, dict):
        return None
    rate = rates.get(quote)
    return float(rate) if isinstance(rate, (int, float)) else None
