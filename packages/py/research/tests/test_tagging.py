from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from tradex_core.clock import FixedClock
from tradex_research.budget import BudgetExceededError, InMemorySpendLedger, SpendBudget
from tradex_research.tagging import (
    TAG_SCHEMA,
    AnthropicBatches,
    BatchNotReadyError,
    NewsArticle,
    NewsTag,
    NewsTagger,
    news_signals,
)
from tradex_research.testing import ScriptedBatches, message, tag_reply, text

NOW = datetime(2026, 12, 5, 22, tzinfo=UTC)


def _article(i: int, symbol: str = "AAPL") -> NewsArticle:
    return NewsArticle(f"a{i}", symbol, f"headline {i}", "summary", "src", f"https://n/{i}", NOW)


def _tagger(
    api: ScriptedBatches, cap: Decimal = Decimal(150)
) -> tuple[NewsTagger, InMemorySpendLedger, list[float]]:
    ledger = InMemorySpendLedger()
    slept: list[float] = []
    budget = SpendBudget(ledger, FixedClock(NOW), monthly_cap=cap)
    return NewsTagger(api, budget, FixedClock(NOW), sleep=slept.append), ledger, slept


def test_tags_a_batch_and_records_the_discounted_cost() -> None:
    api = ScriptedBatches(
        replies={
            "news-0": tag_reply(),
            "news-1": tag_reply("negative", "medium", "legal", catalyst=False),
            "news-2": None,  # errored request
            "news-3": tag_reply(stop_reason="max_tokens"),
            "news-4": message([text("not json")]),
            "unknown": tag_reply(),
        },
        statuses=["in_progress", "ended"],
    )
    tagger, ledger, slept = _tagger(api)
    result = tagger.tag([_article(i) for i in range(5)], poll_seconds=5)
    assert set(result.tags) == {"a0", "a1"}
    assert result.failed == ("a2", "a3", "a4")
    assert slept == [5]
    assert ledger.entries[0].purpose == "news_tagging"
    # billed: 3 x (300 in, 60 out) + the non-JSON reply (1000 in, 500 out), Haiku, half price
    assert result.cost_usd == Decimal("0.000265")
    request = api.submitted[0][0]
    assert request["custom_id"] == "news-0"
    assert request["params"]["model"] == "claude-haiku-5-5"
    assert "<untrusted_data" in request["params"]["messages"][0]["content"]
    assert request["params"]["output_config"]["format"]["schema"] == TAG_SCHEMA


def test_schema_matches_the_tag_model() -> None:
    assert set(TAG_SCHEMA["properties"]) == set(NewsTag.model_fields)


def test_unfinished_batch_raises_with_the_batch_to_collect_later() -> None:
    api = ScriptedBatches(statuses=["in_progress"])
    tagger, ledger, slept = _tagger(api)
    with pytest.raises(BatchNotReadyError) as err:
        tagger.tag([_article(1)], poll_seconds=1, max_polls=3)
    assert err.value.submitted.batch_id == "msgbatch_1"
    assert slept == [1, 1, 1]
    assert ledger.entries == []


def test_budget_and_submit_failures() -> None:
    tagger, _, _ = _tagger(ScriptedBatches(), cap=Decimal(0))
    with pytest.raises(BudgetExceededError):
        tagger.submit([_article(1)])
    with pytest.raises(ValueError, match="nothing"):
        tagger.submit([])
    api = ScriptedBatches(fail_create=RuntimeError("down"))
    tagger, _, _ = _tagger(api, cap=Decimal("0.31"))  # $0.01/day: room for one reservation
    with pytest.raises(RuntimeError):
        tagger.submit([_article(1)])
    api.fail_create = None
    tagger.submit([_article(1)])  # the failed submit released its reservation


def test_news_signals_weight_by_relevance() -> None:
    arts = [_article(1), _article(2), _article(3, "MSFT"), _article(4)]
    tags = {
        "a1": NewsTag.model_validate(
            {
                "sentiment": "positive",
                "relevance": "high",
                "event_type": "earnings",
                "catalyst": True,
                "summary": "s",
            }
        ),
        "a2": NewsTag.model_validate(
            {
                "sentiment": "negative",
                "relevance": "high",
                "event_type": "legal",
                "catalyst": False,
                "summary": "s",
            }
        ),
        "a3": NewsTag.model_validate(
            {
                "sentiment": "negative",
                "relevance": "low",
                "event_type": "macro",
                "catalyst": False,
                "summary": "s",
            }
        ),
    }
    signals = news_signals(arts, tags)
    assert signals["AAPL"].score == 0
    assert (signals["AAPL"].articles, signals["AAPL"].catalysts, signals["AAPL"].red_flags) == (
        2,
        1,
        1,
    )
    assert signals["MSFT"].score == -1


class _SdkBatches:
    def __init__(self) -> None:
        self.requests: Any = None

    def create(self, requests: Any) -> Any:
        self.requests = requests
        return SimpleNamespace(id="b1")

    def retrieve(self, batch_id: str) -> Any:
        return SimpleNamespace(processing_status="ended")

    def results(self, batch_id: str) -> Any:
        ok = SimpleNamespace(type="succeeded", message="m")
        bad = SimpleNamespace(type="errored", message=None)
        return [
            SimpleNamespace(custom_id="x", result=ok),
            SimpleNamespace(custom_id="y", result=bad),
        ]


def test_real_batches_adapter_maps_the_sdk() -> None:
    sdk = _SdkBatches()
    adapter = AnthropicBatches(SimpleNamespace(messages=SimpleNamespace(batches=sdk)))
    assert adapter.create([{"custom_id": "x"}]) == "b1"
    assert adapter.status("b1") == "ended"
    assert list(adapter.results("b1")) == [("x", "m"), ("y", None)]


def test_default_batches_adapter_builds_an_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")
    assert AnthropicBatches() is not None
