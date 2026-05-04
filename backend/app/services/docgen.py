"""PDF document generation via Jinja2 + WeasyPrint.

The renderer is intentionally pure: it takes a `RenderContext` (already
prepared from the user's score + connection data) and a visa template, and
returns the rendered PDF bytes plus a SHA-256 of the output. No DB access
here; the orchestrator in `services/packs.py` is responsible for shaping the
context and persisting the result.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from weasyprint import HTML

from app.models import VisaType

TEMPLATES_DIR: Final[Path] = Path(__file__).resolve().parent.parent / "templates"

_TEMPLATE_FOR_VISA: Final[dict[VisaType, str]] = {
    VisaType.UK_STANDARD_VISITOR: "visa/uk_standard_visitor.html",
    # Other visa types reuse the UK template for the MVP. Each will get its
    # own template once embassy-specific layouts are validated.
    VisaType.SCHENGEN_FRANCE: "visa/uk_standard_visitor.html",
    VisaType.PORTUGAL_D8: "visa/uk_standard_visitor.html",
    VisaType.UAE_FREELANCE: "visa/uk_standard_visitor.html",
    VisaType.CANADA_VISITOR: "visa/uk_standard_visitor.html",
}

SIGNAL_LABELS: Final[list[tuple[str, str]]] = [
    ("income_stability", "Income stability"),
    ("income_level", "Income level"),
    ("savings_buffer", "Savings buffer"),
    ("transaction_pattern_health", "Pattern health"),
    ("on_chain_credibility", "On-chain credibility"),
    ("source_diversity", "Source diversity"),
    ("identity_strength", "Identity strength"),
]


_env: Environment | None = None


def _jinja_env() -> Environment:
    global _env
    if _env is None:
        _env = Environment(
            loader=FileSystemLoader(str(TEMPLATES_DIR)),
            autoescape=select_autoescape(["html", "xml"]),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
    return _env


@dataclass(frozen=True)
class RenderedPack:
    pdf_bytes: bytes
    sha256: str
    size: int


def _bucket_monthly_for_table(
    transactions: list[dict[str, Any]], usd_per_ngn: float
) -> list[dict[str, Any]]:
    """Same monthly bucketing as the scorer but tabular and ordered for display."""
    from app.services.scoring import _bucket_monthly  # local import to avoid cycle

    monthly = _bucket_monthly(transactions, usd_per_ngn=usd_per_ngn)
    rows: list[dict[str, Any]] = []
    for month_key in sorted(monthly.keys()):
        bucket = monthly[month_key]
        rows.append(
            {
                "month": month_key,
                "credit": bucket["credit"],
                "debit": bucket["debit"],
                "count": int(bucket["count"]),
            }
        )
    return rows


def render_pack_pdf(
    *,
    visa_type: VisaType,
    pack_id: str,
    applicant_name: str,
    travel_purpose: str,
    trip_start: str,
    trip_end: str,
    score_payload: dict[str, Any],
    inputs: dict[str, Any],
    monthly_table: list[dict[str, Any]],
    narrative_text: str,
    base_url: str | None = None,
) -> RenderedPack:
    """Render the visa pack template to a PDF byte string.

    `base_url` should be the on-disk templates path so any relative asset URLs
    in the templates resolve correctly (we currently inline all CSS, so this
    is only relevant if a future template adds image/font assets).
    """
    template_name = _TEMPLATE_FOR_VISA[visa_type]
    template = _jinja_env().get_template(template_name)
    context = {
        "doc_title": "Signet Trust Pack",
        "pack_id": pack_id,
        "applicant_name": applicant_name,
        "travel_purpose": travel_purpose,
        "trip_start": trip_start,
        "trip_end": trip_end,
        "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "score": score_payload,
        "inputs": inputs,
        "narrative_text": narrative_text,
        "monthly_table": monthly_table,
        "signal_labels": SIGNAL_LABELS,
    }
    html = template.render(**context)
    pdf_bytes = HTML(
        string=html,
        base_url=base_url or str(TEMPLATES_DIR),
    ).write_pdf()
    if not isinstance(pdf_bytes, bytes):
        # WeasyPrint can return None when target is a path; guard for the
        # narrowed return type since we always pass string mode.
        raise RuntimeError("WeasyPrint returned non-bytes for in-memory render")
    sha = hashlib.sha256(pdf_bytes).hexdigest()
    return RenderedPack(pdf_bytes=pdf_bytes, sha256=sha, size=len(pdf_bytes))


def build_monthly_table_from_snapshots(
    transactions: list[dict[str, Any]], usd_per_ngn: float
) -> list[dict[str, Any]]:
    return _bucket_monthly_for_table(transactions, usd_per_ngn)


def avg_monthly_income_usd(table: list[dict[str, Any]]) -> float:
    credits = [float(row["credit"]) for row in table if row["credit"] > 0]
    if not credits:
        return 0.0
    return sum(credits) / len(credits)


# Re-export for tests
def aggregate_monthly_counts(transactions: list[dict[str, Any]]) -> dict[str, int]:
    """Count transactions per YYYY-MM key — used for sanity tests."""
    counts: dict[str, int] = defaultdict(int)
    for txn in transactions:
        d = txn.get("date")
        if isinstance(d, str) and len(d) >= 7:
            counts[d[:7]] += 1
    return dict(counts)
