import json
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import anthropic
import httpx2
import pytest

from tradex_core.clock import FixedClock
from tradex_research.agent import (
    AgentConfig,
    AnthropicMessages,
    Outcome,
    ResearchAgent,
)
from tradex_research.budget import InMemorySpendLedger, SpendBudget
from tradex_research.prompts import SYSTEM_PROMPT
from tradex_research.testing import (
    ScriptedMessages,
    StaticResearchData,
    message,
    report_text,
    text,
    tool_use,
    usage,
    web_search,
)
from tradex_research.tools import ToolBox

NOW = datetime(2026, 12, 5, 23, tzinfo=UTC)
NEWS_URL = "https://news.example/story"


def _agent(
    responses: list[Any],
    *,
    config: AgentConfig | None = None,
    monthly_cap: Decimal = Decimal(150),
    news: list[Mapping[str, Any]] | None = None,
) -> tuple[ResearchAgent, ScriptedMessages, InMemorySpendLedger]:
    api = ScriptedMessages(responses)
    data = StaticResearchData(
        profiles={"AAPL": {"composite": 80}},
        news_items=news if news is not None else [{"headline": "h", "url": NEWS_URL}],
    )
    ledger = InMemorySpendLedger()
    budget = SpendBudget(ledger, FixedClock(NOW), monthly_cap=monthly_cap)
    agent = ResearchAgent(api, ToolBox(data), budget, FixedClock(NOW), config)
    return agent, api, ledger


def test_full_deep_dive_with_tools_and_a_cited_report() -> None:
    agent, api, ledger = _agent(
        [
            message([tool_use("get_quant_profile", {"symbol": "AAPL"})], "tool_use"),
            message(
                [
                    tool_use("get_news", {"symbol": "AAPL", "days": 7}, "toolu_2"),
                    tool_use("place_order", {"symbol": "AAPL"}, "toolu_3"),  # injected
                ],
                "tool_use",
            ),
            message([report_text()], usage_=usage(2000, 800, cache_read=5000)),
        ]
    )
    result = agent.research("aapl")
    assert result.ok, result.detail
    assert result.report is not None
    assert result.report.symbol == "AAPL"
    assert result.report.as_of == NOW
    assert result.report.model == "claude-opus-5-5"
    assert result.unverified_sources == ()
    assert result.turns == 3
    assert len(ledger.entries) == 3
    assert result.cost_usd == sum(e.cost_usd for e in ledger.entries)
    first = api.calls[0]
    assert first["system"][0]["text"] == SYSTEM_PROMPT
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert first["output_config"]["format"]["type"] == "json_schema"
    assert first["output_config"]["effort"] == "medium"
    assert "AAPL" in first["messages"][0]["content"]
    assert "2026-12-05" in first["messages"][0]["content"]
    results = api.calls[2]["messages"][-1]["content"]
    assert results[0]["tool_use_id"] == "toolu_2"
    assert results[0]["content"].startswith("<untrusted_data")
    assert results[1]["is_error"] is True
    assert "unknown tool" in results[1]["content"]


def test_sources_the_model_never_retrieved_are_flagged() -> None:
    fake = "https://made-up.example/x"
    agent, _, _ = _agent(
        [
            message([*web_search("https://web.example/a/")], "pause_turn", container="c1"),
            message(
                [
                    report_text(
                        sources=[
                            {"title": "a", "url": "https://WEB.example/a", "published": "unknown"},
                            {"title": "b", "url": fake, "published": "unknown"},
                        ]
                    )
                ]
            ),
        ]
    )
    result = agent.research("AAPL")
    assert result.ok
    assert result.unverified_sources == (fake,)


def test_pause_turn_is_sent_back_unchanged_with_the_container() -> None:
    agent, api, _ = _agent(
        [message(web_search(NEWS_URL), "pause_turn", container="cont_1"), message([report_text()])]
    )
    assert agent.research("AAPL").ok
    second = api.calls[1]
    assert second["container"] == "cont_1"
    assert second["messages"][-1]["role"] == "assistant"
    assert "container" not in api.calls[0]


def test_refusal_and_truncation_never_produce_a_report() -> None:
    agent, _, _ = _agent([message([], "refusal")])
    refused = agent.research("AAPL")
    assert refused.outcome is Outcome.REFUSED
    assert refused.report is None
    agent, _, _ = _agent([message([tool_use("get_news", {"symbol": "AA"})], "max_tokens")])
    assert agent.research("AAPL").outcome is Outcome.TRUNCATED


def test_invalid_report_gets_one_repair_then_fails() -> None:
    agent, api, _ = _agent([message([report_text(conviction=9)]), message([report_text()])])
    assert agent.research("AAPL").ok
    assert "failed validation" in api.calls[1]["messages"][-1]["content"]
    assert "conviction" in api.calls[1]["messages"][-1]["content"]
    agent, _, _ = _agent([message([text("not json")]), message([report_text(sources=[])])])
    result = agent.research("AAPL")
    assert result.outcome is Outcome.INVALID
    assert "sources" in result.detail


def test_turn_limit() -> None:
    loop = [message([tool_use("get_quant_profile", {"symbol": "AAPL"})], "tool_use")] * 2
    agent, _, _ = _agent(loop, config=AgentConfig(max_turns=2))
    result = agent.research("AAPL")
    assert result.outcome is Outcome.TURN_LIMIT
    assert result.turns == 2


def test_daily_budget_blocks_the_request_before_it_is_sent() -> None:
    agent, api, ledger = _agent([message([report_text()])], monthly_cap=Decimal(1))
    result = agent.research("AAPL")  # $0.03/day, a request can cost ~$0.37
    assert result.outcome is Outcome.BUDGET
    assert api.calls == []
    assert ledger.entries == []


def test_per_report_cap_stops_a_long_dive() -> None:
    big = usage(50_000, 10_000)
    agent, api, _ = _agent(
        [message([tool_use("get_quant_profile", {"symbol": "AAPL"})], "tool_use", usage_=big)] * 3,
        config=AgentConfig(max_report_cost=Decimal("0.80")),
    )
    result = agent.research("AAPL")
    assert result.outcome is Outcome.BUDGET
    assert "per-report" in result.detail
    assert len(api.calls) == 1


def test_api_errors_are_reported_and_the_reservation_released() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    agent, _, ledger = _agent([anthropic.APIConnectionError(request=request)])
    result = agent.research("AAPL")
    assert result.outcome is Outcome.API_ERROR
    assert ledger.entries == []
    agent, _, _ = _agent([message([report_text()])])
    assert agent.research("AAPL").ok


def test_web_tools_can_be_turned_off_and_config_is_validated() -> None:
    agent, api, _ = _agent([message([report_text()])], config=AgentConfig(web_tools=False))
    agent.research("AAPL")
    assert all("type" not in t for t in api.calls[0]["tools"])
    with pytest.raises(ValueError, match="max_turns"):
        AgentConfig(max_turns=0)
    with pytest.raises(ValueError, match="max_report_cost"):
        AgentConfig(max_report_cost=Decimal(0))


def test_unknown_model_is_refused_at_construction() -> None:
    with pytest.raises(KeyError):
        _agent([], config=AgentConfig(model="claude-unknown"))


class _Stream:
    def __init__(self, final: Any) -> None:
        self.final = final

    def __enter__(self) -> "_Stream":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def get_final_message(self) -> Any:
        return self.final


class _Client:
    def __init__(self, final: Any) -> None:
        self.params: dict[str, Any] = {}
        self.final = final
        self.messages = self

    def stream(self, **params: Any) -> _Stream:
        self.params = params
        return _Stream(self.final)


def test_real_adapter_streams_and_returns_the_final_message() -> None:
    final = message([report_text()])
    client = _Client(final)
    assert AnthropicMessages(client).create(model="m", max_tokens=1) is final
    assert client.params == {"model": "m", "max_tokens": 1}


def test_default_adapter_builds_an_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")
    adapter = AnthropicMessages()
    assert adapter is not None


def test_report_json_round_trips() -> None:
    agent, _, _ = _agent([message([report_text()])])
    report = agent.research("AAPL").report
    assert report is not None
    assert json.loads(report.model_dump_json())["symbol"] == "AAPL"


def test_scripted_fake_fails_loudly_on_an_unexpected_request() -> None:
    with pytest.raises(AssertionError, match="unexpected"):
        ScriptedMessages([]).create(model="m")
