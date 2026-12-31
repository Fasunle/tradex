"""Bot and strategy scores (spec 017): the four parts, the suggestions and their invariants."""

from dataclasses import replace
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradex_api.drift import Status
from tradex_api.scoring import (
    Advice,
    BotFacts,
    Rating,
    Record,
    advise,
    rate_strategy,
    score,
)

D = Decimal
GOOD = [0.01, -0.002] * 20  # 40 days, steady profit, tiny falls
BAD = [-0.01, 0.002] * 20


def record(returns: list[float] = GOOD, trades: int = 40, pf: float | None = 2.5) -> Record:
    return Record(returns=returns, periods_per_year=365, trades=trades, profit_factor=pf)


def facts(**over: object) -> BotFacts:
    base = BotFacts(record=record(), health=Status.GREEN, allocation=D(100), days_since_raise=None)
    return replace(base, **over)  # type: ignore[arg-type]


def test_a_steady_profit_scores_full_marks_except_for_its_drawdown() -> None:
    s = score(record())
    assert s is not None
    assert (s.risk_return, s.trade_quality, s.reliability) == (40, 20, 20)
    assert s.drawdown == pytest.approx(20 * (1 - 0.002 / 0.15))
    assert s.total == round(80 + s.drawdown)


def test_a_loser_scores_only_for_a_small_drawdown() -> None:
    s = score(record(BAD, pf=0.4))
    assert s is not None
    assert (s.risk_return, s.trade_quality, s.reliability) == (0, 0, 0)
    assert s.total < 20


def test_the_same_profit_with_more_risk_scores_lower() -> None:
    wild = [0.084, -0.07] * 20  # a higher average day than GOOD, but far wilder
    calm, risky = score(record()), score(record(wild))
    assert calm is not None
    assert risky is not None
    assert risky.total < calm.total


def test_parts_are_linear_between_their_ends() -> None:
    s = score(record(pf=1.25))
    assert s is not None
    assert s.trade_quality == pytest.approx(5)


def test_no_losing_trade_counts_as_full_quality_only_with_a_profit() -> None:
    won, lost = score(record(pf=None)), score(record(BAD, pf=None))
    assert won is not None
    assert lost is not None
    assert (won.trade_quality, lost.trade_quality) == (20, 0)


def test_returns_without_variance_earn_nothing_for_risk_or_reliability() -> None:
    s = score(record([0.0] * 30))
    assert s is not None
    assert (s.risk_return, s.reliability) == (0, 0)


@pytest.mark.parametrize(("days", "trades"), [(19, 40), (40, 9), (0, 0)])
def test_no_score_without_enough_days_and_trades(days: int, trades: int) -> None:
    assert score(record([0.01, -0.002] * 20 + [0.0])) is not None
    assert score(record(([0.01, -0.002] * 20)[:days], trades)) is None


def test_exactly_enough_evidence_gets_a_score() -> None:
    assert score(record(GOOD[:20], 10)) is not None


def test_too_early_says_what_is_missing() -> None:
    a = advise(facts(record=record(GOOD[:5], 2)))
    assert (a.advice, a.suggested_allocation) == (Advice.TOO_EARLY, None)
    assert "15 more days" in a.reason
    assert "8 more closed trades" in a.reason
    a = advise(facts(record=record(GOOD, 9)))
    assert "days" not in a.reason
    assert "1 more closed trade" in a.reason


def test_a_proven_bot_can_take_half_more_rounded_down() -> None:
    a = advise(facts(allocation=D("100.01")))
    assert (a.advice, a.suggested_allocation) == (Advice.RAISE, D("150.01"))


@pytest.mark.parametrize(
    ("over", "missing"),
    [
        ({"record": record(GOOD[:26])}, "2 more days"),
        ({"record": record(trades=29)}, "1 more closed trade"),
        ({"health": Status.YELLOW}, "drifting"),
        ({"health": Status.UNKNOWN}, "no walk-forward"),
        ({"days_since_raise": 27}, "raised 27 days ago"),
        ({"record": record([0.0215, -0.0185] * 20, pf=1.3)}, "score of 70"),
        ({"allocation": D(0)}, "no funds"),
    ],
)
def test_keep_says_what_is_missing_for_more(over: dict[str, object], missing: str) -> None:
    a = advise(facts(**over))
    assert (a.advice, a.suggested_allocation) == (Advice.KEEP, None)
    assert missing in a.reason


def test_the_wait_after_a_raise_ends_at_28_days() -> None:
    assert advise(facts(days_since_raise=28)).advice is Advice.RAISE


def test_a_losing_bot_is_reduced_then_closed_once_the_evidence_is_in() -> None:
    early = advise(facts(record=record(BAD[:22], 12, 0.4)))
    assert (early.advice, early.suggested_allocation) == (Advice.REDUCE, D(50))
    proven = advise(facts(record=record(BAD, 30, 0.4)))
    assert (proven.advice, proven.suggested_allocation) == (Advice.CLOSE, D(0))


def test_a_profitable_bot_with_a_low_score_is_reduced() -> None:
    thin = [0.05, -0.0475] * 20  # up a little, with big swings
    a = advise(facts(record=record(thin, pf=1.01)))
    assert a.advice is Advice.REDUCE
    assert "score" in a.reason


def test_broken_health_closes_a_loser_and_reduces_a_winner() -> None:
    # Even with too few trades for a score: health has its own evidence.
    assert advise(facts(record=record(BAD, 2), health=Status.RED)).advice is Advice.CLOSE
    assert advise(facts(health=Status.RED)).advice is Advice.REDUCE


def test_strategy_rating_uses_the_lower_score() -> None:
    good, bad = record(), record(BAD, pf=0.4)
    assert rate_strategy(good, None).rating is Rating.GOOD
    assert rate_strategy(None, good).rating is Rating.GOOD
    assert rate_strategy(good, good).rating is Rating.GOOD
    r = rate_strategy(good, bad)
    assert r.rating is Rating.POOR
    assert r.backtest is not None
    assert r.live is not None
    assert r.score == r.live.total
    fair = rate_strategy(record([0.0215, -0.0185] * 20, pf=1.3), None)
    assert fair.rating is Rating.FAIR


def test_an_untested_strategy_is_unrated() -> None:
    r = rate_strategy(None, record(GOOD[:3], 1))
    assert (r.rating, r.score, r.backtest, r.live) == (Rating.UNRATED, None, None, None)


returns = st.lists(st.floats(-0.3, 0.3), max_size=60)
records = st.builds(
    Record,
    returns=returns,
    periods_per_year=st.sampled_from([252, 365]),
    trades=st.integers(0, 80),
    profit_factor=st.none() | st.floats(0, 10),
)


@given(records)
def test_scores_stay_in_range(r: Record) -> None:
    s = score(r)
    if s is not None:
        assert 0 <= s.total <= 100


@given(
    records,
    st.sampled_from(list(Status)),
    st.decimals(0, 10_000, places=2),
    st.none() | st.integers(0, 60),
)
def test_more_money_needs_a_profit_and_the_evidence(
    r: Record, health: Status, allocation: Decimal, raised: int | None
) -> None:
    a = advise(BotFacts(r, health, allocation, raised))
    if a.advice is Advice.RAISE:
        assert r.total_return > 0
        assert len(r.returns) >= 28
        assert r.trades >= 30
        assert health is Status.GREEN
        assert raised is None or raised >= 28
        assert a.suggested_allocation is not None
        assert allocation <= a.suggested_allocation <= allocation * D("1.5")
    elif a.suggested_allocation is not None:
        assert a.suggested_allocation <= allocation
