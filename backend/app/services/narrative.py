"""Claude Sonnet 4.6 narrative generation for visa packs.

The system prompt encodes the embassy-specific tone, the per-route checklist,
and the strict grounding contract. We mark it for ephemeral prompt caching so
repeat generations for the same visa type reuse the cached prefix.

Anti-hallucination contract:
  1. Every quantitative claim in the narrative must map to a value in the
     `grounded_facts` dict that we hand the model. We pass these as a
     structured JSON object inside the user message.
  2. After generation we run `validate_grounding` which scans the prose for
     numeric tokens and confirms each is within tolerance of a fact.
  3. If validation fails the orchestrator either rejects the narrative or
     surfaces the specific unsupported claim for human review.

We never let the model invent income figures, embassy thresholds, or
applicant identifiers; those come from `grounded_facts`.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Final

from anthropic import APIError, AsyncAnthropic

from app.core.config import get_settings
from app.models import VisaType

log = logging.getLogger(__name__)

CLAUDE_MODEL: Final[str] = "claude-sonnet-4-6"
MAX_TOKENS: Final[int] = 1500

# Numeric tolerance when reconciling generated numbers against grounded facts.
# 1% tolerance lets the model round (e.g. $1,234.56 -> $1,235) without breaking.
NUMERIC_TOLERANCE: Final[float] = 0.01

_NUMBER_RE: Final[re.Pattern[str]] = re.compile(
    r"\$?\s*([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?)"
)


class NarrativeError(Exception):
    pass


_VISA_SYSTEM_PROMPTS: Final[dict[VisaType, str]] = {
    VisaType.UK_STANDARD_VISITOR: (
        "You are an expert visa documentation writer authoring a financial "
        "narrative for a UK Standard Visitor visa application. Tone: formal "
        "British English, third-person, present tense. Length: 4-6 paragraphs. "
        "Address the adjudicator directly but never address them by title. "
        "Anchor every claim to specific numbers from the grounded_facts JSON "
        "you receive — do NOT invent figures, dates, or sources. Where the "
        "applicant's profile is unconventional (remote crypto-denominated "
        "income, multi-source aggregation), preempt rejection reasons by "
        "explaining the data trail in plain English. Reference UK Immigration "
        "Rules Appendix V where relevant but never speculate about specific "
        "case outcomes. Your output is the narrative prose only — no markdown "
        "headings, no bullet points, no preamble."
    ),
    VisaType.SCHENGEN_FRANCE: (
        "You are an expert visa documentation writer authoring a financial "
        "narrative for a Schengen short-stay visa application via France. "
        "Tone: formal English, third-person. Length: 4-6 paragraphs. Anchor "
        "every claim to grounded_facts. Reference Schengen Visa Code Article "
        "21 (sufficient means of subsistence) where relevant. Output prose only."
    ),
    VisaType.PORTUGAL_D8: (
        "You are an expert visa documentation writer authoring a financial "
        "narrative for a Portugal D8 (digital nomad) residency visa. Tone: "
        "formal English, third-person. Length: 5-7 paragraphs. The D8 income "
        "threshold is approximately EUR 3,480/month and the savings threshold "
        "is approximately EUR 11,040 — reference these only if the applicant "
        "meets them. Anchor every claim to grounded_facts. Output prose only."
    ),
    VisaType.UAE_FREELANCE: (
        "You are an expert visa documentation writer authoring a financial "
        "narrative for a UAE Freelance Permit application. Tone: formal "
        "English, third-person. Length: 4-6 paragraphs. Anchor every claim to "
        "grounded_facts. Output prose only."
    ),
    VisaType.CANADA_VISITOR: (
        "You are an expert visa documentation writer authoring a financial "
        "narrative for a Canada Temporary Resident (visitor) visa. Tone: "
        "formal English, third-person. Length: 4-6 paragraphs. Reference IRCC "
        "guidance on dual intent and proof of funds where relevant. Anchor "
        "every claim to grounded_facts. Output prose only."
    ),
}


@dataclass(frozen=True)
class GroundedFacts:
    """Structured numeric facts the narrative is allowed to reference.

    Keys are short identifiers (e.g. `avg_monthly_income_usd`); values are
    floats. The model receives these inside the user message so it can quote
    them verbatim. The validator parses every number from the generated
    narrative and confirms it matches one of these (within tolerance).
    """

    facts: dict[str, float] = field(default_factory=dict)
    qualitative: dict[str, str] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(
            {"numeric": self.facts, "qualitative": self.qualitative},
            sort_keys=True,
            ensure_ascii=False,
        )


@dataclass(frozen=True)
class NarrativeResult:
    text: str
    model: str
    grounding: dict[str, Any]
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


_client_singleton: AsyncAnthropic | None = None


def _client() -> AsyncAnthropic:
    global _client_singleton
    if _client_singleton is None:
        api_key = get_settings().anthropic_api_key.get_secret_value()
        if not api_key:
            raise NarrativeError("ANTHROPIC_API_KEY is not configured")
        _client_singleton = AsyncAnthropic(api_key=api_key)
    return _client_singleton


def _user_message(
    *,
    facts: GroundedFacts,
    travel_purpose: str,
    trip_start: str,
    trip_end: str,
    target_country: str,
) -> str:
    return (
        "Write the financial narrative section for this applicant.\n\n"
        f"Target country: {target_country}\n"
        f"Stated travel purpose: {travel_purpose}\n"
        f"Intended dates of stay: {trip_start} to {trip_end}\n\n"
        "grounded_facts (the only numeric source you may reference):\n"
        f"{facts.to_json()}\n\n"
        "Write the narrative now. Reference numbers verbatim from "
        "grounded_facts. Do not invent additional figures."
    )


async def generate_narrative(
    *,
    visa_type: VisaType,
    facts: GroundedFacts,
    target_country: str,
    travel_purpose: str,
    trip_start: str,
    trip_end: str,
) -> NarrativeResult:
    """Call Claude Sonnet 4.6, return the prose plus token usage."""
    system_text = _VISA_SYSTEM_PROMPTS[visa_type]
    try:
        message = await _client().messages.create(
            model=CLAUDE_MODEL,
            max_tokens=MAX_TOKENS,
            system=[
                {
                    "type": "text",
                    "text": system_text,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[
                {
                    "role": "user",
                    "content": _user_message(
                        facts=facts,
                        travel_purpose=travel_purpose,
                        trip_start=trip_start,
                        trip_end=trip_end,
                        target_country=target_country,
                    ),
                }
            ],
        )
    except APIError as exc:
        raise NarrativeError(f"Claude API error: {exc}") from exc

    text_parts: list[str] = []
    for block in message.content:
        if getattr(block, "type", None) == "text":
            text_parts.append(getattr(block, "text", ""))
    text = "\n".join(t for t in text_parts if t).strip()
    if not text:
        raise NarrativeError("Claude returned no text content")

    usage = message.usage
    return NarrativeResult(
        text=text,
        model=message.model,
        grounding={"facts_supplied": list(facts.facts.keys())},
        cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
    )


# ---------------------------------------------------------------------------
# Grounding validator
# ---------------------------------------------------------------------------


def _parse_number(token: str) -> float | None:
    cleaned = token.replace(",", "").lstrip("$").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def validate_grounding(
    text: str, facts: GroundedFacts, *, tolerance: float = NUMERIC_TOLERANCE
) -> tuple[bool, list[str]]:
    """Return (ok, unsupported_numbers).

    A number is considered supported if its absolute relative distance to
    *some* grounded fact is within `tolerance`, OR if its raw integer form
    appears in any qualitative string (e.g. years like "2026").

    Trivial small integers (<=12) — months, days, paragraph counts — are
    skipped because they aren't financial claims.
    """
    fact_values = list(facts.facts.values())
    unsupported: list[str] = []
    seen: set[str] = set()
    for match in _NUMBER_RE.finditer(text):
        token = match.group(0).strip()
        if token in seen:
            continue
        seen.add(token)
        value = _parse_number(token)
        if value is None:
            continue
        if value <= 12 and "." not in token and "$" not in token:
            continue  # trivial small integer
        if any(
            abs(value - fv) <= max(abs(fv), 1.0) * tolerance for fv in fact_values
        ):
            continue
        if any(token.replace(",", "") in q for q in facts.qualitative.values()):
            continue
        unsupported.append(token)
    return (len(unsupported) == 0, unsupported)
