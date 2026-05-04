"""VisaPack orchestration: preview, purchase, render-on-payment.

Lifecycle this module owns:

    purchase()          : creates a VisaPack (status=AWAITING_PAYMENT) +
                          calls Paystack initialize, returns the auth URL.
    finalize_paid()     : called from the Paystack webhook on `charge.success`;
                          generates the narrative + PDF and persists.
    render_for_user()   : ad-hoc re-render (uses persisted narrative).

We deliberately do NOT block the webhook on Claude/WeasyPrint. The webhook
handler marks status=PAID; a separate task transitions PAID -> READY. For the
MVP we run that synchronously after marking paid (acceptable latency at our
scale) but the boundary is clean for a queue swap.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import (
    ConnectionSource,
    DataConnection,
    FinancialSnapshot,
    PackStatus,
    TrustScore,
    User,
    VisaPack,
    VisaType,
)
from app.services import docgen, fx, narrative, paystack, scoring

log = logging.getLogger(__name__)


# Retail pricing per visa pack, in NGN kobo. Tuned to the brief's
# 75,000-125,000 NGN range. Surfaced via `pack_price_minor`.
PRICE_NGN_KOBO: Final[dict[VisaType, int]] = {
    VisaType.UK_STANDARD_VISITOR: 99_000_00,
    VisaType.SCHENGEN_FRANCE: 99_000_00,
    VisaType.PORTUGAL_D8: 125_000_00,
    VisaType.UAE_FREELANCE: 89_000_00,
    VisaType.CANADA_VISITOR: 99_000_00,
}


class PackError(Exception):
    pass


def pack_price_minor(visa_type: VisaType) -> int:
    return PRICE_NGN_KOBO[visa_type]


# ---------------------------------------------------------------------------
# Data assembly
# ---------------------------------------------------------------------------


async def _load_user(db: AsyncSession, *, user_id: UUID) -> User:
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise PackError(f"User {user_id} not found")
    return user


async def _load_connections(
    db: AsyncSession, *, user_id: UUID
) -> list[DataConnection]:
    return list(
        (
            await db.execute(
                select(DataConnection).where(DataConnection.user_id == user_id)
            )
        )
        .scalars()
        .all()
    )


async def _latest_snapshots(
    db: AsyncSession, *, user_id: UUID
) -> list[FinancialSnapshot]:
    rows = list(
        (
            await db.execute(
                select(FinancialSnapshot)
                .where(FinancialSnapshot.user_id == user_id)
                .order_by(
                    FinancialSnapshot.connection_id,
                    FinancialSnapshot.captured_at.desc(),
                )
            )
        )
        .scalars()
        .all()
    )
    seen: set[UUID] = set()
    out: list[FinancialSnapshot] = []
    for snap in rows:
        if snap.connection_id in seen:
            continue
        seen.add(snap.connection_id)
        out.append(snap)
    return out


def _bvn_verified(connections: list[DataConnection]) -> bool:
    for conn in connections:
        if conn.source == ConnectionSource.MONO:
            meta = conn.metadata_json or {}
            if meta.get("bvn"):
                return True
    return False


def _applicant_name(user: User, connections: list[DataConnection]) -> str:
    if user.full_name:
        return user.full_name
    for conn in connections:
        if conn.source == ConnectionSource.MONO:
            meta = conn.metadata_json or {}
            name = meta.get("full_name")
            if isinstance(name, str) and name.strip():
                return name
    return user.email or "Applicant"


# ---------------------------------------------------------------------------
# Public orchestration
# ---------------------------------------------------------------------------


async def purchase(
    db: AsyncSession,
    *,
    user: User,
    visa_type: VisaType,
    travel_purpose: str,
    target_country: str,
    trip_start: date,
    trip_end: date,
    callback_url: str,
) -> VisaPack:
    """Create a VisaPack in AWAITING_PAYMENT and initialize Paystack."""
    if not user.email:
        raise PackError("User has no email on file; cannot initialize Paystack")

    score = await scoring.latest_score(db, user_id=user.id)
    price_minor = pack_price_minor(visa_type)

    pack = VisaPack(
        user_id=user.id,
        trust_score_id=score.id if score is not None else None,
        visa_type=visa_type,
        status=PackStatus.AWAITING_PAYMENT,
        inputs={
            "travel_purpose": travel_purpose,
            "target_country": target_country,
            "trip_start": trip_start.isoformat(),
            "trip_end": trip_end.isoformat(),
        },
        price_minor=price_minor,
        currency="NGN",
        paystack_reference=paystack.generate_reference(),
    )
    db.add(pack)
    await db.flush()

    init_data = await paystack.initialize_transaction(
        email=user.email,
        amount_minor=price_minor,
        reference=pack.paystack_reference or "",
        callback_url=callback_url,
        currency="NGN",
        metadata={
            "pack_id": str(pack.id),
            "user_id": str(user.id),
            "visa_type": visa_type.value,
        },
    )
    auth_url = init_data.get("authorization_url")
    if not isinstance(auth_url, str):
        raise PackError("Paystack initialize: missing authorization_url")
    pack.paystack_authorization_url = auth_url
    pack.paystack_status = "initialized"
    await db.commit()
    await db.refresh(pack)
    return pack


async def finalize_paid(
    db: AsyncSession,
    *,
    paystack_reference: str,
    paystack_event_data: dict[str, Any],
) -> VisaPack | None:
    """Webhook entry point. Idempotent: safe to receive the same event twice.

    Returns the updated pack, or None if the reference is unknown (stale or
    not ours — we still return 200 so Paystack stops retrying).
    """
    pack = (
        await db.execute(
            select(VisaPack).where(VisaPack.paystack_reference == paystack_reference)
        )
    ).scalar_one_or_none()
    if pack is None:
        log.info("paystack webhook for unknown reference=%s", paystack_reference)
        return None

    if pack.status in (PackStatus.READY, PackStatus.GENERATING):
        return pack  # idempotent: already processed

    pack.paystack_status = "success"
    pack.paid_at = datetime.utcnow()
    pack.status = PackStatus.PAID
    await db.commit()
    await db.refresh(pack)

    try:
        await render_pack(db, pack=pack)
    except Exception as exc:
        log.exception("pack render failed for pack_id=%s", pack.id)
        pack.status = PackStatus.FAILED
        pack.last_error = str(exc)[:1024]
        await db.commit()
        await db.refresh(pack)
    return pack


async def render_pack(db: AsyncSession, *, pack: VisaPack) -> VisaPack:
    """Compute score (if missing) -> generate narrative -> render PDF -> persist."""
    pack.status = PackStatus.GENERATING
    await db.commit()

    user = await _load_user(db, user_id=pack.user_id)
    connections = await _load_connections(db, user_id=user.id)
    snapshots = await _latest_snapshots(db, user_id=user.id)

    score_row: TrustScore | None = None
    if pack.trust_score_id is not None:
        score_row = (
            await db.execute(
                select(TrustScore).where(TrustScore.id == pack.trust_score_id)
            )
        ).scalar_one_or_none()
    if score_row is None:
        score_row = await scoring.compute_and_persist(db, user_id=user.id)
        pack.trust_score_id = score_row.id

    inputs_summary = score_row.inputs_summary
    rate = float(inputs_summary.get("ngn_to_usd_rate") or 0.0)
    if rate <= 0:
        # Fall back to a fresh rate query if the score didn't carry one.
        rate, _fx_date = await fx.get_rate(
            db, base="NGN", quote="USD", as_of=date.today()
        )

    all_txns: list[dict[str, Any]] = []
    for snap in snapshots:
        all_txns.extend(t for t in snap.normalized_transactions if isinstance(t, dict))

    monthly_table = docgen.build_monthly_table_from_snapshots(all_txns, usd_per_ngn=rate)
    avg_income = docgen.avg_monthly_income_usd(monthly_table)

    bvn_verified = _bvn_verified(connections)
    applicant_name = _applicant_name(user, connections)
    inputs = {
        **inputs_summary,
        "avg_monthly_income_usd": avg_income,
        "bvn_verified": bvn_verified,
        "fx_date": score_row.fx_date.isoformat() if score_row.fx_date else "",
    }

    facts = narrative.GroundedFacts(
        facts={
            "avg_monthly_income_usd": round(avg_income, 2),
            "savings_usd": round(float(inputs_summary.get("savings_usd") or 0.0), 2),
            "trust_score": round(score_row.score, 2),
            "months_observed": float(inputs_summary.get("months_observed") or 0),
            "active_source_count": float(
                inputs_summary.get("active_source_count") or 0
            ),
        },
        qualitative={
            "applicant_name": applicant_name,
            "tier": score_row.tier,
            "target_country": str(pack.inputs.get("target_country", "")),
            "trip_start": str(pack.inputs.get("trip_start", "")),
            "trip_end": str(pack.inputs.get("trip_end", "")),
            "fx_date": inputs["fx_date"],
            "bvn_verified": "yes" if bvn_verified else "no",
        },
    )

    if not get_settings().anthropic_api_key.get_secret_value():
        # No API key: fall back to a deterministic, factual narrative built
        # from the grounded facts. Useful for CI/dev environments and the
        # offline demo path.
        narrative_text = _fallback_narrative(facts=facts, applicant_name=applicant_name)
        grounding_meta: dict[str, Any] = {"source": "fallback"}
    else:
        result = await narrative.generate_narrative(
            visa_type=pack.visa_type,
            facts=facts,
            target_country=str(pack.inputs.get("target_country", "")),
            travel_purpose=str(pack.inputs.get("travel_purpose", "")),
            trip_start=str(pack.inputs.get("trip_start", "")),
            trip_end=str(pack.inputs.get("trip_end", "")),
        )
        ok, unsupported = narrative.validate_grounding(result.text, facts)
        narrative_text = result.text
        grounding_meta = {
            "source": "claude",
            "model": result.model,
            "validated": ok,
            "unsupported_numbers": unsupported,
            "facts_supplied": result.grounding.get("facts_supplied", []),
            "tokens": {
                "input": result.input_tokens,
                "output": result.output_tokens,
                "cache_read": result.cache_read_input_tokens,
                "cache_creation": result.cache_creation_input_tokens,
            },
        }

    score_payload = {
        "score": score_row.score,
        "tier": score_row.tier,
        "model_version": score_row.model_version,
        "computed_at": score_row.computed_at.strftime("%Y-%m-%d %H:%M UTC"),
        "signals": score_row.signals,
        "red_flags": score_row.red_flags,
    }

    rendered = docgen.render_pack_pdf(
        visa_type=pack.visa_type,
        pack_id=str(pack.id),
        applicant_name=applicant_name,
        travel_purpose=str(pack.inputs.get("travel_purpose", "")),
        trip_start=str(pack.inputs.get("trip_start", "")),
        trip_end=str(pack.inputs.get("trip_end", "")),
        score_payload=score_payload,
        inputs=inputs,
        monthly_table=monthly_table,
        narrative_text=narrative_text,
    )

    pack.narrative_text = narrative_text
    pack.narrative_grounding = grounding_meta
    pack.pdf_bytes = rendered.pdf_bytes
    pack.pdf_sha256 = rendered.sha256
    pack.pdf_size = rendered.size
    pack.status = PackStatus.READY
    pack.last_error = None
    await db.commit()
    await db.refresh(pack)
    return pack


def _fallback_narrative(
    *, facts: narrative.GroundedFacts, applicant_name: str
) -> str:
    """Deterministic narrative used when no Claude API key is configured.

    Strictly factual, no embellishment, every number from grounded facts.
    """
    f = facts.facts
    income = f.get("avg_monthly_income_usd", 0.0)
    savings = f.get("savings_usd", 0.0)
    score = f.get("trust_score", 0.0)
    months = int(f.get("months_observed", 0))
    sources = int(f.get("active_source_count", 0))
    return (
        f"This pack documents the financial position of {applicant_name} as "
        f"observed across {sources} independent data source(s) over the "
        f"preceding {months} month period. Average monthly inflows, "
        f"converted to USD at the exchange rate recorded on the cover page, "
        f"are ${income:,.2f}. The applicant's verifiable liquid balance at "
        f"issuance is ${savings:,.2f}.\n\n"
        f"On the basis of these figures and the signal breakdown overleaf, "
        f"Signet's rule-based scoring engine produced a composite trust score "
        f"of {score:.2f} (tier displayed on cover). The score is computed "
        f"deterministically from the underlying transactions; no synthetic "
        f"data is introduced and the methodology is published for adjudicator "
        f"review.\n\n"
        f"The applicant respectfully invites the adjudicator to verify any "
        f"claim in this document against the source transactions, which are "
        f"retained for audit and accessible via the verification URL on each "
        f"page footer."
    )


async def get_user_pack(
    db: AsyncSession, *, user_id: UUID, pack_id: UUID
) -> VisaPack | None:
    return (
        await db.execute(
            select(VisaPack).where(
                VisaPack.id == pack_id, VisaPack.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def list_user_packs(
    db: AsyncSession, *, user_id: UUID
) -> list[VisaPack]:
    return list(
        (
            await db.execute(
                select(VisaPack)
                .where(VisaPack.user_id == user_id)
                .order_by(VisaPack.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
