from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from tradex_research.report import REPORT_SCHEMA, ReportDraft, ResearchReport, Verdict
from tradex_research.testing import draft

UNSUPPORTED = {"minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems", "pattern"}


def _walk(node: object) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            found.extend(_walk(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_walk(value))
    return found


def test_schema_matches_the_model_and_uses_only_supported_keywords() -> None:
    assert set(REPORT_SCHEMA["properties"]) == set(ReportDraft.model_fields)
    assert REPORT_SCHEMA["required"] == list(REPORT_SCHEMA["properties"])
    for node in _walk(REPORT_SCHEMA):
        assert not UNSUPPORTED & set(node)
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert node["required"] == list(node["properties"])  # type: ignore[call-overload]


def test_a_valid_draft_parses_and_the_report_is_stamped_by_tradex() -> None:
    parsed = ReportDraft.model_validate(draft())
    assert parsed.verdict is Verdict.BULLISH
    report = ResearchReport(
        **parsed.model_dump(), symbol="AAPL", as_of=datetime(2026, 12, 5, tzinfo=UTC), model="m"
    )
    assert report.symbol == "AAPL"


@pytest.mark.parametrize(
    "bad",
    [
        {"conviction": 0},
        {"conviction": 6},
        {"horizon_days": 0},
        {"verdict": "strong buy"},
        {"sources": []},
        {"sources": [{"title": "x", "url": "javascript:alert(1)", "published": "unknown"}]},
        {"thesis": ""},
        {"extra_field": 1},
    ],
)
def test_invalid_drafts_are_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ReportDraft.model_validate(draft(**bad))


def test_the_model_cannot_set_symbol_or_time() -> None:
    with pytest.raises(ValidationError):
        ReportDraft.model_validate(draft(symbol="TSLA"))
