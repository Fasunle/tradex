"""The test trade (spec 016): a small paper trade through the real queue, gate, OMS and guard."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.engine import Engine

from tradex_core.clock import FixedClock
from tradex_core.market import AssetClass, InstrumentRef
from tradex_core.settings import Settings, TradingMode
from tradex_db.bar_store import SqlBarStore
from tradex_db.commands import Command, CommandKind, CommandStatus
from tradex_db.paper_test import SNAPSHOT_KEY, TEST_BOT
from tradex_engine import paper_test
from tradex_engine.orchestration_store import bot_row, update_bot
from tradex_engine.paper_test import FINISHED, PaperTestError, Stage, pick_coin
from tradex_engine.runtime import Runtime, build_runtime, stocks_open
from tradex_engine.testing import BOT, BTC, SPEC, TUESDAY, Feed, make_db, seed, sim_broker
from tradex_execution.broker import BrokerUnavailableError, OrderRejectedError
from tradex_execution.model import BrokerOrder, OrderRequest, OrderRole, OrderStatus
from tradex_execution.simulated import SimulatedBroker
from tradex_execution.testing import RecordingEvents
from tradex_orchestrator.approvals import ProposalStatus
from tradex_orchestrator.snapshot import holdings

D = Decimal
PRICE = D(50_000)


class Rig:
    """An engine whose clock and market the test moves."""

    def __init__(
        self,
        broker: SimulatedBroker | None = None,
        *,
        mode: Settings | None = None,
        step: Decimal | None = None,
    ) -> None:
        self.db: Engine = make_db()
        seed(self.db, autonomy=1)
        if step is not None:
            SqlBarStore(self.db).ensure_instrument(BTC, replace(SPEC, lot_step=step))
        update_bot(self.db, BOT, allocation=D(1000))
        self.broker = broker or sim_broker()
        self.settings = mode or Settings()
        self.now = TUESDAY
        self.keys = 0
        self.boot()

    def boot(self) -> None:
        """Start the engine (again)."""
        self.clock = FixedClock(self.now)
        self.broker.clock = lambda: self.now
        self.events = RecordingEvents()
        self.rt: Runtime = build_runtime(
            self.db,
            self.settings,
            broker=self.broker,
            prices=Feed(str(PRICE)),
            clock=self.clock,
            events=self.events,
        )
        self.rt.oms._sleep = lambda _s: None
        self.rt.startup()

    def wait(self, seconds: float = 10) -> None:
        self.now += timedelta(seconds=seconds)
        self.clock.set(self.now)

    def tick(self, seconds: float = 10) -> None:
        self.wait(seconds)
        self.broker.set_price("BTC/USD", PRICE)
        self.rt.advance_test_trade()

    def run(self, kind: CommandKind, **payload: Any) -> Command:
        self.keys += 1
        command, _ = self.rt.command_store.enqueue(
            kind=kind,
            payload=payload,
            actor="me",
            reauthenticated=True,
            idempotency_key=f"k{self.keys}",
            at=self.now,
        )
        self.rt.process_commands()
        done = self.rt.command_store.get(command.id)
        assert done is not None
        return done

    def start(self) -> None:
        done = self.run(CommandKind.TEST_TRADE, bot_id=BOT)
        assert done.status is CommandStatus.DONE, done.result

    def approve(self) -> None:
        (item,) = [p for p in self.rt.queue.pending() if p.bot_id == TEST_BOT]
        done = self.run(CommandKind.APPROVE_PROPOSAL, proposal_id=item.id)
        assert done.result is not None
        assert done.result["status"] in {"approved", "failed"}

    @property
    def state(self) -> dict[str, Any]:
        stored = self.rt.snapshots.get(SNAPSHOT_KEY)
        assert stored is not None
        return stored.payload

    @property
    def stage(self) -> str:
        return str(self.state["stage"])

    @property
    def last(self) -> str:
        return str(self.state["steps"][-1]["text"])

    def held(self) -> Decimal:
        return holdings(self.rt.oms.orders()).get((TEST_BOT, BTC), D(0))

    def until_finished(self, seconds: float = 10, limit: int = 100) -> None:
        for _ in range(limit):
            if self.stage in FINISHED | {Stage.STUCK}:
                return
            self.tick(seconds)
        raise AssertionError(self.state)


def error(command: Command) -> str:
    assert command.status is CommandStatus.FAILED, command.result
    assert command.result is not None
    return str(command.result["error"])


class Loses(SimulatedBroker):
    """The account shows none of the coins it bought."""

    def positions(self) -> dict[str, Decimal]:
        super().positions()
        return {}


class RefusesSells(SimulatedBroker):
    refuse: Callable[[OrderRequest], bool] = staticmethod(lambda r: r.role is not OrderRole.ENTRY)

    def submit(self, request: OrderRequest) -> BrokerOrder:
        if self.refuse(request):
            raise OrderRejectedError("sells are off")
        return super().submit(request)


# ------------------------------------------------------------------ the whole way


def test_a_test_trade_goes_from_proposal_to_sold() -> None:
    rig = Rig()
    rig.start()
    (item,) = rig.rt.queue.pending()
    assert item.bot_id == TEST_BOT
    assert D(19) < item.quantity * item.entry_price <= D(20)
    assert item.stop is not None
    assert item.stop == PRICE * D("0.98")
    rig.tick()
    assert rig.stage == Stage.APPROVAL
    assert rig.rt.oms.orders() == []  # nothing is bought before you approve

    rig.approve()
    rig.until_finished()
    assert rig.stage == Stage.DONE
    assert rig.held() == 0
    assert rig.broker.positions() == {}
    assert not any(o.is_open for o in rig.rt.oms.orders())
    roles = [o.request.role for o in rig.rt.oms.orders()]
    assert roles == [OrderRole.ENTRY, OrderRole.STOP, OrderRole.EXIT]
    texts = [s["text"] for s in rig.state["steps"]]
    assert texts[0] == "Proposal for BTC/USD is waiting for your approval"
    assert texts[1] == "You approved it; the buy order was sent"
    assert texts[2].startswith("Bought 0.0004 BTC/USD at 50500.00")
    assert texts[3] == "The stop loss is working at 49000"
    assert texts[4] == "Sell order 1 sent"
    assert texts[5] == "Everything is sold. The test cost $0.40 before fees"
    assert all(s["ok"] for s in rig.state["steps"])
    assert rig.rt.gate.bot(TEST_BOT) is None  # its $20 is free again
    assert rig.rt.gate.reservations() == ()
    assert rig.rt.losses.state(TEST_BOT) is None
    assert rig.events.kinds().count("test_trade") == 6
    rig.rt.reconcile()
    assert not rig.rt.gate.breakers.reconciliation_halted

    rig.start()  # a second one can start after it
    assert rig.stage == Stage.APPROVAL
    rig.approve()
    rig.until_finished()
    assert rig.stage == Stage.DONE


def test_the_job_does_nothing_without_a_test(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()

    def fail() -> None:
        raise AssertionError("no broker call without a test")

    monkeypatch.setattr(rig.rt.oms, "sync", fail)
    rig.rt.advance_test_trade()
    assert rig.rt.tests.advance() is False


def test_it_leaves_your_bot_alone() -> None:
    rig = Rig()
    before = rig.rt.losses.state(BOT)
    rig.start()
    rig.approve()
    rig.until_finished()
    assert rig.rt.losses.state(BOT) == before
    assert all(o.request.bot_id == TEST_BOT for o in rig.rt.oms.orders())
    row = bot_row(rig.db, BOT)
    assert row is not None
    assert row.allocation == D(1000)


# ------------------------------------------------------------------ refused at the start


def test_never_with_real_money() -> None:
    rig = Rig(mode=Settings(trading_mode=TradingMode.LIVE, live_trading_confirmed=True))
    assert "paper money" in error(rig.run(CommandKind.TEST_TRADE, bot_id=BOT))
    assert rig.rt.gate.bot(TEST_BOT) is None


def test_only_one_at_a_time() -> None:
    rig = Rig()
    rig.start()
    assert "already running" in error(rig.run(CommandKind.TEST_TRADE, bot_id=BOT))
    assert len(rig.rt.queue.pending()) == 1


def test_it_needs_free_trading_capital() -> None:
    rig = Rig()
    assert rig.run(CommandKind.SET_ALLOCATION, bot_id=BOT, allocation="9981").result
    assert "$20 of trading capital" in error(rig.run(CommandKind.TEST_TRADE, bot_id=BOT))
    rig.run(CommandKind.SET_ALLOCATION, bot_id=BOT, allocation="9980")
    rig.start()


def test_a_halted_account_refuses_it() -> None:
    rig = Rig()
    rig.run(CommandKind.HALT, reason="checking something")
    assert "risk checks refused it: breakers" in error(rig.run(CommandKind.TEST_TRADE, bot_id=BOT))
    assert rig.rt.gate.bot(TEST_BOT) is None


def test_a_size_below_the_brokers_minimum_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()
    monkeypatch.setattr(paper_test, "SIZE", D("9.98"))
    message = error(rig.run(CommandKind.TEST_TRADE, bot_id=BOT))
    assert "allow only $5.00 of BTC/USD; a test needs $10" in message  # 0.0001 BTC steps
    assert rig.rt.gate.reservations() == ()
    assert rig.rt.gate.bot(TEST_BOT) is None


def test_crypto_bots_only_and_known_bots_only() -> None:
    rig = Rig()
    rig.run(
        CommandKind.CREATE_BOT,
        name="stocks",
        strategy="pullback_mr",
        asset_class="equity",
        allocation="0",
    )
    assert "crypto bots" in error(rig.run(CommandKind.TEST_TRADE, bot_id="stocks"))
    assert "unknown bot" in error(rig.run(CommandKind.TEST_TRADE, bot_id="ghost"))


def test_an_unreachable_broker_refuses_it() -> None:
    rig = Rig()
    rig.broker.fail_next = [BrokerUnavailableError("down")]
    with pytest.raises(PaperTestError, match="can't be reached"):
        rig.rt.tests.start(BOT)
    assert rig.rt.gate.bot(TEST_BOT) is None


def test_it_picks_a_coin_nobody_holds_or_trades() -> None:
    def coin(symbol: str) -> InstrumentRef:
        return InstrumentRef(symbol, "alpaca", AssetClass.CRYPTO)

    aave, eth, sol = coin("AAVE/USD"), coin("ETH/USD"), coin("SOL/USD")
    spy = InstrumentRef("SPY", "alpaca", AssetClass.EQUITY)
    coins = {r: replace(SPEC, ref=r) for r in (spy, aave, sol, eth, BTC)}  # lots of 0.0001
    assert pick_coin(coins, [], {}) == BTC
    assert pick_coin(coins, [], {"BTC/USD": D("0.1"), "ETH/USD": D(0)}) == eth
    assert pick_coin(coins, [], {"BTC/USD": D("0.0001")}) == eth
    assert pick_coin(coins, [], {"BTC/USD": D("0.00009")}) == BTC  # a rest nobody can sell
    assert pick_coin({r: coins[r] for r in (spy, aave)}, [], {}) == aave
    assert pick_coin({spy: coins[spy]}, [], {}) is None
    rig = Rig()
    rig.start()
    rig.approve()  # the buy is working
    assert pick_coin(coins, rig.rt.oms.orders(), {}) == eth


def test_no_free_coin_refuses_it() -> None:
    rig = Rig()
    rig.broker.force_position("BTC/USD", D("0.1"))
    assert "every coin is held" in error(rig.run(CommandKind.TEST_TRADE, bot_id=BOT))


# ------------------------------------------------------------------ nothing bought


def test_a_rejected_or_expired_proposal_ends_it() -> None:
    rig = Rig()
    rig.start()
    (item,) = rig.rt.queue.pending()
    rig.run(CommandKind.REJECT_PROPOSAL, proposal_id=item.id, reason="not now")
    rig.tick()
    assert (rig.stage, rig.last) == (Stage.FAILED, "Nothing was bought: rejected: not now")

    rig.start()
    rig.wait(3601)
    rig.rt.expire_approvals()
    rig.tick()
    assert rig.stage == Stage.FAILED
    assert "expired" in rig.last


def test_a_refused_buy_ends_it() -> None:
    rig = Rig()
    rig.broker.reject_symbols = {"BTC/USD"}
    rig.start()
    rig.approve()
    rig.tick()
    assert rig.stage == Stage.FAILED
    assert "not tradable" in rig.last


def test_a_buy_that_never_fills_is_cancelled_after_five_minutes() -> None:
    rig = Rig()
    rig.start()
    rig.approve()
    rig.wait()
    rig.rt.advance_test_trade()  # the market doesn't move, so nothing fills
    assert rig.stage == Stage.BUYING
    rig.wait(299)
    rig.rt.advance_test_trade()
    assert rig.stage == Stage.BUYING
    assert [o.is_open for o in rig.rt.oms.orders()] == [True]
    rig.wait(1)
    rig.rt.advance_test_trade()
    rig.rt.advance_test_trade()
    assert (rig.stage, rig.last) == (
        Stage.FAILED,
        "Nothing was bought: it wasn't filled in time",
    )
    assert rig.rt.oms.orders()[0].status is OrderStatus.CANCELED
    assert rig.rt.gate.reservations() == ()


def test_a_cancelled_buy_waits_for_a_fill_the_account_already_shows() -> None:
    rig = Rig()
    rig.start()
    rig.approve()
    (entry,) = rig.rt.oms.orders()
    rig.broker.cancel(entry.client_order_id)
    rig.broker.force_position("BTC/USD", D("0.0001"))  # filled, but the fill isn't listed yet
    rig.wait()
    rig.rt.advance_test_trade()
    assert rig.stage == Stage.BUYING
    rig.broker.force_position("BTC/USD", D(0))
    rig.rt.advance_test_trade()
    assert rig.stage == Stage.FAILED


# ------------------------------------------------------------------ the stop and the sell


def test_a_partly_filled_buy_is_protected_and_sold() -> None:
    rig = Rig()
    rig.start()
    rig.approve()
    rig.broker.max_fill = D("0.0001")
    rig.tick()
    rig.broker.max_fill = None
    rig.wait(301)
    for _ in range(12):
        rig.rt.advance_test_trade()
        rig.wait()
    rig.until_finished()
    assert rig.stage == Stage.DONE
    assert rig.held() == 0
    assert rig.broker.positions() == {}


def test_a_refused_stop_sells_at_once_and_fails_the_test() -> None:
    broker = RefusesSells(clock=lambda: TUESDAY)
    broker.refuse = lambda r: r.role is OrderRole.STOP
    rig = Rig(broker)
    rig.start()
    rig.approve()
    rig.until_finished()
    assert rig.stage == Stage.FAILED
    failed = [s["text"] for s in rig.state["steps"] if not s["ok"]]
    assert failed == ["The stop loss was refused: broker rejected: sells are off"]
    assert rig.last.startswith("Everything is sold")
    assert rig.held() == 0


def fee_broker(kind: type[SimulatedBroker] = SimulatedBroker) -> SimulatedBroker:
    return kind(clock=lambda: TUESDAY, coin_fee_rate=D("0.0025"))


def test_a_fee_taken_in_the_coin_no_longer_disturbs_the_test() -> None:
    """The trade of 2026-12-31 (spec 020): the stop works, everything sells, nothing halts."""
    rig = Rig(fee_broker(), step=D("0.000000001"))
    rig.start()
    rig.approve()
    rig.until_finished()
    assert rig.stage == Stage.DONE, rig.state
    assert all(s["ok"] for s in rig.state["steps"])
    assert any("The stop loss is working" in s["text"] for s in rig.state["steps"])
    assert rig.broker.positions() == {}
    assert holdings(rig.rt.oms.orders()) == {}
    rig.rt.reconcile()
    assert not rig.rt.gate.breakers.reconciliation_halted
    rig.wait()
    rig.start()  # and another one can start


def test_coins_missing_from_the_account_keep_the_test_watched() -> None:
    rig = Rig(fee_broker(Loses), step=D("0.000000001"))
    rig.start()
    rig.approve()
    rig.broker.reject_stops = True
    rig.until_finished(30)
    assert rig.stage == Stage.STUCK  # it used to end as failed, and nothing watched it any more
    assert rig.rt.tests.bot is not None
    held = rig.held()
    assert held > 0
    assert f"Our records show {held.normalize():f} BTC/USD, but the account shows 0" in rig.last


def test_a_position_abandoned_before_the_fix_is_repaired_after_a_restart() -> None:
    rig = Rig(fee_broker(), step=D("0.000000001"))
    rig.start()
    rig.approve()
    rig.broker.hidden_position = True
    rig.broker.reject_stops = True
    for _ in range(3):
        rig.tick()
    assert rig.held() > 0
    state = {**rig.state, "stage": "failed", "sells": 0}
    rig.rt.snapshots.put(SNAPSHOT_KEY, state, rig.now)
    rig.broker.hidden_position = False
    rig.broker.reject_stops = False
    rig.boot()
    assert rig.stage == Stage.STUCK
    assert rig.rt.tests.bot is not None
    assert "still holds" in rig.last
    assert holdings(rig.rt.oms.orders())[(TEST_BOT, BTC)] == rig.broker.positions()["BTC/USD"]
    rig.rt.check_losses()  # the second check without a stop: the loss guard places one
    (stop,) = [o for o in rig.rt.oms.orders() if o.is_open]
    assert stop.request.role is OrderRole.STOP
    assert stop.request.quantity == rig.broker.positions()["BTC/USD"]
    rig.start()  # "Trying to sell again"
    rig.until_finished()
    assert rig.broker.positions() == {}
    assert rig.held() == 0


def test_a_finished_failed_test_stays_failed_after_a_restart() -> None:
    rig = Rig()
    rig.start()
    (item,) = rig.rt.queue.pending()
    rig.run(CommandKind.REJECT_PROPOSAL, proposal_id=item.id)
    rig.tick()
    assert rig.stage == Stage.FAILED
    rig.boot()
    assert rig.stage == Stage.FAILED


def test_a_sell_that_keeps_failing_gets_stuck_and_can_be_retried() -> None:
    broker = RefusesSells(clock=lambda: TUESDAY)
    broker.refuse = lambda r: r.role is OrderRole.EXIT
    rig = Rig(broker)
    rig.start()
    rig.approve()
    rig.until_finished(60)
    assert (rig.stage, rig.last) == (Stage.STUCK, "Couldn't sell after 5 tries")
    exits = [o for o in rig.rt.oms.orders() if o.request.role is OrderRole.EXIT]
    assert len(exits) >= 5
    assert rig.held() > 0
    assert rig.rt.tests.bot is not None  # the loss guard keeps watching it
    rig.tick()
    assert rig.stage == Stage.STUCK
    broker.refuse = lambda _r: False
    rig.start()
    assert rig.stage == Stage.SELLING
    rig.until_finished()
    assert rig.held() == 0
    assert rig.stage == Stage.FAILED  # it did need a second go


def test_a_stuck_test_ends_once_something_else_closed_it() -> None:
    broker = RefusesSells(clock=lambda: TUESDAY)
    broker.refuse = lambda r: r.role is OrderRole.EXIT
    rig = Rig(broker)
    rig.start()
    rig.approve()
    rig.until_finished(60)
    broker.refuse = lambda _r: False
    rig.run(CommandKind.HALT, reason="close everything")
    rig.tick()
    rig.tick()
    assert rig.held() == 0
    assert rig.stage == Stage.FAILED


def test_a_stop_that_never_shows_up_is_given_up_after_two_minutes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = Rig()
    monkeypatch.setattr(rig.rt.oms, "_protect", lambda _selling: None)
    rig.start()
    rig.approve()
    rig.tick()
    assert rig.stage == Stage.PROTECTING
    rig.tick(119)
    assert rig.stage == Stage.PROTECTING
    rig.tick(1)
    assert rig.stage == Stage.SELLING
    assert rig.state["steps"][3]["text"] == "No stop loss was placed in time"
    rig.until_finished()
    assert rig.stage == Stage.FAILED
    assert rig.held() == 0


def test_it_waits_for_the_fills_of_a_filled_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Alpaca can call an order filled before it lists the fills."""
    rig = Rig()
    rig.start()
    rig.approve()
    fills = rig.broker.fills
    monkeypatch.setattr(rig.broker, "fills", lambda _since: [])
    rig.tick()
    assert rig.stage == Stage.BUYING
    monkeypatch.setattr(rig.broker, "fills", fills)
    rig.tick()
    assert rig.stage == Stage.SELLING
    monkeypatch.setattr(rig.broker, "fills", lambda _since: [])
    rig.tick()
    rig.tick(300)
    assert rig.broker.positions() == {}  # sold, but our records don't know yet
    assert rig.stage == Stage.SELLING
    assert [o.request.role for o in rig.rt.oms.orders()].count(OrderRole.EXIT) == 1
    monkeypatch.setattr(rig.broker, "fills", fills)
    rig.until_finished()
    assert rig.stage == Stage.DONE


def test_an_approved_buy_that_never_went_out_ends_it() -> None:
    rig = Rig()
    rig.start()
    (item,) = rig.rt.queue.pending()
    rig.rt.queue._store.put(replace(item, status=ProposalStatus.APPROVED))
    rig.tick()
    rig.tick(299)
    assert rig.stage == Stage.BUYING
    rig.tick(1)
    assert (rig.stage, rig.last) == (Stage.FAILED, "The buy order never went out")


def test_a_position_closed_before_its_stop_is_seen(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()
    monkeypatch.setattr(rig.rt.oms, "_protect", lambda _selling: None)
    rig.start()
    rig.approve()
    rig.tick()
    rig.run(CommandKind.HALT, reason="stop everything")
    rig.tick()
    rig.until_finished()
    assert rig.held() == 0
    assert any("before the stop was seen" in s["text"] for s in rig.state["steps"])


def test_it_sells_even_if_the_account_cant_be_read(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()
    rig.start()
    rig.approve()

    def down() -> dict[str, Decimal]:
        raise BrokerUnavailableError("down")

    monkeypatch.setattr(rig.broker, "positions", down)
    rig.until_finished()
    assert rig.stage == Stage.DONE
    assert rig.held() == 0


def test_a_missing_price_counts_as_a_failed_try(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()
    rig.start()
    rig.approve()
    market = rig.rt.view.market

    def gone(_ref: InstrumentRef) -> None:
        raise LookupError("no price")

    monkeypatch.setattr(rig.rt.view, "market", gone)
    rig.tick()
    assert rig.last == "Sell order 1 failed: no price"
    monkeypatch.setattr(rig.rt.view, "market", market)
    rig.until_finished()
    assert rig.held() == 0
    assert rig.stage == Stage.FAILED


def test_it_isnt_finished_while_an_order_is_still_open(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()
    monkeypatch.setattr(rig.rt.oms, "_protect", lambda _selling: None)
    rig.start()
    rig.approve()
    rig.tick()
    state = rig.rt.tests._current()
    (entry,) = rig.rt.oms.orders()
    cancelled: list[str] = []
    monkeypatch.setattr(rig.rt.oms, "cancel", cancelled.append)
    rig.rt.tests._finish(state, [replace(entry, status=OrderStatus.ACCEPTED)])
    assert cancelled == [entry.client_order_id]
    assert rig.stage == Stage.PROTECTING
    assert rig.rt.gate.bot(TEST_BOT) is not None


# ------------------------------------------------------------------ restart and halt


def test_a_restart_expires_a_waiting_proposal() -> None:
    rig = Rig()
    rig.start()
    rig.boot()
    rig.tick()
    assert rig.stage == Stage.FAILED
    assert "restart" in rig.last
    rig.start()


@pytest.mark.parametrize("ticks", [0, 1, 2])
def test_a_restart_carries_on_and_never_trades_twice(ticks: int) -> None:
    rig = Rig()
    rig.start()
    rig.approve()
    for _ in range(ticks):
        rig.tick()
    rig.boot()
    if rig.stage not in FINISHED:
        assert rig.rt.gate.bot(TEST_BOT) is not None
    rig.until_finished()
    assert rig.stage == Stage.DONE
    roles = [o.request.role for o in rig.rt.oms.orders()]
    assert roles.count(OrderRole.ENTRY) == 1
    assert rig.broker.positions() == {}


def test_a_restart_without_free_capital_still_sells() -> None:
    rig = Rig()
    rig.start()
    rig.approve()
    rig.broker.set_price("BTC/USD", PRICE)
    update_bot(rig.db, BOT, allocation=D(10_000))
    rig.boot()
    assert rig.rt.gate.bot(TEST_BOT) is None
    rig.until_finished()
    assert rig.held() == 0


def test_halt_closes_a_running_test_and_blocks_the_waiting_approval() -> None:
    rig = Rig()
    rig.start()
    (item,) = rig.rt.queue.pending()
    rig.run(CommandKind.HALT, reason="stop everything")
    rig.run(CommandKind.APPROVE_PROPOSAL, proposal_id=item.id)
    assert rig.rt.oms.orders() == []
    rig.tick()
    assert rig.stage == Stage.FAILED

    rig = Rig()
    rig.start()
    rig.approve()
    rig.tick()
    rig.run(CommandKind.HALT, reason="stop everything")
    rig.until_finished()
    assert rig.held() == 0


# ------------------------------------------------------------------ invariants


class Flaky(SimulatedBroker):
    """Refuses some orders and drops some calls, as told by a list of coin flips."""

    flips: list[int]

    def submit(self, request: OrderRequest) -> BrokerOrder:
        flip = self.flips.pop() if self.flips else 0
        if flip == 1:
            raise OrderRejectedError("no")
        if flip == 2:
            raise BrokerUnavailableError("down")
        return super().submit(request)


@settings(max_examples=40, deadline=None)
@given(
    flips=st.lists(st.integers(0, 2), max_size=8),
    fill=st.sampled_from([None, D("0.0001"), D("0.0003")]),
    restarts=st.sets(st.integers(0, 10), max_size=2),
    prices=st.lists(st.sampled_from([48_000, 49_500, 50_000, 50_600]), min_size=1, max_size=8),
)
def test_it_never_sells_more_than_it_bought_and_ends_flat(
    flips: list[int], fill: Decimal | None, restarts: set[int], prices: list[int]
) -> None:
    broker = Flaky(clock=lambda: TUESDAY)
    broker.flips = []
    rig = Rig(broker)
    rig.rt.oms._sleep = lambda _s: None
    rig.start()
    broker.flips = list(flips)
    broker.max_fill = fill
    rig.approve()
    for i in range(80):
        if rig.stage in FINISHED | {Stage.STUCK}:
            break
        if i in restarts:
            rig.boot()
            rig.rt.oms._sleep = lambda _s: None
        rig.wait(30)
        broker.set_price("BTC/USD", D(prices[i % len(prices)]))
        rig.rt.advance_test_trade()
        rig.rt.sync_orders()
        assert rig.held() >= 0
        assert broker.positions().get("BTC/USD", D(0)) >= 0
    assert rig.stage in FINISHED | {Stage.STUCK}, rig.state
    if rig.stage in FINISHED:
        assert rig.held() == 0
        assert broker.positions() == {}
        assert not any(o.is_open for o in rig.rt.oms.orders())


# ------------------------------------------------------------------ run now


def test_run_now_checks_the_market_with_a_reason_per_instrument() -> None:
    rig = Rig()
    done = rig.run(CommandKind.RUN_BOT, bot_id=BOT)
    assert done.result is not None
    assert done.result["checked"] == {"BTC/USD": "wants to buy: waiting for your approval"}
    assert done.result["prices_to"].startswith("2026-12-07")  # the last daily bar
    assert len(rig.rt.queue.pending()) == 1
    again = rig.run(CommandKind.RUN_BOT, bot_id=BOT)
    assert again.result is not None
    assert "no_duplicate" in again.result["checked"]["BTC/USD"]  # never two for the same thing
    assert len(rig.rt.queue.pending()) == 1


def test_run_now_refusals() -> None:
    rig = Rig()
    assert "unknown bot" in error(rig.run(CommandKind.RUN_BOT, bot_id="ghost"))
    rig.run(CommandKind.PAUSE_BOT, bot_id=BOT)
    assert "resume it first" in error(rig.run(CommandKind.RUN_BOT, bot_id=BOT))
    rig.run(CommandKind.RESUME_BOT, bot_id=BOT)
    with rig.rt._cycles:
        assert "already running" in error(rig.run(CommandKind.RUN_BOT, bot_id=BOT))
    with pytest.raises(ValueError, match="unknown bot"):
        rig.rt.run_bot("ghost")


def test_run_now_reports_a_crash_and_halts_the_bot(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()

    def crash(_run: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(rig.rt.cycle, "run", crash)
    assert "crashed: RuntimeError: boom" in error(rig.run(CommandKind.RUN_BOT, bot_id=BOT))
    assert "resume it first" in error(rig.run(CommandKind.RUN_BOT, bot_id=BOT))
    assert not rig.rt._cycles.locked()


def test_a_new_bot_sees_its_instruments_without_a_restart() -> None:
    rig = Rig()
    rig.run(
        CommandKind.CREATE_BOT,
        name="fresh",
        strategy="pullback_mr",
        asset_class="crypto",
        allocation="100",
    )
    rig.run(CommandKind.RESUME_BOT, bot_id="fresh")
    done = rig.run(CommandKind.RUN_BOT, bot_id="fresh")
    assert done.result is not None
    assert list(done.result["checked"]) == ["BTC/USD"]


@pytest.mark.parametrize(
    ("at", "is_open"),
    [
        (datetime(2026, 12, 8, 14, 29, tzinfo=UTC), False),
        (datetime(2026, 12, 8, 14, 30, tzinfo=UTC), True),
        (datetime(2026, 12, 8, 20, 59, tzinfo=UTC), True),
        (datetime(2026, 12, 8, 21, 0, tzinfo=UTC), False),
        (datetime(2026, 12, 11, 15, 0, tzinfo=UTC), True),
        (datetime(2026, 12, 12, 15, 0, tzinfo=UTC), False),
    ],
)
def test_stock_hours(at: datetime, is_open: bool) -> None:
    assert stocks_open(at) is is_open


def test_run_now_for_stocks_waits_for_the_market() -> None:
    rig = Rig()
    rig.run(
        CommandKind.CREATE_BOT,
        name="stocks",
        strategy="pullback_mr",
        asset_class="equity",
        allocation="0",
    )
    rig.run(CommandKind.RESUME_BOT, bot_id="stocks")
    assert rig.run(CommandKind.RUN_BOT, bot_id="stocks").status is CommandStatus.DONE
    rig.wait(12 * 3600)
    assert "9:30 to 16:00" in error(rig.run(CommandKind.RUN_BOT, bot_id="stocks"))


def test_a_halt_blocks_an_approval_that_was_already_waiting() -> None:
    """Regression: approving after a Halt used to send the buy."""
    rig = Rig()
    rig.rt.crypto_cycle()
    (item,) = rig.rt.queue.pending()
    rig.run(CommandKind.HALT, reason="stop everything")
    done = rig.run(CommandKind.APPROVE_PROPOSAL, proposal_id=item.id)
    assert done.result is not None
    assert done.result["status"] == "rejected"
    assert rig.rt.oms.orders() == []
    assert rig.rt.gate.reservations() == ()
