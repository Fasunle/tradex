"""Event-driven backtest simulator (spec 003).

Timeline rules (no lookahead):
- A bar becomes known at ``ts + step``. Decisions at time ``t`` see only bars known at ``t``.
- An order decided at ``t`` fills at the open of the instrument's first bar with ``ts >= t``,
  with slippage against us and commission.
- Stops are checked on every bar after entry, including the entry bar (a bracket order sits at
  the broker from the fill). A gap through the stop fills at the open.
- With loss limits (spec 015) the backtest plays one bot whose allocation is its highest equity:
  its stop, size, daily and maximum loss work as in paper. Nobody resumes a halted backtest.
- Accounting is Decimal; cash never goes negative (buys are trimmed to what cash allows).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from tradex_backtest.costs import DEFAULT_COSTS, CostModel
from tradex_backtest.sizing import EqualWeightSizer, Sizer, SizingInput
from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_core.money import PositionSide, round_down_to_step, round_stop_price
from tradex_quant.regime import RISK_ON, RegimeModel, RegimeState
from tradex_quant.series import PriceSeries
from tradex_quant.strategy import Direction, MarketContext, Signal, Strategy
from tradex_risk.limits import LossLimits
from tradex_risk.loss_state import LossState, assess

# Backtest-only lot/tick defaults when the venue's rules aren't stored (recorded as assumptions).
DEFAULT_SPECS = {
    AssetClass.EQUITY: (Decimal("0.01"), Decimal(1)),
    AssetClass.CRYPTO: (Decimal("0.01"), Decimal("0.0001")),
    AssetClass.FX: (Decimal("0.00001"), Decimal(1000)),
}


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    initial_cash: Decimal = Decimal(10_000)
    costs: Mapping[AssetClass, CostModel] = field(default_factory=lambda: dict(DEFAULT_COSTS))
    specs: Mapping[InstrumentRef, InstrumentSpec] = field(default_factory=dict)
    benchmark: InstrumentRef | None = None
    regime_model: RegimeModel | None = None  # None: no regime filter
    start: datetime | None = None  # first decision time (history before it is warm-up)
    end: datetime | None = None
    limits: LossLimits | None = None  # the bot's own loss limits (spec 015)

    def __post_init__(self) -> None:
        if self.initial_cash <= 0:
            raise ValueError("initial_cash must be positive")


@dataclass(frozen=True, slots=True)
class Trade:
    ref: InstrumentRef
    entry_ts: datetime
    exit_ts: datetime
    quantity: Decimal
    entry_price: Decimal
    exit_price: Decimal
    fees: Decimal
    pnl: Decimal  # net of fees and slippage
    exit_reason: str


@dataclass(frozen=True, slots=True)
class EquityPoint:
    ts: datetime
    equity: Decimal
    invested: Decimal


@dataclass(frozen=True, slots=True)
class BacktestResult:
    strategy_id: str
    equity_curve: list[EquityPoint]
    trades: list[Trade]
    initial_cash: Decimal
    costs_paid: Decimal  # commissions + slippage
    traded_notional: Decimal
    periods_per_year: int
    assumptions: list[str]


@dataclass(slots=True)
class _Position:
    quantity: Decimal
    entry_price: Decimal
    entry_ts: datetime
    fees: Decimal
    stop: Decimal | None
    horizon: int | None
    bars_held: int = 0


@dataclass(frozen=True, slots=True)
class _Order:
    ref: InstrumentRef
    buy: bool
    quantity: Decimal  # buys only; sells close the whole position
    decided_at: datetime
    reason: str
    signal: Signal | None = None


class Simulator:
    def __init__(
        self,
        strategy: Strategy,
        series: Mapping[InstrumentRef, PriceSeries],
        config: BacktestConfig | None = None,
        sizer: Sizer | None = None,
    ) -> None:
        if not series:
            raise ValueError("no price series given")
        self._strategy = strategy
        self._series = dict(series)
        self._cfg = config or BacktestConfig()
        self._sizer = sizer or EqualWeightSizer()
        self._assumptions: list[str] = []
        self._specs = {ref: self._spec(ref) for ref in self._series}
        quotes = {spec.quote_currency for spec in self._specs.values()}
        if len(quotes) != 1:
            raise ValueError(f"one quote currency per backtest, got {sorted(quotes)}")
        bench = self._cfg.benchmark
        if bench is not None and bench not in self._series:
            raise ValueError(f"benchmark {bench} has no price series")
        self._cash = self._cfg.initial_cash
        self._positions: dict[InstrumentRef, _Position] = {}
        self._pending: dict[InstrumentRef, _Order] = {}
        self._trades: list[Trade] = []
        self._curve: list[EquityPoint] = []
        self._costs = Decimal(0)
        self._notional = Decimal(0)
        self._known = dict.fromkeys(self._series, 0)
        self._losses: LossState | None = None

    def _spec(self, ref: InstrumentRef) -> InstrumentSpec:
        if ref in self._cfg.specs:
            return self._cfg.specs[ref]
        tick, lot = DEFAULT_SPECS[ref.asset_class]
        self._assumptions.append(f"{ref}: no stored trading rules, assumed tick {tick}, lot {lot}")
        quote = ref.symbol.partition("/")[2] or "USD"
        return InstrumentSpec(ref, quote, tick, lot, None)

    def run(self) -> BacktestResult:
        for t in self._event_times():
            completed = self._advance(t)
            for ref, i in completed:
                self._on_bar(ref, i)
            if self._cfg.start is None or t >= self._cfg.start:
                self._decide(t, may_enter=self._within_loss_limits(t))
                self._curve.append(self._mark(t))  # the measured period starts with decisions
        self._close_all()
        ppy = max(s.periods_per_year for s in self._series.values())
        return BacktestResult(
            self._strategy.id,
            self._curve,
            self._trades,
            self._cfg.initial_cash,
            self._costs,
            self._notional,
            ppy,
            self._assumptions,
        )

    # -- timeline ----------------------------------------------------------------------------
    def _event_times(self) -> list[datetime]:
        times = {s.available_at(i) for s in self._series.values() for i in range(len(s))}
        end = self._cfg.end
        return sorted(t for t in times if end is None or t <= end)

    def _advance(self, t: datetime) -> list[tuple[InstrumentRef, int]]:
        done: list[tuple[InstrumentRef, int]] = []
        for ref, s in self._series.items():
            n = s.known_count(t)
            done.extend((ref, i) for i in range(self._known[ref], n))
            self._known[ref] = n
        return done

    # -- per bar: fills, stops, time exits -------------------------------------------------------
    def _on_bar(self, ref: InstrumentRef, i: int) -> None:
        bar = self._series[ref].bars[i]
        order = self._pending.get(ref)
        if order is not None and order.decided_at <= bar.ts:
            del self._pending[ref]
            if order.buy:
                self._buy(ref, order, bar.open, bar.ts)
            elif ref in self._positions:
                self._sell(ref, bar.open, bar.ts, order.reason)
        pos = self._positions.get(ref)
        if pos is None:
            return
        if pos.stop is not None and bar.low <= pos.stop:
            self._sell(ref, min(bar.open, pos.stop), bar.ts, "stop")
            return
        pos.bars_held += 1
        if pos.horizon is not None and pos.bars_held >= pos.horizon and ref not in self._pending:
            self._pending[ref] = _Order(
                ref, False, Decimal(0), self._series[ref].available_at(i), "time"
            )

    def _buy(self, ref: InstrumentRef, order: _Order, reference: Decimal, ts: datetime) -> None:
        cost = self._cfg.costs[ref.asset_class]
        spec = self._specs[ref]
        price = cost.buy_price(reference)
        qty = min(order.quantity, self._affordable(cost, price, spec.lot_step))
        stop = self._stop(order.signal, price, spec)
        qty = self._within_risk(qty, price, stop, spec)
        if qty <= 0:
            return
        notional = qty * price
        fee = cost.commission(notional)
        self._cash -= notional + fee
        self._costs += fee + qty * (price - reference)
        self._notional += notional
        horizon = order.signal.horizon_bars if order.signal else None
        self._positions[ref] = _Position(qty, price, ts, fee, stop, horizon)

    def _affordable(self, cost: CostModel, price: Decimal, lot_step: Decimal) -> Decimal:
        """Largest quantity whose notional plus commission fits in cash.

        notional + max(notional * c, m) <= cash  <=>  notional <= min(cash / (1 + c), cash - m)
        """
        rate = cost.commission_bps / Decimal(10_000)
        notional = min(self._cash / (1 + rate), self._cash - cost.min_commission)
        if notional <= 0:
            return Decimal(0)
        return round_down_to_step(notional / price, lot_step)

    def _stop(self, signal: Signal | None, fill: Decimal, spec: InstrumentSpec) -> Decimal | None:
        """The highest of the strategy's stop and the bot's own; a stop at or above the fill
        would exit instantly, so it's ignored."""
        levels = [signal.stop_hint] if signal is not None and signal.stop_hint is not None else []
        if self._cfg.limits is not None:
            levels.append(fill * (1 - self._cfg.limits.stop_loss))
        stops = [round_stop_price(x, spec.tick_size, PositionSide.LONG) for x in levels]
        return max((s for s in stops if s < fill), default=None)

    def _within_risk(
        self, qty: Decimal, price: Decimal, stop: Decimal | None, spec: InstrumentSpec
    ) -> Decimal:
        """At most the quantity that loses the risk per trade at the stop."""
        if self._cfg.limits is None:
            return qty
        if stop is None:  # the tick is wider than the stop-loss: no stop, no trade
            return Decimal(0)
        budget = self._allocation() * self._cfg.limits.risk_per_trade
        return min(qty, round_down_to_step(budget / (price - stop), spec.lot_step))

    def _allocation(self) -> Decimal:
        peak = self._losses.peak_pnl if self._losses is not None else Decimal(0)
        return self._cfg.initial_cash + peak

    def _within_loss_limits(self, t: datetime) -> bool:
        """False once the day's or the maximum loss is reached: everything is then sold at the
        next open."""
        if self._cfg.limits is None:
            return True
        pnl = self._mark(t).equity - self._cfg.initial_cash
        before = self._losses
        self._losses = assess(self._cfg.limits, self._allocation(), before, pnl, t.date())
        if self._losses.halted and (before is None or not before.halted):
            self._assumptions.append(f"maximum loss reached on {t.date()}: no trades after it")
        if self._losses.blocked is None:
            return True
        self._pending = {r: o for r, o in self._pending.items() if not o.buy}
        for ref in self._positions:
            self._pending.setdefault(ref, _Order(ref, False, Decimal(0), t, "loss limit"))
        return False

    def _sell(self, ref: InstrumentRef, reference: Decimal, ts: datetime, reason: str) -> None:
        pos = self._positions.pop(ref)
        cost = self._cfg.costs[ref.asset_class]
        price = cost.sell_price(reference)
        notional = pos.quantity * price
        fee = cost.commission(notional)
        self._cash += notional - fee
        self._costs += fee + pos.quantity * (reference - price)
        self._notional += notional
        pnl = notional - fee - pos.quantity * pos.entry_price - pos.fees
        self._trades.append(
            Trade(
                ref,
                pos.entry_ts,
                ts,
                pos.quantity,
                pos.entry_price,
                price,
                pos.fees + fee,
                pnl,
                reason,
            )
        )

    # -- decisions ---------------------------------------------------------------------------
    def _decide(self, t: datetime, *, may_enter: bool) -> None:
        visible = {
            ref: s.head(self._known[ref]) for ref, s in self._series.items() if self._known[ref]
        }
        regime = self._regime(visible)
        signals = self._strategy.generate(MarketContext(t, visible, regime))
        equity = self._mark(t).equity
        for sig in sorted(signals, key=lambda s: s.direction is Direction.LONG):  # exits first
            if sig.ref not in self._series or sig.ref in self._pending:
                continue
            if sig.direction is Direction.FLAT:
                if sig.ref in self._positions:
                    self._pending[sig.ref] = _Order(sig.ref, False, Decimal(0), t, "signal", sig)
                continue
            if sig.ref in self._positions or not may_enter:
                continue
            price = self._series[sig.ref].bars[self._known[sig.ref] - 1].close
            qty = self._sizer.size(
                SizingInput(
                    sig,
                    price,
                    equity,
                    self._cash,
                    self._open_count(),
                    regime,
                    self._specs[sig.ref],
                    as_of=t,
                    holdings=self._holdings(),
                    history=visible[sig.ref],
                    pending_cash=self._pending_cash(),
                )
            )
            if qty > 0:
                self._pending[sig.ref] = _Order(sig.ref, True, qty, t, "signal", sig)

    def _holdings(self) -> dict[InstrumentRef, tuple[Decimal, Decimal]]:
        """Positions at the last close, plus pending buys at their estimated value."""
        out = {
            r: (p.quantity, p.quantity * self._last_close(r)) for r, p in self._positions.items()
        }
        for r, o in self._pending.items():
            if o.buy:
                out[r] = (o.quantity, o.quantity * self._last_close(r))
        return out

    def _pending_cash(self) -> Decimal:
        return sum(
            (o.quantity * self._last_close(r) for r, o in self._pending.items() if o.buy),
            Decimal(0),
        )

    def _open_count(self) -> int:
        buys = sum(1 for o in self._pending.values() if o.buy)
        return len(self._positions) + buys

    def _regime(self, visible: Mapping[InstrumentRef, PriceSeries]) -> RegimeState:
        model, bench = self._cfg.regime_model, self._cfg.benchmark
        if model is None or bench is None:
            return RISK_ON
        if bench not in visible:
            return model.evaluate(self._series[bench].head(0))
        return model.evaluate(visible[bench])

    # -- valuation ---------------------------------------------------------------------------
    def _last_close(self, ref: InstrumentRef) -> Decimal:
        return self._series[ref].bars[max(self._known[ref], 1) - 1].close

    def _mark(self, t: datetime) -> EquityPoint:
        invested = sum(
            (p.quantity * self._last_close(r) for r, p in self._positions.items()), Decimal(0)
        )
        return EquityPoint(t, self._cash + invested, invested)

    def _close_all(self) -> None:
        for ref in list(self._positions):
            bar = self._series[ref].bars[self._known[ref] - 1]
            self._sell(ref, bar.close, bar.ts, "end")
        if self._curve:
            last = self._curve[-1]
            self._curve[-1] = EquityPoint(last.ts, self._cash, Decimal(0))
