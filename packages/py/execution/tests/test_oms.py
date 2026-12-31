from datetime import timedelta
from decimal import Decimal

import pytest

from tradex_core.market import InstrumentRef
from tradex_execution.broker import BrokerUnavailableError, OrderRejectedError
from tradex_execution.model import Fill, Order, OrderRole, OrderStatus
from tradex_execution.oms import UNKNOWN_GRACE, DuplicateOrderError, OrderManager
from tradex_execution.orders import bracket_leg_id
from tradex_execution.ratelimit import TokenBucket
from tradex_execution.testing import COIN, STOCK, Rig

D = Decimal


def test_entry_fills_commits_and_gets_its_bracket_stop(rig: Rig) -> None:
    req = rig.entry()
    order = rig.oms.submit(req)
    assert order.status is OrderStatus.ACCEPTED
    assert order.broker_order_id == "sim-1"
    rig.broker.set_price("AAPL", D(99))
    changed = rig.oms.sync()
    filled = rig.store.get(req.client_order_id)
    assert filled is not None
    assert filled.status is OrderStatus.FILLED
    assert filled.average_price == D(100)
    assert [o.client_order_id for o in changed] == [req.client_order_id]
    assert rig.gate.committed == ["r1"]
    assert rig.oms.positions() == {"AAPL": D(10)}
    assert [o.client_order_id for o in rig.oms.orders()][:1] == [rig.entry().client_order_id]
    assert list(rig.store.fills) == ["sim-1-f1"]
    leg = rig.store.get(bracket_leg_id(req.client_order_id))
    assert leg is not None
    assert leg.request.role is OrderRole.STOP
    assert "unprotected" not in rig.events.kinds()
    rig.broker.set_price("AAPL", D(95))  # stop triggers and fills at its limit
    rig.oms.sync()
    assert rig.oms.positions() == {}
    assert rig.broker.positions() == {}


def test_submitting_twice_never_calls_the_broker_twice(rig: Rig) -> None:
    req = rig.entry()
    first = rig.oms.submit(req)
    again = rig.oms.submit(req)
    assert again == first
    assert rig.broker.submit_calls == 1


def test_lost_response_is_resolved_by_query_not_by_resubmitting(rig: Rig) -> None:
    rig.broker.lose_response = True
    order = rig.oms.submit(rig.entry())
    assert order.status is OrderStatus.ACCEPTED
    assert rig.broker.submit_calls == 1
    assert rig.gate.errors == 1
    assert rig.slept == [1.0]


def test_unreadable_broker_never_triggers_a_blind_resubmit(rig: Rig) -> None:
    down = BrokerUnavailableError("down")
    rig.broker.fail_next = [down, down, down, down]  # submit, then every query fails
    order = rig.oms.submit(rig.entry())
    assert order.status is OrderStatus.SUBMITTED
    assert order.detail == "outcome unknown"
    assert rig.broker.submit_calls == 1
    assert "order_unknown" in rig.events.kinds()
    assert rig.gate.open == {"r1"}  # still reserved: fail closed
    # the broker never got it; after the grace period the reservation is released
    rig.oms.sync()
    assert rig.gate.open == {"r1"}
    rig.clock.at += UNKNOWN_GRACE
    rig.oms.sync()
    assert rig.store.get(order.client_order_id).status is OrderStatus.REJECTED  # type: ignore[union-attr]
    assert rig.gate.released == ["r1"]


def test_query_says_not_placed_then_resubmit_is_safe(rig: Rig) -> None:
    rig.broker.fail_next = [BrokerUnavailableError("timeout before reaching the broker")]
    order = rig.oms.submit(rig.entry())
    assert order.status is OrderStatus.ACCEPTED
    assert rig.broker.submit_calls == 2


def test_last_attempt_lost_is_still_found_by_a_final_query(rig: Rig) -> None:
    oms = OrderManager(
        rig.broker,
        rig.gate,
        rig.store,
        rig.clock,
        rig.events,
        specs={},
        attempts=1,
        sleep=rig.slept.append,
    )
    rig.broker.lose_response = True
    assert oms.submit(rig.entry()).status is OrderStatus.ACCEPTED


def test_broker_rejection_releases_the_reservation_and_counts_an_error(rig: Rig) -> None:
    rig.broker.reject_symbols.add("AAPL")
    order = rig.oms.submit(rig.entry())
    assert order.status is OrderStatus.REJECTED
    assert "broker rejected" in order.detail
    assert rig.gate.released == ["r1"]
    assert rig.gate.errors == 1
    assert "order_rejected" in rig.events.kinds()


def test_duplicate_entry_for_the_same_bot_and_instrument(rig: Rig) -> None:
    rig.oms.submit(rig.entry(key="r1"))
    with pytest.raises(DuplicateOrderError):
        rig.oms.submit(rig.entry(key="r2"))
    assert rig.gate.released == ["r2"]
    rig.oms.submit(rig.entry(key="r3", bot="b2"))  # another bot may


def test_rate_limit_rejects_locally_without_calling_the_broker(rig: Rig) -> None:
    ticks = [0.0]
    bucket = TokenBucket(1, burst=1, clock=lambda: ticks[0], sleep=lambda s: None)
    oms = OrderManager(
        rig.broker,
        rig.gate,
        rig.store,
        rig.clock,
        rig.events,
        specs={},
        limiter=bucket,
        max_wait_seconds=1,
    )
    oms.submit(rig.entry(key="r1"))
    second = oms.submit(rig.entry(key="r2", bot="b2"))
    assert second.status is OrderStatus.REJECTED
    assert "not sent" in second.detail
    assert rig.broker.submit_calls == 1
    assert rig.gate.released == ["r2"]


def test_partial_fills_then_cancel_releases_and_crypto_gets_an_oms_stop(rig: Rig) -> None:
    rig.broker.max_fill = D("0.3")
    req = rig.entry("1", "50000", ref=COIN, stop="48000")
    rig.oms.submit(req)
    rig.broker.set_price("BTC/USD", D(49000))
    rig.oms.sync()
    order = rig.store.get(req.client_order_id)
    assert order is not None
    assert order.status is OrderStatus.PARTIALLY_FILLED
    assert order.filled_quantity == D("0.3")
    assert "unprotected" in rig.events.kinds()  # filling, no stop yet
    rig.oms.cancel(req.client_order_id)
    order = rig.store.get(req.client_order_id)
    assert order is not None
    assert order.status is OrderStatus.CANCELED
    assert rig.gate.released == ["r1"]
    rig.oms.sync()  # entry done -> OMS places the stop-limit for 0.3
    stops = [o for o in rig.store.orders() if o.request.role is OrderRole.STOP]
    assert len(stops) == 1
    assert stops[0].request.quantity == D("0.3")
    assert stops[0].request.stop_price == D(48000)
    assert stops[0].request.limit_price == D("47520.00")
    rig.events.events.clear()
    rig.oms.sync()
    assert "unprotected" not in rig.events.kinds()
    rig.oms.cancel(req.client_order_id)  # already terminal: no-op
    rig.oms.cancel("unknown")


def test_stop_placement_failure_is_reported(rig: Rig) -> None:
    req = rig.entry("1", "50000", ref=COIN, stop="48000")
    rig.oms.submit(req)
    rig.broker.set_price("BTC/USD", D(49000))
    rig.broker.reject_symbols.add("BTC/USD")
    rig.oms.sync()
    assert rig.events.kinds().count("unprotected") == 1


def test_crypto_without_a_spec_cannot_be_protected(rig: Rig) -> None:
    oms = OrderManager(rig.broker, rig.gate, rig.store, rig.clock, rig.events, specs={})
    oms.submit(rig.entry("1", "50000", ref=COIN, stop="48000"))
    rig.broker.set_price("BTC/USD", D(49000))
    oms.sync()
    assert "unprotected" in rig.events.kinds()


def test_bracket_leg_not_visible_yet_is_reported(rig: Rig) -> None:
    req = rig.entry()
    rig.oms.submit(req)
    rig.broker.set_price("AAPL", D(99))
    rig.broker._orders.pop(bracket_leg_id(req.client_order_id))
    rig.broker._orders[req.client_order_id].legs = ()
    rig.oms.sync()
    assert "unprotected" in rig.events.kinds()


def test_exit_sells_and_expiry_is_terminal(rig: Rig) -> None:
    rig.oms.submit(rig.entry(stop=None))
    rig.broker.set_price("AAPL", D(100))
    rig.oms.sync()
    ex = rig.oms.submit(rig.exit("10", "101"))
    rig.broker.expire(ex.client_order_id)
    rig.oms.sync()
    assert rig.store.get(ex.client_order_id).status is OrderStatus.EXPIRED  # type: ignore[union-attr]
    assert rig.oms.positions() == {"AAPL": D(10)}
    assert rig.oms.cash_effect() == D(-1000)


def test_broker_problems_during_sync_are_counted_not_fatal(rig: Rig) -> None:
    rig.oms.submit(rig.entry())
    rig.broker.fail_next = [BrokerUnavailableError("x")]  # the status query
    assert rig.oms.sync() == []
    # status query fails, then the fills feed fails: both counted, nothing changes
    rig.broker.fail_next = [BrokerUnavailableError("query"), OrderRejectedError("fills")]
    assert rig.oms.sync() == []
    assert rig.gate.errors == 3


def test_unknown_fills_overfills_and_illegal_transitions_raise_alerts(rig: Rig) -> None:
    req = rig.entry()
    rig.oms.submit(req)
    rig.broker._fills.append(Fill("f-x", "someone-else", D(1), D(100), D(0), rig.clock.at))
    rig.broker._fills.append(Fill("f-big", req.client_order_id, D(11), D(100), D(0), rig.clock.at))
    rig.oms.sync()
    assert {"unknown_fill", "overfill"} <= set(rig.events.kinds())
    rig.broker._fills.clear()
    rig.broker.set_price("AAPL", D(99))
    rig.oms.sync()
    rig.broker._orders[req.client_order_id].status = OrderStatus.CANCELED
    order = rig.store.get(req.client_order_id)
    assert order is not None
    assert order.status is OrderStatus.FILLED
    rig.oms._refresh(order)
    assert "illegal_transition" in rig.events.kinds()
    # alerts about our own orders are tagged with the bot for the dashboard (spec 010)
    tagged = {k: p for k, p in rig.events.events if k in {"overfill", "illegal_transition"}}
    assert {p["bot_id"] for p in tagged.values()} == {req.bot_id}


def test_constructor_validation(rig: Rig) -> None:
    with pytest.raises(ValueError, match="attempts"):
        OrderManager(rig.broker, rig.gate, rig.store, rig.clock, rig.events, specs={}, attempts=0)


def test_restart_recovers_open_orders_from_the_store(rig: Rig) -> None:
    req = rig.entry()
    rig.oms.submit(req)
    fresh = OrderManager(rig.broker, rig.gate, rig.store, rig.clock, rig.events, specs={})
    rig.clock.at += timedelta(minutes=1)
    rig.broker.set_price("AAPL", D(99))
    fresh.sync()
    assert rig.store.get(req.client_order_id).status is OrderStatus.FILLED  # type: ignore[union-attr]
    assert rig.gate.committed == ["r1"]


def test_cancel_during_a_broker_outage_is_counted_not_raised(rig: Rig) -> None:
    req = rig.entry()
    rig.oms.submit(req)
    rig.broker.fail_next.append(BrokerUnavailableError("down"))
    assert rig.oms.cancel(req.client_order_id) is False
    assert rig.gate.errors == 1
    assert "cancel_failed" in rig.events.kinds()
    assert rig.store.get(req.client_order_id).is_open  # type: ignore[union-attr]
    assert rig.oms.cancel(req.client_order_id) is True
    assert rig.gate.released == ["r1"]


# ------------------------------------------------------------------ exits and resting stops


def _held(rig: Rig, *, ref: InstrumentRef = STOCK, stop: str = "95") -> str:
    """A filled entry of 10 with its protective stop working. Returns the entry's id."""
    order = rig.oms.submit(rig.entry(ref=ref, stop=stop))
    rig.broker.set_price(ref.symbol, D(100))
    rig.oms.sync()
    rig.oms.sync()
    return order.client_order_id


def _working_stops(rig: Rig) -> list[Order]:
    return [o for o in rig.store.open_orders() if o.request.role is OrderRole.STOP]


@pytest.mark.parametrize("ref", [STOCK, COIN])
def test_an_exit_cancels_the_resting_stop_so_it_can_never_sell_twice(
    rig: Rig, ref: InstrumentRef
) -> None:
    _held(rig, ref=ref)
    assert len(_working_stops(rig)) == 1
    order = rig.oms.submit(rig.exit("10", ref=ref))
    assert order.status is not OrderStatus.REJECTED
    assert _working_stops(rig) == []
    rig.broker.set_price(ref.symbol, D(100))
    rig.broker.set_price(ref.symbol, D(94))  # through the old stop
    rig.broker.set_price(ref.symbol, D(96))
    rig.oms.sync()
    assert rig.oms.positions() == {}
    assert rig.broker.positions() == {}


def test_an_exit_replaces_an_older_working_exit(rig: Rig) -> None:
    _held(rig)
    first = rig.oms.submit(rig.exit("10", limit="120", key="x1"))
    second = rig.oms.submit(rig.exit("10", limit="99", key="x2"))
    old = rig.store.get(first.client_order_id)
    assert old is not None
    assert old.status is OrderStatus.CANCELED
    assert second.is_open


def test_an_exit_is_refused_while_the_stop_cannot_be_cancelled(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    _held(rig)
    monkeypatch.setattr(rig.broker, "cancel", lambda _cid: None)  # accepted, never done
    order = rig.oms.submit(rig.exit("10"))
    assert order.status is OrderStatus.REJECTED
    assert order.detail == "not sent: another sell order is still working"
    assert len(_working_stops(rig)) == 1  # still protected
    assert rig.slept == [1.0, 2.0]


def test_an_exit_waits_for_a_slow_cancel(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    _held(rig)
    real = rig.broker.cancel
    asked: list[str] = []
    monkeypatch.setattr(rig.broker, "cancel", asked.append)
    monkeypatch.setattr(rig.oms, "_sleep", lambda _s: real(asked[0]))
    assert rig.oms.submit(rig.exit("10")).is_open
    assert _working_stops(rig) == []


def test_an_exit_sells_only_what_a_partly_filled_stop_left(rig: Rig) -> None:
    _held(rig)
    rig.broker.max_fill = D(4)
    rig.broker.set_price("AAPL", D(95))  # the stop sells 4 of 10
    rig.broker.max_fill = None
    order = rig.oms.submit(rig.exit("10", limit="90"))
    assert order.request.quantity == 6


def test_an_exit_is_refused_when_the_stop_already_sold_everything(rig: Rig) -> None:
    _held(rig)
    rig.broker.set_price("AAPL", D(95))
    order = rig.oms.submit(rig.exit("10"))
    assert order.status is OrderStatus.REJECTED
    assert order.detail == "not sent: nothing left to sell"
    assert rig.oms.positions() == {}


def test_an_exit_is_refused_until_the_cancelled_stops_fills_are_known(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    _held(rig)
    rig.broker.max_fill = D(4)
    rig.broker.set_price("AAPL", D(95))
    rig.broker.max_fill = None
    monkeypatch.setattr(rig.broker, "fills", lambda _since: [])  # the feed lags
    order = rig.oms.submit(rig.exit("10", limit="90"))
    assert order.status is OrderStatus.REJECTED
    assert order.detail == "not sent: waiting for the fills of a cancelled sell order"


def test_an_exit_never_sells_what_another_bot_holds(rig: Rig) -> None:
    rig.oms.submit(rig.entry("10", bot="b2"))
    rig.broker.set_price("AAPL", D(100))
    rig.oms.sync()
    refused = rig.oms.submit(rig.exit("10"))  # b1 holds nothing
    assert (refused.status, refused.detail) == (
        OrderStatus.REJECTED,
        "not sent: nothing left to sell",
    )
    rig.oms.submit(rig.entry("3", key="r2"))
    rig.broker.set_price("AAPL", D(100))
    rig.oms.sync()
    assert rig.oms.submit(rig.exit("10", key="x2")).request.quantity == D(3)
