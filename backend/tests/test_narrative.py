from __future__ import annotations

from app.services import narrative


def test_grounding_accepts_supported_numbers() -> None:
    facts = narrative.GroundedFacts(
        facts={"income": 4500.0, "savings": 12000.0, "score": 78.5},
    )
    text = "The applicant earns $4,500 monthly with savings of $12,000 and a score of 78.5."
    ok, unsupported = narrative.validate_grounding(text, facts)
    assert ok, f"unsupported: {unsupported}"


def test_grounding_flags_invented_number() -> None:
    facts = narrative.GroundedFacts(facts={"income": 4500.0})
    text = "The applicant earns $4,500 monthly and has $99,999 in offshore accounts."
    ok, unsupported = narrative.validate_grounding(text, facts)
    assert not ok
    assert any("99,999" in u or "99999" in u for u in unsupported)


def test_grounding_skips_trivial_small_integers() -> None:
    facts = narrative.GroundedFacts(facts={"income": 4500.0})
    text = "Across 6 months the applicant earned $4,500 monthly."
    ok, unsupported = narrative.validate_grounding(text, facts)
    assert ok, f"unsupported: {unsupported}"


def test_grounding_within_tolerance_accepted() -> None:
    facts = narrative.GroundedFacts(facts={"income": 4500.0})
    # 4501 is within 1% of 4500 → accepted
    text = "The applicant earns $4,501 monthly."
    ok, unsupported = narrative.validate_grounding(text, facts)
    assert ok, f"unsupported: {unsupported}"


def test_grounding_qualitative_string_match() -> None:
    facts = narrative.GroundedFacts(
        facts={"income": 4500.0},
        qualitative={"trip_start": "2026-09-15"},
    )
    text = "The applicant intends to visit from 2026-09-15 onwards earning $4,500."
    ok, _ = narrative.validate_grounding(text, facts)
    assert ok
