import itertools
import threading
from decimal import Decimal

import pytest

from tradex_core.settings import TradingMode
from tradex_risk.bots import BotConfigError
from tradex_risk.engine import RiskEngine
from tradex_risk.gate import RiskGate
from tradex_risk.limits import PRESETS, RiskLevel
from tradex_risk.testing import book, bot, crypto, entry, exit_, holding, market, portfolio, ref

D = Decimal
P = PRESETS[RiskLevel.MODERATE]
REASON = "drill finished, all positions checked"


def gate(mode: TradingMode = TradingMode.PAPER, **kw: object) -> RiskGate:
    counter = itertools.count(1)
    return RiskGate(
        RiskEngine(P),
        kw.pop("bots", None) or book(),  # type: ignore[arg-type]
        mode=mode,
        id_factory=lambda: f"r{next(counter)}",
        **kw,  # type: ignore[arg-type]
    )


def test_the_gate_shows_its_limits_read_only() -> None:
    assert gate().profile is P  # published for the dashboard's health panel (spec 012)


def test_approved_entry_reserves_exposure_and_cash() -> None:
    g = gate()
    d = g.evaluate_and_reserve(entry(), portfolio(), market())
    assert d.approved
    assert d.reservation_id == "r1"
    (res,) = g.reservations()
    assert (res.ref, res.quantity, res.notional) == (ref(), D(150), D(15000))


def test_reservations_count_against_later_proposals() -> None:
    g = gate()
    pf = portfolio()
    # crypto cluster: 10% cap = 10k. BTC takes 100 units at 100 = 10k; ETH gets nothing.
    first = g.evaluate_and_reserve(entry(crypto()), pf, market(crypto()))
    second = g.evaluate_and_reserve(entry(crypto("ETH/USD")), pf, market(crypto("ETH/USD")))
    assert first.quantity == D(100)
    assert not second.approved
    assert second.limits["asset_class"] == 0


def test_duplicate_entry_blocked_while_reserved_then_release_frees_it() -> None:
    g = gate()
    pf = portfolio()
    d = g.evaluate_and_reserve(entry(), pf, market())
    again = g.evaluate_and_reserve(entry(), pf, market())
    assert not again.approved
    assert "no_duplicate" in again.reason
    assert d.reservation_id is not None
    assert g.release(d.reservation_id)
    assert not g.release(d.reservation_id)  # already gone
    assert g.evaluate_and_reserve(entry(), pf, market()).approved


def test_commit_drops_the_reservation() -> None:
    g = gate()
    d = g.evaluate_and_reserve(entry(), portfolio(), market())
    assert d.reservation_id is not None
    assert g.commit(d.reservation_id)
    assert g.reservations() == ()


def test_reserved_new_position_counts_toward_bot_position_limit() -> None:
    g = gate(bots=book(bot(max_positions=1)))
    pf = portfolio()
    assert g.evaluate_and_reserve(entry(ref("A")), pf, market(ref("A"))).approved
    d = g.evaluate_and_reserve(entry(ref("B")), pf, market(ref("B")))
    assert not d.approved
    assert d.limits["open_positions"] == 0


def test_reservation_on_a_held_ref_is_not_a_new_position() -> None:
    g = gate(bots=book(bot(max_positions=2)))
    pf = portfolio(holdings=(holding(ref("A"), value="1000"),))
    assert g.evaluate_and_reserve(entry(ref("A")), pf, market(ref("A"))).approved
    assert g.evaluate_and_reserve(entry(ref("B")), pf, market(ref("B"))).approved


def test_live_mode_rejects_entries_unless_the_flag_is_on() -> None:
    off = gate(TradingMode.LIVE)
    assert not off.entries_enabled
    d = off.evaluate_and_reserve(entry(), portfolio(), market())
    assert not d.approved
    assert "entries_enabled" in d.reason
    on = gate(TradingMode.LIVE, live_enabled=True)
    assert on.evaluate_and_reserve(entry(), portfolio(), market()).approved
    assert gate(TradingMode.BACKTEST).entries_enabled


def test_exits_pass_the_gate_when_killed_and_are_not_reserved() -> None:
    g = gate(TradingMode.LIVE)  # flag off too
    g.kill("manual flatten for drill")
    pf = portfolio(holdings=(holding(qty="10"),))
    d = g.evaluate_and_reserve(exit_(), pf, market(known_rules=False))
    assert d.approved
    assert d.quantity == D(10)
    assert d.reservation_id is None
    assert g.reservations() == ()


def test_kill_restart_errors_and_weekly_through_the_gate() -> None:
    g = gate()
    g.kill("manual kill switch from dashboard")
    assert not g.evaluate_and_reserve(entry(), portfolio(), market()).approved
    assert g.restart(REASON).reason == REASON
    assert g.evaluate_and_reserve(entry(), portfolio(), market()).approved
    for _ in range(P.max_errors - 1):
        assert not g.record_error()
    g.record_success()
    for _ in range(P.max_errors):
        halted = g.record_error()
    assert halted
    assert g.breakers.halted
    g.restart(REASON)
    pf = portfolio("94000", capital="100000", week="100000", day="94000", peak="94000")
    assert not g.evaluate_and_reserve(entry(ref("B")), pf, market(ref("B"))).approved
    g.reset_weekly(REASON)
    assert g.evaluate_and_reserve(entry(ref("B")), pf, market(ref("B"))).approved


def test_kill_switch_trigger_is_reported_to_the_caller() -> None:
    g = gate()
    d = g.evaluate_and_reserve(entry(), portfolio("80000", peak="100000"), market())
    assert d.kill_triggered
    assert not d.approved


def test_allocations_above_trading_capital_block_entries() -> None:
    g = gate(bots=book(bot(allocation="100000")))
    d = g.evaluate_and_reserve(entry(), portfolio("50000", capital="50000"), market())
    assert not d.approved
    assert "shrink the bots" in d.reason


def test_concurrent_bots_never_exceed_limits_together() -> None:
    """Many threads, one stale snapshot: reservations alone must keep every cap."""
    bots = [bot(f"b{i}", allocation="10000") for i in range(10)]
    g = RiskGate(RiskEngine(P), book(*bots), mode=TradingMode.PAPER)
    pf = portfolio()
    symbols = [crypto(f"C{i}/USD") for i in range(40)]
    barrier = threading.Barrier(40)
    results = []
    lock = threading.Lock()

    def worker(i: int) -> None:
        r = symbols[i]
        barrier.wait()
        d = g.evaluate_and_reserve(entry(r, bot_id=f"b{i % 10}"), pf, market(r))
        with lock:
            results.append(d)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    reserved = g.reservations()
    total = sum((r.notional for r in reserved), D(0))
    assert len(results) == 40
    assert total <= D(10000)  # crypto cap: 10% of 100k
    assert total <= pf.trading_capital
    assert len({r.ref for r in reserved}) == len(reserved)
    for b in bots:
        assert sum((r.notional for r in reserved if r.bot_id == b.id), D(0)) <= b.allocation
    assert sum(1 for d in results if d.approved) == len(reserved)


def test_reconciliation_halt_through_the_gate_blocks_entries_not_exits() -> None:
    g = gate()
    g.halt_reconciliation("A: ours 10, broker 9")
    assert not g.evaluate_and_reserve(entry(), portfolio(), market()).approved
    pf = portfolio(holdings=(holding(qty="10"),))
    assert g.evaluate_and_reserve(exit_(), pf, market()).approved
    assert g.reset_reconciliation(REASON).reason == REASON
    assert g.evaluate_and_reserve(entry(), portfolio(), market()).approved


def test_bots_are_managed_under_the_gate_lock() -> None:
    g = gate(bots=book(bot("b1", allocation="40000"), capital="100000"))
    assert g.bot("nope") is None
    g.upsert_bot(bot("b2", allocation="60000"))
    with pytest.raises(BotConfigError):  # 40k + 60k + 1 > 100k
        g.upsert_bot(bot("b3", allocation="1"))
    g.remove_bot("b2")  # deleting frees its allocation (spec 013)
    assert g.bot("b2") is None
    g.upsert_bot(bot("b2", allocation="60000"))  # the freed 60k fits again
    g.set_bot_paused("b1", True)
    paused = g.bot("b1")
    assert paused is not None
    assert paused.paused
    d = g.evaluate_and_reserve(entry(bot_id="b1"), portfolio(), market())
    assert not d.approved
    g.set_trading_capital(D(50_000))  # cap cut below the allocations: entries blocked
    d = g.evaluate_and_reserve(entry(bot_id="b2"), portfolio(capital="50000"), market())
    assert not d.approved
    assert "shrink the bots" in d.reason
