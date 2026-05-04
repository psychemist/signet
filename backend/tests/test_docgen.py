"""Smoke tests for the WeasyPrint pack renderer.

These actually render a PDF in-memory and check the byte signature so we
catch template regressions (StrictUndefined will explode on missing context).

Requires the WeasyPrint native deps (libpango, libcairo). On macOS:
    brew install pango cairo gdk-pixbuf libffi
The CI/Render container installs these via apt; see backend/Dockerfile.
"""
from __future__ import annotations

import pytest

try:
    import weasyprint  # noqa: F401

    from app.services import docgen
except (ImportError, OSError) as exc:
    pytest.skip(
        f"WeasyPrint native deps unavailable: {exc}", allow_module_level=True
    )

from app.models import VisaType


def _score_payload() -> dict[str, object]:
    return {
        "score": 72.5,
        "tier": "silver",
        "model_version": "rule-v1",
        "computed_at": "2026-05-04 12:00 UTC",
        "signals": {
            name: {"score": 70.0}
            for name, _ in docgen.SIGNAL_LABELS
        },
        "red_flags": [
            {
                "code": "low_activity",
                "message": "Average monthly transaction count is low.",
                "severity": "low",
            }
        ],
    }


def _inputs() -> dict[str, object]:
    return {
        "ngn_to_usd_rate": 1 / 1600.0,
        "savings_usd": 8500.0,
        "months_observed": 6,
        "tx_count": 142,
        "active_source_count": 2,
        "avg_monthly_income_usd": 4500.0,
        "bvn_verified": True,
        "fx_date": "2026-05-04",
    }


def test_render_produces_pdf_bytes() -> None:
    rendered = docgen.render_pack_pdf(
        visa_type=VisaType.UK_STANDARD_VISITOR,
        pack_id="00000000-0000-0000-0000-000000000001",
        applicant_name="Test Applicant",
        travel_purpose="Business meeting in London",
        trip_start="2026-09-15",
        trip_end="2026-09-22",
        score_payload=_score_payload(),
        inputs=_inputs(),
        monthly_table=[
            {"month": "2026-01", "credit": 4500.0, "debit": 1200.0, "count": 23},
            {"month": "2026-02", "credit": 4500.0, "debit": 1100.0, "count": 19},
        ],
        narrative_text="A short test narrative grounded in the facts.",
    )
    assert rendered.pdf_bytes.startswith(b"%PDF")
    assert rendered.size > 1000
    assert len(rendered.sha256) == 64


def test_avg_monthly_income_handles_empty() -> None:
    assert docgen.avg_monthly_income_usd([]) == 0.0


def test_avg_monthly_income_averages_credits_only() -> None:
    table = [
        {"month": "2026-01", "credit": 4000.0, "debit": 0.0, "count": 5},
        {"month": "2026-02", "credit": 5000.0, "debit": 0.0, "count": 5},
        {"month": "2026-03", "credit": 0.0, "debit": 100.0, "count": 1},
    ]
    assert docgen.avg_monthly_income_usd(table) == 4500.0
