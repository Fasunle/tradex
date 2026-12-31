"""The pure risk engine: (proposal, portfolio, market, profile, bot, breakers) → decision.

No I/O and no state; the gate (``gate.py``) adds serialization and reservations. The same
function runs in backtests, paper and live (CLAUDE.md: only adapters change).

Entry size = the minimum of the limits in ``_limits`` (doc 04 §3, specs 004 and 015), times
the drawdown-cut multiplier, rounded **down** to the lot step. Exits are always approved for up to
the held quantity: they only reduce risk.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_core.money import PositionSide, round_down_to_step, round_stop_price
from tradex_risk.bots import Bot
from tradex_risk.breakers import BreakerStatus
from tradex_risk.limits import HARD_CAPS, RiskProfile
from tradex_risk.model import (
    LLM_FACTORS,
    CheckResult,
    Decision,
    Holding,
    Intent,
    MarketInfo,
    Portfolio,
    Proposal,
    Reservation,
)

_ZERO = Decimal(0)


def _empty() -> Mapping[Any, Any]:
    return MappingProxyType({})


@dataclass(frozen=True, slots=True)
class Exposure:
    """Committed exposure the engine must count: holdings plus open reservations."""

    total: Decimal = _ZERO
    by_ref: Mapping[InstrumentRef, Decimal] = field(default_factory=_empty)
    by_cluster: Mapping[str, Decimal] = field(default_factory=_empty)
    by_asset_class: Mapping[AssetClass, Decimal] = field(default_factory=_empty)
    by_bot: Mapping[str, Decimal] = field(default_factory=_empty)
    positions_by_bot: Mapping[str, int] = field(default_factory=_empty)  # distinct refs per bot
    open_positions: int = 0  # distinct refs across all bots
    position_refs: frozenset[InstrumentRef] = frozenset()
    reserved_cash: Decimal = _ZERO
    reserved_refs: frozenset[InstrumentRef] = frozenset()
    reserved_orders: int = 0


def _add[K](table: dict[K, Decimal], key: K, value: Decimal) -> None:
    table[key] = table.get(key, _ZERO) + value


def exposure_of(
    holdings: Iterable[Holding], reservations: Collection[Reservation] = ()
) -> Exposure:
    """Everything committed: open positions plus orders reserved but not yet filled."""
    holdings = tuple(holdings)
    legs = [(h.bot_id, h.ref, h.cluster_key, h.market_value) for h in holdings]
    legs += [(r.bot_id, r.ref, r.cluster, r.notional) for r in reservations]
    by_ref: dict[InstrumentRef, Decimal] = {}
    by_cluster: dict[str, Decimal] = {}
    by_bot: dict[str, Decimal] = {}
    by_class: dict[AssetClass, Decimal] = {}
    for bot_id, ref, cluster, value in legs:
        _add(by_ref, ref, value)
        _add(by_cluster, cluster, value)
        _add(by_bot, bot_id, value)
        _add(by_class, ref.asset_class, value)
    pairs = {(h.bot_id, h.ref) for h in holdings if h.tradable}
    pairs |= {(r.bot_id, r.ref) for r in reservations}
    refs = frozenset(ref for _, ref in pairs)
    return Exposure(
        total=sum((value for *_, value in legs), _ZERO),
        by_ref=by_ref,
        by_cluster=by_cluster,
        by_asset_class=by_class,
        by_bot=by_bot,
        positions_by_bot=Counter(bot_id for bot_id, _ in pairs),
        open_positions=len(refs),
        position_refs=refs,
        reserved_cash=sum((r.notional for r in reservations), _ZERO),
        reserved_refs=frozenset(r.ref for r in reservations),
        reserved_orders=len(reservations),
    )


def _room(limit: Decimal, used: Decimal) -> Decimal:
    return max(_ZERO, limit - used)


class RiskEngine:
    """Stateless; one instance can serve every bot."""

    def __init__(self, profile: RiskProfile) -> None:
        profile.validate()
        self.profile = profile

    # -- public ------------------------------------------------------------------------------
    def evaluate(
        self,
        proposal: Proposal,
        portfolio: Portfolio,
        market: MarketInfo,
        bot: Bot | None,
        breakers: BreakerStatus,
        *,
        exposure: Exposure | None = None,
        entries_enabled: bool = True,
    ) -> Decision:
        """Decide one proposal. ``exposure`` defaults to the portfolio's holdings."""
        exp = exposure or exposure_of(portfolio.holdings)
        if proposal.intent is Intent.EXIT:
            return self._exit(proposal, portfolio, breakers)
        stop = self._stop(proposal, market, bot)
        checks = self._checks(
            proposal,
            portfolio,
            market,
            bot=bot,
            breakers=breakers,
            exp=exp,
            entries_enabled=entries_enabled,
            stop=stop,
        )
        spec = market.spec
        # bot/stop/spec None are already failed checks; repeated here so the types narrow.
        if any(not c.passed for c in checks) or bot is None or stop is None or spec is None:
            return Decision(False, _ZERO, None, checks, kill_triggered=breakers.kill_triggered)
        limits = self._limits(proposal, portfolio, market, bot=bot, exp=exp, stop=stop)
        binding = min(limits, key=lambda k: limits[k])
        raw = limits[binding] * self._conviction(proposal) * breakers.size_multiplier
        qty = round_down_to_step(raw, spec.lot_step)
        size_check = self._venue_minimum(qty, proposal.entry_price, spec)
        checks = (*checks, size_check)
        if not size_check.passed:
            return Decision(False, _ZERO, None, checks, limits, binding)
        return Decision(True, qty, stop, checks, limits, binding)

    # -- exits -------------------------------------------------------------------------------
    @staticmethod
    def _exit(proposal: Proposal, portfolio: Portfolio, breakers: BreakerStatus) -> Decision:
        held = sum(
            (
                h.quantity
                for h in portfolio.holdings
                if h.ref == proposal.ref and h.bot_id == proposal.bot_id
            ),
            _ZERO,
        )
        wanted = proposal.exit_quantity if proposal.exit_quantity is not None else held
        qty = min(wanted, held)  # never sell more than held: that would open a short
        check = CheckResult("position_held", qty > 0, f"held {held}, exit {qty}")
        return Decision(
            qty > 0,
            qty if qty > 0 else _ZERO,
            None,
            (check,),
            kill_triggered=breakers.kill_triggered,
        )

    # -- checks ------------------------------------------------------------------------------
    def _checks(
        self,
        p: Proposal,
        pf: Portfolio,
        m: MarketInfo,
        *,
        bot: Bot | None,
        breakers: BreakerStatus,
        exp: Exposure,
        entries_enabled: bool,
        stop: Decimal | None,
    ) -> tuple[CheckResult, ...]:
        prof = self.profile
        sym = p.ref.symbol
        out: list[CheckResult] = []

        def check(name: str, ok: bool, detail: str) -> None:
            out.append(CheckResult(name, ok, detail))

        check("entries_enabled", entries_enabled, "live entries need the risk-engine flag")
        check("bot_known", bot is not None, f"bot {p.bot_id!r}")
        if bot is not None:
            check("bot_active", not bot.paused, "bot paused" if bot.paused else "running")
            check(
                "bot_market",
                p.ref.asset_class in bot.asset_classes,
                f"{p.ref.asset_class} for bot markets {sorted(bot.asset_classes)}",
            )
        check(
            "asset_class_allowed",
            p.ref.asset_class in prof.allowed_asset_classes,
            str(p.ref.asset_class),
        )
        check("rules_known", m.spec is not None, "venue trading rules")
        age = (m.now - m.last_price_at).total_seconds()
        check("data_fresh", 0 <= age <= prof.max_data_age_seconds, f"last price {age:.0f}s old")
        move = abs(p.entry_price - m.last_price) / m.last_price
        check("price_band", move <= prof.price_band, f"entry {move:.2%} from last price")
        # The stop as it will be placed (rounded to the tick, toward the entry) must sit below it.
        check("stop_valid", stop is not None, f"stop {p.stop} → {stop}, entry {p.entry_price}")
        check("not_excluded", sym not in prof.exclusions, sym)
        check("min_price", m.last_price >= prof.min_price, f"{m.last_price} >= {prof.min_price}")
        orders = pf.orders_today + exp.reserved_orders
        check("daily_orders", orders < prof.max_orders_per_day, f"{orders} orders today")
        dup = p.ref in pf.open_order_refs or p.ref in exp.reserved_refs
        check("no_duplicate", not dup, "open order exists" if dup else "none open")
        free_cash = pf.cash - exp.reserved_cash
        check("cash", free_cash > 0, f"free cash {free_cash}")
        check("breakers", breakers.allow_entries, breakers.detail)
        check("volatility_known", m.annual_volatility is not None, "realized volatility")
        check("liquidity_known", m.avg_dollar_volume is not None, "20-day dollar volume")
        return tuple(out)

    @staticmethod
    def _stop(p: Proposal, m: MarketInfo, bot: Bot | None) -> Decimal | None:
        """The stop closest to the entry: the strategy's or the bot's own stop-loss."""
        levels = [p.stop] if p.stop is not None else []
        if bot is not None and bot.limits is not None:
            levels.append(p.entry_price * (1 - bot.limits.stop_loss))
        if not levels:
            return None
        level = max(levels)
        tick = m.spec.tick_size if m.spec is not None else None
        stop = round_stop_price(level, tick, PositionSide.LONG) if tick else level
        return stop if stop < p.entry_price else None

    # -- sizing ------------------------------------------------------------------------------
    def _limits(
        self,
        p: Proposal,
        pf: Portfolio,
        m: MarketInfo,
        *,
        bot: Bot,
        exp: Exposure,
        stop: Decimal,
    ) -> dict[str, Decimal]:
        prof = self.profile
        price = p.entry_price
        capital = pf.risk_capital
        rpt = min(prof.risk_per_trade, bot.risk_per_trade or prof.risk_per_trade)

        def qty(notional: Decimal) -> Decimal:
            return max(_ZERO, notional) / price

        held_ref = exp.by_ref.get(p.ref, _ZERO)
        adding = held_ref > 0 and p.ref in exp.position_refs
        bot_positions = exp.positions_by_bot.get(bot.id, 0)
        room_positions = adding or (
            exp.open_positions < prof.max_open_positions and bot_positions < bot.max_positions
        )
        # Crypto has its own allocation cap; other classes are bounded by gross exposure.
        class_cap = prof.max_crypto if p.ref.asset_class is AssetClass.CRYPTO else prof.max_gross
        vol = m.annual_volatility or 0.0
        vol_budget = float(prof.vol_target) / math.sqrt(prof.max_open_positions)
        vol_notional = (
            capital * Decimal(str(vol_budget / vol)) if vol > 0 else capital * prof.max_gross
        )
        adv = m.avg_dollar_volume or _ZERO
        own_risk = (
            {"bot_risk": bot.allocation * bot.limits.risk_per_trade / (price - stop)}
            if bot.limits is not None
            else {}
        )
        return {
            **own_risk,
            "risk_per_trade": capital * rpt / (price - stop),
            "volatility": qty(vol_notional),
            "position": qty(_room(capital * prof.max_position, held_ref)),
            "asset_class": qty(
                _room(capital * class_cap, exp.by_asset_class.get(p.ref.asset_class, _ZERO))
            ),
            "cluster": qty(
                _room(capital * prof.max_cluster, exp.by_cluster.get(p.cluster_key, _ZERO))
            ),
            "gross": qty(_room(capital * prof.max_gross, exp.total)),
            "capital_cap": qty(_room(pf.trading_capital, exp.total)),
            "bot_allocation": qty(_room(bot.allocation, exp.by_bot.get(bot.id, _ZERO))),
            "open_positions": qty(capital) if room_positions else _ZERO,
            "liquidity": qty(adv * HARD_CAPS.max_adv_fraction),
            "cash": qty(pf.cash - exp.reserved_cash),
        }

    @staticmethod
    def _conviction(p: Proposal) -> Decimal:
        """Quant strength x LLM factor x regime multiplier; each ≤ 1, so it only shrinks size."""
        return p.strength * LLM_FACTORS[p.llm_verdict] * p.regime_multiplier

    @staticmethod
    def _venue_minimum(qty: Decimal, price: Decimal, spec: InstrumentSpec) -> CheckResult:
        if qty <= 0:
            return CheckResult("venue_minimum", False, "size rounds to zero")
        if spec.min_qty is not None and qty < spec.min_qty:
            return CheckResult("venue_minimum", False, f"{qty} below min quantity {spec.min_qty}")
        if spec.min_notional is not None and qty * price < spec.min_notional:
            return CheckResult(
                "venue_minimum", False, f"notional {qty * price} below {spec.min_notional}"
            )
        return CheckResult("venue_minimum", True, f"{qty} units")
