"""The trade journal hook in the cycle (spec 019): complete, and never in the way of a trade."""

from decimal import Decimal

import pytest

from tradex_orchestrator.autonomy import Autonomy
from tradex_orchestrator.cycle import BotRun
from tradex_orchestrator.fusion import ReportVerdict
from tradex_orchestrator.journal import NoDecisionLog, Outcome
from tradex_orchestrator.testing import COIN, STOCK, PaperWorld, report, signal
from tradex_quant.strategies import PullbackMeanReversion
from tradex_quant.strategy import Direction
from tradex_quant.testing import close_series
from tradex_risk.model import Intent

D = Decimal


def holding() -> PaperWorld:
    """A world where b1 bought STOCK at L2."""
    w = PaperWorld()
    w.reports.reports["AAPL"] = report()
    w.cycle.run(w.bot(Autonomy.L2, signal()))
    w.move(STOCK, "100")
    w.oms.sync()
    return w


def test_a_sent_buy_is_recorded_with_its_links_and_market() -> None:
    w = PaperWorld()
    w.reports.reports["AAPL"] = report()
    w.view.series = {STOCK: close_series([float(i) for i in range(1, 80)])}
    result = w.cycle.run(w.bot(Autonomy.L2, signal()))
    (r,) = w.journal.records
    assert (r.bot_id, r.strategy, r.ref, r.intent) == ("b1", "scripted", STOCK, Intent.ENTRY)
    assert (r.outcome, r.client_order_id, r.reservation_id) == (
        Outcome.SENT,
        result.sent[0],
        "res-1",
    )
    assert (r.price, r.regime, r.at) == (D(100), "risk_on", result.at)
    assert r.stop is not None
    assert r.strength is not None
    assert r.facts["return_60"] is not None
    assert "order sent" in r.detail


def test_a_queued_buy_links_to_its_proposal() -> None:
    w = PaperWorld()
    result = w.cycle.run(w.bot(Autonomy.L1, signal()))
    (r,) = w.journal.records
    assert (r.outcome, r.reservation_id, r.client_order_id) == (
        Outcome.WAITING,
        result.queued[0],
        None,
    )


def test_buys_that_dont_happen_are_recorded_with_the_reason() -> None:
    w = PaperWorld()
    w.cycle.run(w.bot(Autonomy.L0, signal()))
    w.reports.reports["AAPL"] = report(verdict=ReportVerdict.AVOID)
    w.cycle.run(w.bot(Autonomy.L2, signal()))
    w.reports.reports.clear()
    w.cycle.run(w.bot(Autonomy.L2, signal(stop=None)))
    w.gate.halt_reconciliation("testing the journal")
    w.cycle.run(w.bot(Autonomy.L2, signal()))
    assert [r.outcome for r in w.journal.records] == [
        Outcome.SIGNAL_ONLY,
        Outcome.SKIPPED,
        Outcome.SKIPPED,
        Outcome.REFUSED,
    ]
    assert "research says no" in w.journal.records[1].detail
    assert (w.journal.records[2].stop, w.journal.records[2].detail) == (
        None,
        "wants to buy, but has no stop loss level",
    )
    assert w.journal.records[3].detail.startswith("not sent: ")


def test_sells_are_recorded_but_not_when_there_is_nothing_to_sell() -> None:
    w = holding()
    result = w.cycle.run(
        w.bot(Autonomy.L2, signal(direction=Direction.FLAT), signal(COIN, direction=Direction.FLAT))
    )
    (_, r) = w.journal.records
    assert (r.intent, r.ref, r.client_order_id) == (Intent.EXIT, STOCK, result.sent[0])


def test_a_research_exit_has_no_strategy_strength() -> None:
    w = holding()
    w.reports.reports["AAPL"] = report(verdict=ReportVerdict.AVOID)
    w.cycle.run(w.bot(Autonomy.L2))
    r = w.journal.records[-1]
    assert (r.reason, r.strength) == ("research turned negative", None)


def test_the_strategys_settings_are_kept() -> None:
    w = PaperWorld()
    closes = [100.0 + i for i in range(230)] + [326.0, 322.0]
    w.view.series = {STOCK: close_series(closes)}
    w.cycle.run(BotRun("b1", PullbackMeanReversion(entry_rsi=60), Autonomy.L1))
    (r,) = w.journal.records
    assert (r.strategy, r.params["entry_rsi"]) == ("pullback_mr", 60)


@pytest.mark.parametrize("autonomy", [Autonomy.L1, Autonomy.L2])
def test_a_failing_journal_never_changes_a_trade(autonomy: Autonomy) -> None:
    good, bad = PaperWorld(), PaperWorld()
    bad.journal.error = RuntimeError("disk full")
    a = good.cycle.run(good.bot(autonomy, signal()))
    b = bad.cycle.run(bad.bot(autonomy, signal()))
    assert (len(a.sent), len(a.queued), a.checked) == (len(b.sent), len(b.queued), b.checked)
    assert "journal_failed" in bad.events.kinds()
    assert "journal_failed" not in good.events.kinds()


def test_the_default_journal_keeps_nothing() -> None:
    w = holding()
    NoDecisionLog().record(w.journal.records[0])
