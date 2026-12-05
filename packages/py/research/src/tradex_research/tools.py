"""Research tools: read-only data lookups the model may call, and nothing else.

Security (doc 08): the agent gets **no** order, account or key tools. ``ALLOWED_TOOLS`` is the
complete list and a test fails if anything trade-like appears. Everything a tool returns (news,
filings, web pages) is untrusted: it's wrapped in ``<untrusted_data>`` tags the system prompt tells
the model to treat as data only, closing tags inside it are neutralised, and long output is cut.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

JsonObj = Mapping[str, Any]

MAX_RESULT_CHARS = 20_000
MAX_DAYS = 365
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9./\-]{0,14}$")


class ResearchData(Protocol):
    """Where the tools get their data. The engine wires it to the DB and data adapters."""

    def quant_profile(self, symbol: str) -> JsonObj: ...

    def price_history(self, symbol: str, days: int) -> Sequence[JsonObj]: ...

    def news(self, symbol: str, days: int) -> Sequence[JsonObj]: ...

    def filings(self, symbol: str) -> Sequence[JsonObj]: ...

    def earnings_calendar(self, symbol: str) -> JsonObj: ...


class DataUnavailableError(LookupError):
    """The data source has nothing for this request (not configured, unknown symbol, ...)."""


def _schema(**props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


_SYMBOL_PROP = {"type": "string", "description": "Ticker or pair as Tradex knows it, e.g. AAPL"}
_DAYS_PROP = {"type": "integer", "description": f"Calendar days back, 1-{MAX_DAYS}"}

CLIENT_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "get_quant_profile",
        "description": (
            "Tradex's own quant view of the asset: factor scores (0-100 percentile ranks), "
            "trend and volatility statistics, market regime and recent levels. Call this first."
        ),
        "input_schema": _schema(symbol=_SYMBOL_PROP),
    },
    {
        "name": "get_price_history",
        "description": "Daily OHLCV bars from Tradex's database, oldest first.",
        "input_schema": _schema(symbol=_SYMBOL_PROP, days=_DAYS_PROP),
    },
    {
        "name": "get_news",
        "description": "Recent news headlines and summaries with source URLs, newest first.",
        "input_schema": _schema(symbol=_SYMBOL_PROP, days=_DAYS_PROP),
    },
    {
        "name": "get_filings",
        "description": "Latest SEC filings (10-K, 10-Q, 8-K) with links. Equities only.",
        "input_schema": _schema(symbol=_SYMBOL_PROP),
    },
    {
        "name": "get_earnings_calendar",
        "description": "Next and last earnings dates, if known. Equities only.",
        "input_schema": _schema(symbol=_SYMBOL_PROP),
    },
)


def server_tools(max_uses: int) -> list[dict[str, Any]]:
    """Anthropic-hosted web search and fetch; they run on Anthropic's side, read-only."""
    return [
        {"type": "web_search_20260318", "name": "web_search", "max_uses": max_uses},
        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": max_uses},
    ]


ALLOWED_TOOLS = frozenset({t["name"] for t in CLIENT_TOOLS} | {"web_search", "web_fetch"})


def tool_definitions(*, web: bool, max_web_uses: int) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = [{**t, "strict": True} for t in CLIENT_TOOLS]
    if web:
        tools.extend(server_tools(max_web_uses))
    return tools


@dataclass(frozen=True, slots=True)
class ToolResult:
    content: str
    is_error: bool
    urls: frozenset[str]


def wrap_untrusted(source: str, text: str) -> str:
    """Fence untrusted text so it reads as data. A fake closing tag inside can't break out."""
    safe = re.sub(r"</?\s*untrusted_data", "[tag removed]", text, flags=re.IGNORECASE)
    if len(safe) > MAX_RESULT_CHARS:
        safe = safe[:MAX_RESULT_CHARS] + "\n[truncated]"
    return f'<untrusted_data source="{source}">\n{safe}\n</untrusted_data>'


def urls_in(value: Any) -> Iterator[str]:
    """Every ``url`` field anywhere in a JSON-like value."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key == "url" and isinstance(item, str):
                yield item
            else:
                yield from urls_in(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from urls_in(item)


def _symbol(args: Mapping[str, Any]) -> str:
    raw = args.get("symbol")
    symbol = raw.strip().upper() if isinstance(raw, str) else ""
    if not _SYMBOL.match(symbol):
        raise ValueError(f"invalid symbol {raw!r}")
    return symbol


def _days(args: Mapping[str, Any]) -> int:
    raw = args.get("days")
    if not isinstance(raw, int) or isinstance(raw, bool):
        raise ValueError(f"days must be an integer, got {raw!r}")
    return max(1, min(MAX_DAYS, raw))


class ToolBox:
    """Runs the client-side tools against :class:`ResearchData`."""

    def __init__(self, data: ResearchData) -> None:
        self._handlers: dict[str, Callable[[Mapping[str, Any]], Any]] = {
            "get_quant_profile": lambda a: data.quant_profile(_symbol(a)),
            "get_price_history": lambda a: list(data.price_history(_symbol(a), _days(a))),
            "get_news": lambda a: list(data.news(_symbol(a), _days(a))),
            "get_filings": lambda a: list(data.filings(_symbol(a))),
            "get_earnings_calendar": lambda a: data.earnings_calendar(_symbol(a)),
        }

    def run(self, name: str, args: Any) -> ToolResult:
        handler = self._handlers.get(name)
        if handler is None:  # e.g. a prompt-injected "place_order": there is no such tool
            return ToolResult(f"error: unknown tool {name!r}", True, frozenset())
        if not isinstance(args, Mapping):
            return ToolResult("error: tool input must be an object", True, frozenset())
        try:
            payload = handler(args)
        except ValueError as exc:
            return ToolResult(f"error: {exc}", True, frozenset())
        except DataUnavailableError as exc:
            return ToolResult(f"unavailable: {exc}. Say 'unknown' for this.", True, frozenset())
        text = json.dumps(payload, default=str, ensure_ascii=False)
        return ToolResult(wrap_untrusted(name, text), False, frozenset(urls_in(payload)))
