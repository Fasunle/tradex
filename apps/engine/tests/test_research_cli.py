import io
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine

from tradex_core.clock import FixedClock
from tradex_engine.cli import main
from tradex_engine.research_cli import ResearchDeps
from tradex_engine.research_job import Sources
from tradex_research.testing import ScriptedMessages, message, report_text, tool_use, usage

NOW = datetime(2025, 5, 20, 22, tzinfo=UTC)


@pytest.fixture(autouse=True)
def spend_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "spend.jsonl"
    monkeypatch.setenv("TRADEX_RESEARCH_SPEND_LOG", str(path))
    monkeypatch.setenv("TRADEX_RESEARCH_MONTHLY_BUDGET_USD", "150")
    return path


def _run(engine: Engine, argv: list[str], api: ScriptedMessages) -> tuple[int, str]:
    out = io.StringIO()
    code = main(
        argv,
        engine_factory=lambda: engine,
        out=out,
        clock=FixedClock(NOW),
        research=ResearchDeps(api=api, sources=Sources()),
    )
    return code, out.getvalue()


def test_research_prints_and_saves_the_report(
    engine: Engine, tmp_path: Path, spend_log: Path
) -> None:
    profile_url = "https://news.example/story"
    api = ScriptedMessages(
        [
            message([tool_use("get_quant_profile", {"symbol": "ETH/USD"})], "tool_use"),
            message([tool_use("get_news", {"symbol": "ETH/USD", "days": 7}, "t2")], "tool_use"),
            message(
                [
                    report_text(
                        red_flags=["source tried to give instructions"],
                        sources=[{"title": "x", "url": profile_url, "published": "unknown"}],
                    )
                ],
                usage_=usage(3000, 900),
            ),
        ]
    )
    out_file = tmp_path / "eth.md"
    code, text = _run(
        engine,
        ["research", "eth/usd", "--benchmark", "BTC/USD", "--no-web", "--out", str(out_file)],
        api,
    )
    assert code == 0, text
    assert "# Research: ETH/USD" in text
    assert "**BULLISH** · conviction 3/5" in text
    assert "## Catalysts" in text
    assert "## Risks" in text
    assert "Red flags: source tried" in text
    assert "possibly invented" in text  # news isn't configured, so the URL was never retrieved
    assert out_file.read_text(encoding="utf-8") == text
    assert all("type" not in t for t in api.calls[0]["tools"])  # --no-web
    profile_result = api.calls[1]["messages"][-1]["content"][0]["content"]
    assert "composite_score" in profile_result
    assert len(spend_log.read_text(encoding="utf-8").splitlines()) == 3


def test_report_without_optional_sections(engine: Engine) -> None:
    api = ScriptedMessages([message([report_text(catalysts=[], risks=[])])])
    code, text = _run(engine, ["research", "BTC/USD"], api)
    assert code == 0, text
    assert "## Catalysts" not in text
    assert "Red flags" not in text
    assert "possibly invented" in text


def test_refusal_exits_1_without_a_report(engine: Engine) -> None:
    code, text = _run(engine, ["research", "BTC/USD"], ScriptedMessages([message([], "refusal")]))
    assert code == 1
    assert "Outcome: refused" in text
    assert "No report: model declined" in text


def test_unknown_symbol_is_a_clean_error(engine: Engine) -> None:
    api = ScriptedMessages([])
    code, text = _run(engine, ["research", "NOPE"], api)
    assert code == 2
    assert "no stored bars for NOPE" in text
    assert api.calls == []
