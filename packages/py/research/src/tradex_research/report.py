"""The ``ResearchReport`` (doc 05 §3): the only thing the research agent hands to Tradex.

The model fills a :class:`ReportDraft` through structured outputs; Tradex adds the symbol, the
time and the model name itself, so the model can't mislabel what it researched or when.
``REPORT_SCHEMA`` is the JSON schema sent to the API. It is written by hand because the API
rejects numeric/length constraints; pydantic enforces those on the way back in.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Verdict(enum.StrEnum):
    BULLISH = "bullish"
    NEUTRAL = "neutral"
    BEARISH = "bearish"
    AVOID = "avoid"


class Impact(enum.StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class Severity(enum.StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


CONVICTION_LEVELS = (1, 2, 3, 4, 5)
MAX_HORIZON_DAYS = 365


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Catalyst(_Strict):
    event: str = Field(min_length=1)
    date: str = Field(description='ISO date (YYYY-MM-DD) or "unknown"')
    impact: Impact


class Risk(_Strict):
    risk: str = Field(min_length=1)
    severity: Severity


class UpcomingEvent(_Strict):
    type: str = Field(min_length=1)
    date: str


class Source(_Strict):
    title: str = Field(min_length=1)
    url: str = Field(pattern=r"^https?://")
    published: str


class ReportDraft(_Strict):
    """What the model writes. Every claim must trace back to ``sources``."""

    verdict: Verdict
    conviction: int = Field(ge=1, le=5)
    horizon_days: int = Field(ge=1, le=MAX_HORIZON_DAYS)
    thesis: str = Field(min_length=1, max_length=2000)
    bull_case: str = Field(min_length=1)
    bear_case: str = Field(min_length=1)
    catalysts: list[Catalyst]
    risks: list[Risk]
    red_flags: list[str]
    invalidation: str = Field(min_length=1)
    upcoming_events: list[UpcomingEvent]
    sources: list[Source] = Field(min_length=1)
    data_quality_notes: str


class ResearchReport(ReportDraft):
    """A validated report, stamped by Tradex (not by the model)."""

    symbol: str
    as_of: datetime
    model: str


def _obj(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_STR: dict[str, Any] = {"type": "string"}


def _enum(values: type[enum.StrEnum]) -> dict[str, Any]:
    return {"type": "string", "enum": [v.value for v in values]}


REPORT_SCHEMA: dict[str, Any] = _obj(
    {
        "verdict": _enum(Verdict),
        "conviction": {"type": "integer", "enum": list(CONVICTION_LEVELS)},
        "horizon_days": {"type": "integer"},
        "thesis": _STR,
        "bull_case": _STR,
        "bear_case": _STR,
        "catalysts": {
            "type": "array",
            "items": _obj({"event": _STR, "date": _STR, "impact": _enum(Impact)}),
        },
        "risks": {"type": "array", "items": _obj({"risk": _STR, "severity": _enum(Severity)})},
        "red_flags": {"type": "array", "items": _STR},
        "invalidation": _STR,
        "upcoming_events": {"type": "array", "items": _obj({"type": _STR, "date": _STR})},
        "sources": {
            "type": "array",
            "items": _obj({"title": _STR, "url": _STR, "published": _STR}),
        },
        "data_quality_notes": _STR,
    }
)
