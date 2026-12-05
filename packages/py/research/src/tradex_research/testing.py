"""Test doubles: a scripted Messages API and in-memory research data. No network, ever."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from anthropic.types import Message

from tradex_research.tools import DataUnavailableError, JsonObj


def usage(
    input_tokens: int = 1000,
    output_tokens: int = 500,
    *,
    cache_read: int = 0,
    cache_write: int = 0,
    web_searches: int = 0,
) -> dict[str, Any]:
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_input_tokens": cache_read,
        "cache_creation_input_tokens": cache_write,
        "server_tool_use": {"web_search_requests": web_searches, "web_fetch_requests": 0},
    }


def message(
    content: Sequence[Mapping[str, Any]],
    stop_reason: str = "end_turn",
    *,
    usage_: Mapping[str, Any] | None = None,
    container: str | None = None,
) -> Message:
    raw: dict[str, Any] = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": list(content),
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": dict(usage_ or usage()),
    }
    if container is not None:
        raw["container"] = {"id": container, "expires_at": "2026-12-06T00:00:00Z"}
    return Message.model_validate(raw)


def text(value: str) -> dict[str, Any]:
    return {"type": "text", "text": value}


def tool_use(name: str, args: Mapping[str, Any], id_: str = "toolu_1") -> dict[str, Any]:
    return {"type": "tool_use", "id": id_, "name": name, "input": dict(args)}


def web_search(url: str, title: str = "Result") -> list[dict[str, Any]]:
    return [
        {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"q": "x"}},
        {
            "type": "web_search_tool_result",
            "tool_use_id": "srvtoolu_1",
            "content": [
                {
                    "type": "web_search_result",
                    "url": url,
                    "title": title,
                    "encrypted_content": "enc",
                    "page_age": None,
                }
            ],
        },
    ]


def draft(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "verdict": "bullish",
        "conviction": 3,
        "horizon_days": 20,
        "thesis": "Trend and earnings momentum are aligned.",
        "bull_case": "Revenue growth accelerating.",
        "bear_case": "Valuation stretched.",
        "catalysts": [{"event": "Earnings", "date": "2026-12-12", "impact": "positive"}],
        "risks": [{"risk": "Guidance cut", "severity": "medium"}],
        "red_flags": [],
        "invalidation": "Close below the 200-day average.",
        "upcoming_events": [{"type": "earnings", "date": "2026-12-12"}],
        "sources": [
            {"title": "Story", "url": "https://news.example/story", "published": "2026-12-04"}
        ],
        "data_quality_notes": "none",
    }
    base.update(overrides)
    return base


def report_text(**overrides: Any) -> dict[str, Any]:
    return text(json.dumps(draft(**overrides)))


@dataclass
class ScriptedMessages:
    """Returns the scripted responses in order and records a deep copy of every request."""

    responses: list[Message | Exception]
    calls: list[dict[str, Any]] = field(default_factory=list)

    def create(self, **params: Any) -> Message:
        self.calls.append(copy.deepcopy(params))
        if not self.responses:
            raise AssertionError("unexpected extra request")
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


@dataclass
class StaticResearchData:
    """In-memory data; symbols missing from ``profiles`` raise DataUnavailableError."""

    profiles: dict[str, JsonObj] = field(default_factory=dict)
    news_items: list[JsonObj] = field(default_factory=list)
    calls: list[tuple[str, str]] = field(default_factory=list)

    def _known(self, kind: str, symbol: str) -> None:
        self.calls.append((kind, symbol))
        if symbol not in self.profiles:
            raise DataUnavailableError(f"no data for {symbol}")

    def quant_profile(self, symbol: str) -> JsonObj:
        self._known("quant_profile", symbol)
        return self.profiles[symbol]

    def price_history(self, symbol: str, days: int) -> Sequence[JsonObj]:
        self._known("price_history", symbol)
        return [{"date": "2026-12-04", "close": 100.0, "days": days}]

    def news(self, symbol: str, days: int) -> Sequence[JsonObj]:
        self._known("news", symbol)
        return self.news_items

    def filings(self, symbol: str) -> Sequence[JsonObj]:
        self._known("filings", symbol)
        return []

    def earnings_calendar(self, symbol: str) -> JsonObj:
        self._known("earnings_calendar", symbol)
        return {"next": "unknown"}


@dataclass
class ScriptedBatches:
    """Batches fake: ``statuses`` are returned in order (last one repeats); ``replies`` maps a
    custom_id to its message (None = errored/expired request)."""

    replies: dict[str, Message | None] = field(default_factory=dict)
    statuses: list[str] = field(default_factory=lambda: ["ended"])
    submitted: list[list[dict[str, Any]]] = field(default_factory=list)
    fail_create: Exception | None = None

    def create(self, requests: list[dict[str, Any]]) -> str:
        if self.fail_create is not None:
            raise self.fail_create
        self.submitted.append(copy.deepcopy(requests))
        return f"msgbatch_{len(self.submitted)}"

    def status(self, batch_id: str) -> str:
        return self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]

    def results(self, batch_id: str) -> list[tuple[str, Message | None]]:
        return list(self.replies.items())


def tag_reply(
    sentiment: str = "positive",
    relevance: str = "high",
    event_type: str = "earnings",
    *,
    catalyst: bool = True,
    stop_reason: str = "end_turn",
) -> Message:
    body = {
        "sentiment": sentiment,
        "relevance": relevance,
        "event_type": event_type,
        "catalyst": catalyst,
        "summary": "Beat estimates.",
    }
    return message([text(json.dumps(body))], stop_reason, usage_=usage(300, 60))
