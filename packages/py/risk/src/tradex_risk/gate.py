"""The serialized risk gate (doc 02 §3.9): one lock for every bot.

``evaluate_and_reserve`` checks a proposal against holdings **plus open reservations** and, if
approved, reserves the exposure and cash atomically. Two bots can therefore never both pass and
together exceed a limit. ``release`` frees a reservation when the order is rejected or
cancelled; ``commit`` frees it once the fill shows up in the portfolio snapshot.

Feature flag (spec 004): in live mode with ``live_enabled`` off, every entry is rejected.
Paper and backtest always use the engine.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal

from tradex_core.settings import TradingMode
from tradex_risk.bots import Bot, BotBook
from tradex_risk.breakers import BreakerReset, Breakers, BreakerStatus
from tradex_risk.engine import Exposure, RiskEngine, exposure_of
from tradex_risk.limits import RiskProfile
from tradex_risk.model import (
    Decision,
    Intent,
    MarketInfo,
    Portfolio,
    Proposal,
    Reservation,
)


class RiskGate:
    """Thread-safe front door to the risk engine. One instance per account."""

    def __init__(
        self,
        engine: RiskEngine,
        bots: BotBook,
        *,
        mode: TradingMode,
        live_enabled: bool = False,
        breakers: Breakers | None = None,
        id_factory: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self._engine = engine
        self._bots = bots
        self._mode = mode
        self._live_enabled = live_enabled
        self._breakers = breakers or Breakers()
        self._new_id = id_factory
        self._lock = threading.Lock()
        self._reservations: dict[str, Reservation] = {}
        self._loss_blocks: dict[str, str | None] = {}  # bot → why it can't enter (None = it can)

    @property
    def breakers(self) -> Breakers:
        return self._breakers

    @property
    def profile(self) -> RiskProfile:
        """The limits in force (read-only: the dashboard shows them)."""
        return self._engine.profile

    @property
    def entries_enabled(self) -> bool:
        return self._mode is not TradingMode.LIVE or self._live_enabled

    def reservations(self) -> tuple[Reservation, ...]:
        with self._lock:
            return tuple(self._reservations.values())

    # -- the gate ----------------------------------------------------------------------------
    def evaluate_and_reserve(
        self, proposal: Proposal, portfolio: Portfolio, market: MarketInfo
    ) -> Decision:
        """Atomically decide and, for approved entries, reserve. Exits are never reserved."""
        with self._lock:
            status = self._breakers.evaluate(portfolio, self._engine.profile)
            if proposal.intent is Intent.EXIT:
                return self._engine.evaluate(
                    proposal, portfolio, market, self._bots.get(proposal.bot_id), status
                )
            status = self._allocation_guard(portfolio, status)
            status = self._loss_guard(proposal.bot_id, status)
            decision = self._engine.evaluate(
                proposal,
                portfolio,
                market,
                self._bots.get(proposal.bot_id),
                status,
                exposure=self._exposure(portfolio),
                entries_enabled=self.entries_enabled,
            )
            if not decision.approved:
                return decision
            res = Reservation(
                self._new_id(),
                proposal.bot_id,
                proposal.ref,
                proposal.cluster_key,
                decision.quantity * proposal.entry_price,
                decision.quantity,
            )
            self._reservations[res.id] = res
            return replace(decision, reservation_id=res.id)

    def release(self, reservation_id: str) -> bool:
        """Order rejected or cancelled: free the reservation. False if it wasn't open."""
        with self._lock:
            return self._reservations.pop(reservation_id, None) is not None

    def commit(self, reservation_id: str) -> bool:
        """Order filled and visible in the next portfolio snapshot: drop the reservation."""
        return self.release(reservation_id)

    # -- breakers ----------------------------------------------------------------------------
    def record_error(self) -> bool:
        with self._lock:
            return self._breakers.record_error(self._engine.profile)

    def record_success(self) -> None:
        with self._lock:
            self._breakers.record_success()

    def kill(self, reason: str) -> None:
        with self._lock:
            self._breakers.kill(reason)

    def restart(self, reason: str) -> BreakerReset:
        with self._lock:
            return self._breakers.restart(reason)

    def reset_weekly(self, reason: str) -> BreakerReset:
        with self._lock:
            return self._breakers.reset_weekly(reason)

    def halt_reconciliation(self, detail: str) -> None:
        with self._lock:
            self._breakers.halt_reconciliation(detail)

    def reset_reconciliation(self, reason: str) -> BreakerReset:
        with self._lock:
            return self._breakers.reset_reconciliation(reason)

    # -- bots (dashboard commands, spec 010) ------------------------------------------------
    def bot(self, bot_id: str) -> Bot | None:
        with self._lock:
            return self._bots.get(bot_id)

    def upsert_bot(self, bot: Bot) -> None:
        """Add or reconfigure a bot. Raises ``BotConfigError`` if allocations would exceed
        trading capital (checked under the lock, so it can't race an evaluation)."""
        with self._lock:
            self._bots.upsert(bot)

    def set_bot_paused(self, bot_id: str, paused: bool) -> None:
        with self._lock:
            self._bots.set_paused(bot_id, paused)

    def remove_bot(self, bot_id: str) -> None:
        """Delete a bot: its allocation stops counting. The engine checks first that it holds
        nothing and has no working order or pending proposal (spec 013)."""
        with self._lock:
            self._bots.remove(bot_id)
            self._loss_blocks.pop(bot_id, None)

    def set_loss_block(self, bot_id: str, detail: str | None) -> None:
        """The loss guard's verdict for a bot (spec 015): why it can't enter, or None."""
        with self._lock:
            self._loss_blocks[bot_id] = detail

    def loss_block(self, bot_id: str) -> str | None:
        """Why the bot's loss limits stop it from entering; None if they don't. A bot with
        limits that haven't been checked yet is blocked (fail closed)."""
        with self._lock:
            return self._loss_block(bot_id)

    def entry_block(self, bot_id: str) -> str | None:
        """Why an entry approved earlier may not go out now: trading was halted since, or the
        bot's loss limits stop it. None if it may (spec 016)."""
        with self._lock:
            b = self._breakers
            if b.killed or b.halted or b.reconciliation_halted:
                return "trading is halted: re-arm it first"
            return self._loss_block(bot_id)

    def _loss_block(self, bot_id: str) -> str | None:
        bot = self._bots.get(bot_id)
        if bot is None or bot.limits is None:
            return None
        return self._loss_blocks.get(bot_id, "loss limits not checked yet")

    def set_trading_capital(self, capital: Decimal) -> None:
        """New cap after a capital movement. Lowering below the allocations blocks entries."""
        with self._lock:
            self._bots.set_trading_capital(capital)

    # -- internals ---------------------------------------------------------------------------
    def _allocation_guard(self, portfolio: Portfolio, status: BreakerStatus) -> BreakerStatus:
        """Bot allocations above trading capital (e.g. after a cap cut) block entries."""
        if self._bots.consistent_with(portfolio.trading_capital):
            return status
        detail = (
            f"bot allocations {self._bots.allocated} exceed trading capital "
            f"{portfolio.trading_capital}; shrink the bots"
        )
        return replace(status, allow_entries=False, detail=f"{status.detail}; {detail}")

    def _loss_guard(self, bot_id: str, status: BreakerStatus) -> BreakerStatus:
        detail = self._loss_block(bot_id)
        if detail is None:
            return status
        return replace(status, allow_entries=False, detail=f"{status.detail}; {detail}")

    def _exposure(self, portfolio: Portfolio) -> Exposure:
        return exposure_of(portfolio.holdings, tuple(self._reservations.values()))
