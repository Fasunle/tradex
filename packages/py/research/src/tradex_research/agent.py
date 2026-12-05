"""The research agent: a self-hosted tool-use loop on the Claude Messages API (ADR 0003).

One deep dive = a short conversation in which the model calls the read-only tools, then returns a
``ReportDraft`` through structured outputs. The loop owns everything that matters for safety and
cost: the tool allowlist, the spend reservation before **every** request, per-report cost and turn
limits, refusal / truncation handling, and a citation check against the URLs actually retrieved.
"""

from __future__ import annotations

import enum
import json
import logging
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

import anthropic
from anthropic.types import Message
from pydantic import ValidationError

from tradex_core.clock import Clock
from tradex_research.budget import BudgetExceededError, SpendBudget, SpendRecord
from tradex_research.pricing import ModelPrice, TokenUsage, price_for, worst_case_cost
from tradex_research.prompts import SYSTEM_PROMPT, repair_request, research_request
from tradex_research.report import REPORT_SCHEMA, ReportDraft, ResearchReport
from tradex_research.tools import ToolBox, tool_definitions, urls_in

log = logging.getLogger(__name__)
DEFAULT_MODEL = "claude-opus-5-5"
_CHARS_PER_TOKEN = 3  # conservative (overestimates tokens) for the pre-request reservation


class MessagesApi(Protocol):
    """The one call the agent needs. Tests pass a scripted fake."""

    def create(self, **params: Any) -> Message: ...


class _StreamingClient(Protocol):
    @property
    def messages(self) -> Any: ...


class AnthropicMessages:
    """Real adapter. Streams (long outputs don't hit HTTP timeouts) and returns the final message.

    The SDK reads ``ANTHROPIC_API_KEY`` or an ``ant auth login`` session; Tradex never handles the
    key itself. The SDK retries 429/5xx/connection errors (2 retries by default).
    """

    def __init__(self, client: _StreamingClient | None = None) -> None:
        self._client = client if client is not None else anthropic.Anthropic()

    def create(self, **params: Any) -> Message:
        stream: AbstractContextManager[Any] = self._client.messages.stream(**params)
        with stream as s:
            final: Message = s.get_final_message()
        return final


class Outcome(enum.StrEnum):
    OK = "ok"
    REFUSED = "refused"
    BUDGET = "budget"
    INVALID = "invalid"
    TURN_LIMIT = "turn_limit"
    TRUNCATED = "truncated"
    API_ERROR = "api_error"


@dataclass(frozen=True, slots=True)
class AgentConfig:
    model: str = DEFAULT_MODEL
    effort: str = "medium"
    max_tokens: int = 16_000
    max_turns: int = 12
    max_report_cost: Decimal = Decimal("1.50")
    horizon_days: int = 20
    web_tools: bool = True
    max_web_uses: int = 5
    repair_attempts: int = 1

    def __post_init__(self) -> None:
        if self.max_turns < 1 or self.max_tokens < 1 or self.max_web_uses < 0:
            raise ValueError("max_turns and max_tokens must be >= 1, max_web_uses >= 0")
        if self.max_report_cost <= 0 or self.repair_attempts < 0:
            raise ValueError("max_report_cost must be > 0 and repair_attempts >= 0")


@dataclass(frozen=True, slots=True)
class ResearchResult:
    symbol: str
    outcome: Outcome
    report: ResearchReport | None
    usage: TokenUsage
    cost_usd: Decimal
    turns: int
    unverified_sources: tuple[str, ...] = ()
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.outcome is Outcome.OK


def message_urls(message: Message) -> set[str]:
    """URLs the model actually saw in this response: web results, fetched pages, citations."""
    found: set[str] = set()
    for block in message.content:
        found.update(urls_in(block.model_dump()))
    return found


def _normalise(url: str) -> str:
    return url.strip().rstrip("/").lower()


@dataclass
class _Run:
    """Mutable state of one deep dive."""

    symbol: str
    messages: list[dict[str, Any]]
    usage: TokenUsage = field(default_factory=TokenUsage)
    cost: Decimal = Decimal(0)
    turns: int = 0
    seen_urls: set[str] = field(default_factory=set)
    container: str | None = None
    pending_chars: int = 0
    last_input_tokens: int = 0
    repairs_left: int = 0

    def add(self, role: str, content: Any) -> None:
        self.messages.append({"role": role, "content": content})
        self.pending_chars += len(json.dumps(content, default=str))


class ResearchAgent:
    def __init__(
        self,
        api: MessagesApi,
        tools: ToolBox,
        budget: SpendBudget,
        clock: Clock,
        config: AgentConfig | None = None,
        *,
        price: ModelPrice | None = None,
    ) -> None:
        self._api = api
        self._tools = tools
        self._budget = budget
        self._clock = clock
        self._config = config or AgentConfig()
        self._price = price or price_for(self._config.model)  # unknown model -> refuse
        self._tool_defs = tool_definitions(
            web=self._config.web_tools, max_web_uses=self._config.max_web_uses
        )
        self._fixed_chars = len(SYSTEM_PROMPT) + len(json.dumps(self._tool_defs))
        self._fixed_chars += len(json.dumps(REPORT_SCHEMA))

    def research(self, symbol: str) -> ResearchResult:
        cfg = self._config
        run = _Run(symbol=symbol.upper(), messages=[], repairs_left=cfg.repair_attempts)
        run.add("user", research_request(run.symbol, self._clock.now(), cfg.horizon_days))
        run.pending_chars += self._fixed_chars
        while run.turns < cfg.max_turns:
            message_or_result = self._request(run)
            if isinstance(message_or_result, ResearchResult):
                return message_or_result
            result = self._handle(run, message_or_result)
            if result is not None:
                return result
        return self._result(run, Outcome.TURN_LIMIT, detail=f"no report after {run.turns} turns")

    # ------------------------------------------------------------------ one request

    def _params(self, run: _Run) -> dict[str, Any]:
        cfg = self._config
        params: dict[str, Any] = {
            "model": cfg.model,
            "max_tokens": cfg.max_tokens,
            # Explicit breakpoint after the static prefix (tools + system) plus automatic
            # caching for the growing conversation (prompt-caching guide: agent loops).
            "system": [
                {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}
            ],
            "cache_control": {"type": "ephemeral"},
            "tools": self._tool_defs,
            "messages": run.messages,
            "output_config": {
                "effort": cfg.effort,
                "format": {"type": "json_schema", "schema": REPORT_SCHEMA},
            },
        }
        if run.container is not None:
            params["container"] = run.container
        return params

    def _reservation(self, run: _Run) -> Decimal:
        cfg = self._config
        estimate = run.last_input_tokens + run.pending_chars // _CHARS_PER_TOKEN + 1
        web = cfg.max_web_uses if cfg.web_tools else 0
        return worst_case_cost(
            self._price, input_tokens=estimate, max_output_tokens=cfg.max_tokens, web_searches=web
        )

    def _request(self, run: _Run) -> Message | ResearchResult:
        reserve = self._reservation(run)
        if run.cost + reserve > self._config.max_report_cost:
            return self._result(
                run, Outcome.BUDGET, detail=f"per-report cap ${self._config.max_report_cost}"
            )
        try:
            self._budget.reserve(reserve)
        except BudgetExceededError as exc:
            return self._result(run, Outcome.BUDGET, detail=str(exc))
        entry: SpendRecord | None = None
        try:
            message = self._api.create(**self._params(run))
            usage = TokenUsage.from_api(message.usage)
            cost = usage.cost(self._price)
            entry = SpendRecord(
                self._clock.now(), self._config.model, "deep_dive", run.symbol, usage, cost
            )
        except anthropic.APIError as exc:  # already retried by the SDK
            log.warning("research request failed", extra={"symbol": run.symbol, "error": str(exc)})
            return self._result(run, Outcome.API_ERROR, detail=type(exc).__name__)
        finally:
            self._budget.settle(reserve, entry)
        run.turns += 1
        run.usage += usage
        run.cost += cost
        run.last_input_tokens = usage.total_input_tokens
        run.pending_chars = 0
        run.seen_urls |= message_urls(message)
        if message.container is not None:
            run.container = message.container.id
        return message

    # ------------------------------------------------------------------ the response

    def _handle(self, run: _Run, message: Message) -> ResearchResult | None:
        stop = message.stop_reason
        if stop == "refusal":
            return self._result(run, Outcome.REFUSED, detail="model declined")
        if stop == "max_tokens":  # a cut-off tool call or report is never used
            return self._result(run, Outcome.TRUNCATED, detail="hit max_tokens")
        if stop == "pause_turn":  # server tools paused; send the turn back unchanged
            run.add("assistant", message.content)
            return None
        tool_uses = [b for b in message.content if b.type == "tool_use"]
        if tool_uses:
            run.add("assistant", message.content)
            results = []
            for block in tool_uses:
                outcome = self._tools.run(block.name, block.input)
                run.seen_urls |= outcome.urls
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": outcome.content,
                        "is_error": outcome.is_error,
                    }
                )
            run.add("user", results)
            return None
        return self._finish(run, message)

    def _finish(self, run: _Run, message: Message) -> ResearchResult | None:
        text = "".join(b.text for b in message.content if b.type == "text")
        try:
            draft = ReportDraft.model_validate_json(text)
        except ValidationError as exc:
            if run.repairs_left > 0:
                run.repairs_left -= 1
                run.add("assistant", message.content)
                run.add("user", repair_request(_errors(exc)))
                return None
            return self._result(run, Outcome.INVALID, detail=_errors(exc))
        report = ResearchReport(
            **draft.model_dump(),
            symbol=run.symbol,
            as_of=self._clock.now(),
            model=self._config.model,
        )
        seen = {_normalise(u) for u in run.seen_urls}
        unverified = tuple(s.url for s in report.sources if _normalise(s.url) not in seen)
        return self._result(run, Outcome.OK, report=report, unverified=unverified)

    def _result(
        self,
        run: _Run,
        outcome: Outcome,
        *,
        report: ResearchReport | None = None,
        unverified: tuple[str, ...] = (),
        detail: str = "",
    ) -> ResearchResult:
        log.info(
            "research finished",
            extra={
                "symbol": run.symbol,
                "outcome": outcome.value,
                "turns": run.turns,
                "cost_usd": str(run.cost),
                "unverified_sources": len(unverified),
            },
        )
        return ResearchResult(
            symbol=run.symbol,
            outcome=outcome,
            report=report,
            usage=run.usage,
            cost_usd=run.cost,
            turns=run.turns,
            unverified_sources=unverified,
            detail=detail,
        )


def _errors(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or 'report'}: {e['msg']}" for e in exc.errors()
    )
