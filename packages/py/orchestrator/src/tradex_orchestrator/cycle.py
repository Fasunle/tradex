"""One trading cycle for one bot (doc 02 §3.4, spec 009).

bars → strategy signals → fusion with research → serialized risk gate → by autonomy:
L0 log only (reservation released at once), L1 approval queue (reservation held), L2 OMS.
Exits go straight to the OMS at L1/L2. Every step is an event.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from tradex_core.clock import Clock
from tradex_core.market import InstrumentRef, InstrumentSpec
from tradex_execution.model import Order, OrderRequest, OrderStatus
from tradex_execution.oms import DuplicateOrderError, EventSink
from tradex_execution.orders import OrderBuildError, build_entry, build_exit
from tradex_orchestrator.approvals import ApprovalQueue
from tradex_orchestrator.autonomy import Autonomy
from tradex_orchestrator.fusion import Fused, ReportView, Skip, fuse, research_exit
from tradex_quant.strategy import Explains, MarketContext, Strategy
from tradex_risk.model import Decision, Intent, MarketInfo, Portfolio, Proposal


@dataclass(frozen=True, slots=True)
class BotRun:
    bot_id: str
    strategy: Strategy
    autonomy: Autonomy


class MarketView(Protocol):
    def context(self, bot_id: str, as_of: datetime) -> MarketContext: ...

    def market(self, ref: InstrumentRef) -> MarketInfo: ...

    def portfolio(self) -> Portfolio: ...


class ReportSource(Protocol):
    def latest(self, symbol: str) -> ReportView | None: ...


class Gate(Protocol):
    def evaluate_and_reserve(
        self, proposal: Proposal, portfolio: Portfolio, market: MarketInfo
    ) -> Decision: ...

    def release(self, reservation_id: str) -> bool: ...


class Submitter(Protocol):
    def submit(self, request: OrderRequest) -> Order: ...


@dataclass
class CycleResult:
    bot_id: str
    at: datetime
    signals: int = 0
    rejected: list[str] = field(default_factory=list)  # symbol: reason
    skipped: list[str] = field(default_factory=list)
    queued: list[str] = field(default_factory=list)
    sent: list[str] = field(default_factory=list)  # client order ids
    logged_only: list[str] = field(default_factory=list)
    # What happened to each instrument, in plain words ("Run now", spec 016).
    checked: dict[str, str] = field(default_factory=dict)
    prices_to: datetime | None = None  # start of the newest bar the strategy saw


_NOT_BOUGHT = {
    Skip.VETOED: "wants to buy, but research says no",
    Skip.NO_STOP: "wants to buy, but has no stop loss level",
}


@dataclass(frozen=True, slots=True)
class _Run:
    """State of one cycle for one bot."""

    bot: BotRun
    portfolio: Portfolio
    held: Mapping[InstrumentRef, Decimal]
    result: CycleResult


class TradingCycle:
    def __init__(
        self,
        gate: Gate,
        oms: Submitter,
        queue: ApprovalQueue,
        *,
        reports: ReportSource,
        view: MarketView,
        clock: Clock,
        events: EventSink,
        specs: Mapping[InstrumentRef, InstrumentSpec],
    ) -> None:
        self._gate = gate
        self._oms = oms
        self._queue = queue
        self._reports = reports
        self._view = view
        self._clock = clock
        self._events = events
        self._specs = specs

    def run(self, bot: BotRun) -> CycleResult:
        now = self._clock.now()
        ctx = self._view.context(bot.bot_id, now)
        signals = bot.strategy.generate(ctx)
        portfolio = self._view.portfolio()
        held = {h.ref: h.quantity for h in portfolio.holdings if h.bot_id == bot.bot_id}
        result = CycleResult(
            bot.bot_id,
            now,
            signals=len(signals),
            checked=self._explain(bot.strategy, ctx),
            prices_to=max((s.bars[-1].ts for s in ctx.series.values()), default=None),
        )
        proposals: list[tuple[Proposal, str]] = []
        for signal in signals:
            market = self._view.market(signal.ref)
            report = self._reports.latest(signal.ref.symbol)
            fused = fuse(
                signal,
                report,
                bot_id=bot.bot_id,
                entry_price=market.last_price,
                held=held.get(signal.ref, Decimal(0)),
                regime=ctx.regime,
                now=now,
            )
            self._emit_signal(bot, fused)
            if fused.proposal is None:
                result.skipped.append(f"{signal.ref.symbol}: {fused.skipped}")
                if fused.skipped in _NOT_BOUGHT:  # else nothing to sell: keep why it isn't a buy
                    result.checked[signal.ref.symbol] = _NOT_BOUGHT[fused.skipped]
                continue
            proposals.append((fused.proposal, self._reason(fused)))
        signalled = {s.ref for s in signals}
        for ref in sorted(set(held) - signalled, key=lambda r: r.symbol):
            market = self._view.market(ref)
            exit_ = research_exit(
                self._reports.latest(ref.symbol),
                bot_id=bot.bot_id,
                ref=ref,
                entry_price=market.last_price,
                now=now,
            )
            if exit_ is not None:
                proposals.append((exit_, "research turned negative"))
        run = _Run(bot, portfolio, held, result)
        for proposal, reason in proposals:
            self._decide(run, proposal, reason)
        self._events.emit(
            "cycle_finished",
            {
                "bot_id": bot.bot_id,
                "signals": result.signals,
                "queued": len(result.queued),
                "sent": len(result.sent),
            },
        )
        return result

    @staticmethod
    def _explain(strategy: Strategy, ctx: MarketContext) -> dict[str, str]:
        why = strategy.explain(ctx) if isinstance(strategy, Explains) else {}
        return {ref.symbol: why.get(ref, "no signal") for ref in ctx.series}

    @staticmethod
    def _refuse(run: _Run, symbol: str, why: object) -> None:
        run.result.rejected.append(f"{symbol}: {why}")
        run.result.checked[symbol] = f"not sent: {why}"

    def _decide(self, run: _Run, proposal: Proposal, reason: str) -> None:
        bot, result = run.bot, run.result
        market = self._view.market(proposal.ref)
        decision = self._gate.evaluate_and_reserve(proposal, run.portfolio, market)
        symbol = proposal.ref.symbol
        self._events.emit(
            "risk_decision",
            {
                "bot_id": bot.bot_id,
                "symbol": symbol,
                "intent": proposal.intent.value,
                "approved": decision.approved,
                "quantity": str(decision.quantity),
                "reason": decision.reason,
            },
        )
        if not decision.approved:
            self._refuse(run, symbol, decision.reason)
            return
        if bot.autonomy is Autonomy.L0:
            if decision.reservation_id is not None:
                self._gate.release(decision.reservation_id)
            result.logged_only.append(symbol)
            result.checked[symbol] = "signal only: this bot doesn't send orders (L0)"
            return
        if proposal.intent is Intent.EXIT:
            self._send_exit(run, proposal, decision, market)
        elif bot.autonomy.needs_approval:
            item = self._queue.enqueue(
                decision,
                bot_id=bot.bot_id,
                ref=proposal.ref,
                entry_price=market.last_price,
                reason=reason,
            )
            result.queued.append(item.id)
            result.checked[symbol] = "wants to buy: waiting for your approval"
        else:
            self._send_entry(run, proposal, decision, market)

    def _send_entry(
        self, run: _Run, proposal: Proposal, decision: Decision, market: MarketInfo
    ) -> None:
        bot = run.bot
        spec = self._specs.get(proposal.ref)
        try:
            if spec is None:
                raise OrderBuildError("no trading rules")
            request = build_entry(
                decision, bot_id=bot.bot_id, spec=spec, last_price=market.last_price
            )
        except OrderBuildError as exc:
            if decision.reservation_id is not None:
                self._gate.release(decision.reservation_id)
            self._refuse(run, proposal.ref.symbol, exc)
            return
        try:
            order = self._oms.submit(request)  # the OMS releases the reservation on a reject
        except DuplicateOrderError as exc:
            self._refuse(run, proposal.ref.symbol, exc)
            return
        self._sent(run, order)

    def _send_exit(
        self, run: _Run, proposal: Proposal, decision: Decision, market: MarketInfo
    ) -> None:
        bot, result = run.bot, run.result
        spec = self._specs.get(proposal.ref)
        try:
            if spec is None:
                raise OrderBuildError("no trading rules")
            request = build_exit(
                bot_id=bot.bot_id,
                spec=spec,
                quantity=decision.quantity,
                held=run.held.get(proposal.ref, Decimal(0)),
                last_price=market.last_price,
                key=f"{result.at:%Y%m%dT%H%M%S}",  # one exit per bot, instrument and cycle
            )
        except OrderBuildError as exc:
            self._refuse(run, proposal.ref.symbol, exc)
            return
        self._sent(run, self._oms.submit(request))

    @staticmethod
    def _sent(run: _Run, order: Order) -> None:
        request = order.request
        run.result.sent.append(order.client_order_id)
        run.result.checked[request.ref.symbol] = (
            f"{request.side.value} order refused: {order.detail}"
            if order.status is OrderStatus.REJECTED
            else f"{request.side.value} order sent for {request.quantity}"
        )

    def _emit_signal(self, bot: BotRun, fused: Fused) -> None:
        self._events.emit(
            "signal",
            {
                "bot_id": bot.bot_id,
                "symbol": fused.signal.ref.symbol,
                "direction": fused.signal.direction.value,
                "strength": str(fused.signal.strength),
                "reason": fused.signal.reason,
                "verdict": fused.verdict.verdict.value if fused.verdict else None,
                "verdict_reason": fused.verdict.reason if fused.verdict else None,
                "skipped": fused.skipped.value if fused.skipped else None,
            },
        )

    @staticmethod
    def _reason(fused: Fused) -> str:
        verdict = f"; research: {fused.verdict.reason}" if fused.verdict else ""
        return f"{fused.signal.reason}{verdict}"
