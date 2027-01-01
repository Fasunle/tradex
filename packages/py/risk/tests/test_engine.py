from dataclasses import replace
from decimal import Decimal

import pytest

from tradex_core.market import AssetClass
from tradex_risk.breakers import Breakers, BreakerStatus
from tradex_risk.engine import Exposure, RiskEngine, exposure_of
from tradex_risk.limits import PRESETS, RiskLevel
from tradex_risk.model import (
    Decision,
    LlmVerdict,
    MarketInfo,
    Portfolio,
    Proposal,
    Reservation,
)
from tradex_risk.testing import (
    bot,
    crypto,
    entry,
    exit_,
    holding,
    market,
    portfolio,
    ref,
)

D = Decimal
P = PRESETS[RiskLevel.MODERATE]
ENGINE = RiskEngine(P)
CLEAR = BreakerStatus(True, D(1), (), "ok")


def decide(
    proposal: Proposal | None = None,
    pf: Portfolio | None = None,
    m: MarketInfo | None = None,
    *,
    b: object = "default",
    status: BreakerStatus = CLEAR,
    exposure: Exposure | None = None,
    engine: RiskEngine = ENGINE,
    **kw: bool,
) -> Decision:
    return engine.evaluate(
        proposal or entry(),
        pf or portfolio(),
        m or market(),
        bot() if b == "default" else b,  # type: ignore[arg-type]
        status,
        exposure=exposure,
        **kw,
    )


def failed(d: Decision) -> set[str]:
    return {c.name for c in d.failed}


# -- sizing: each of the limits can bind ------------------------------------------------------
def test_default_entry_is_bound_by_single_position_cap() -> None:
    d = decide()
    assert d.approved
    assert d.quantity == D(150)  # 15% of 100k at 100
    assert d.binding_limit == "position"
    assert d.stop == D(95)
    assert d.limits["risk_per_trade"] == D(200)  # 1% of 100k / (100 - 95)
    assert all(c.passed for c in d.checks)


def test_risk_per_trade_binds_with_a_wide_stop() -> None:
    d = decide(entry(stop="90"))
    assert (d.quantity, d.binding_limit) == (D(100), "risk_per_trade")


def test_bot_risk_per_trade_can_only_tighten() -> None:
    assert decide(entry(stop="90"), b=bot(risk_per_trade="0.005")).quantity == D(50)
    assert decide(entry(stop="90"), b=bot(risk_per_trade="0.05")).quantity == D(100)


def test_volatility_target_binds_for_volatile_assets() -> None:
    d = decide(m=market(vol=0.5))
    # budget 12% / sqrt(12) = 3.4641%; notional = 100k * 0.034641 / 0.5 = 6928.2
    assert d.binding_limit == "volatility"
    assert d.quantity == D(69)


def test_zero_volatility_falls_back_to_gross_cap() -> None:
    d = decide(m=market(vol=0.0))
    assert d.limits["volatility"] == D(1000)


def test_crypto_allocation_cap() -> None:
    r = crypto()
    d = decide(entry(r), m=market(r))
    assert (d.quantity, d.binding_limit) == (D(100), "asset_class")  # 10% crypto cap


def test_crypto_allocation_counts_existing_crypto() -> None:
    r = crypto()
    pf = portfolio(holdings=(holding(crypto("ETH/USD"), value="6000"),))
    assert decide(entry(r), pf, market(r)).quantity == D(40)


def test_cluster_cap() -> None:
    held = replace(holding(ref("MSFT"), value="30000"), cluster="tech")
    d = decide(entry(cluster="tech"), portfolio(holdings=(held,)))
    assert (d.quantity, d.binding_limit) == (D(50), "cluster")


def test_gross_exposure_cap() -> None:
    held = tuple(holding(ref(f"S{i}"), value="19000") for i in range(5))
    pf = portfolio("100000", capital="200000", holdings=held)
    d = decide(pf=pf, b=bot(allocation="200000"))
    assert d.quantity == D(50)
    assert d.limits["gross"] == D(50)  # equities have no class cap beyond gross exposure
    assert d.limits["capital_cap"] == D(1050)


def test_capital_cap_counts_holdings_and_reservations() -> None:
    pf = portfolio("150000", capital="100000", cash="150000")
    exp = Exposure(total=D(99000), reserved_cash=D(0))
    d = decide(pf=pf, exposure=exp)
    assert d.limits["capital_cap"] == D(10)
    assert d.quantity == D(10)


def test_bot_allocation_cap() -> None:
    d = decide(b=bot(allocation="3000"))
    assert (d.quantity, d.binding_limit) == (D(30), "bot_allocation")


def test_open_position_limits() -> None:
    pf = portfolio(holdings=(holding(ref("MSFT")),))
    d = decide(pf=pf, b=bot(max_positions=1))
    assert not d.approved
    assert d.binding_limit == "open_positions"
    assert failed(d) == {"venue_minimum"}
    # adding to a position already held doesn't open a new one
    pf2 = portfolio(holdings=(holding(ref()),))
    assert decide(pf=pf2, b=bot(max_positions=1)).approved
    full = tuple(holding(ref(f"S{i}"), bot_id=f"x{i}", value="10") for i in range(12))
    assert not decide(pf=portfolio(holdings=full)).approved  # profile max 12 positions


def test_liquidity_cap() -> None:
    d = decide(m=market(adv="500000"))
    assert (d.quantity, d.binding_limit) == (D(50), "liquidity")


def test_cash_cap_and_reserved_cash() -> None:
    d = decide(pf=portfolio(cash="2000"))
    assert (d.quantity, d.binding_limit) == (D(20), "cash")
    d = decide(pf=portfolio(cash="2000"), exposure=Exposure(reserved_cash=D(1500)))
    assert d.quantity == D(5)


@pytest.mark.parametrize(
    ("proposal", "qty"),
    [
        (entry(strength="0.5"), D(75)),
        (entry(llm_verdict=LlmVerdict.DOWNSIZE), D(75)),
        (entry(regime="0.5"), D(75)),
        (entry(strength="0.5", llm_verdict=LlmVerdict.DOWNSIZE), D(37)),
    ],
)
def test_conviction_only_reduces(proposal: Proposal, qty: Decimal) -> None:
    assert decide(proposal).quantity == qty


def test_llm_veto_rejects() -> None:
    d = decide(entry(llm_verdict=LlmVerdict.VETO))
    assert not d.approved
    assert d.quantity == 0
    assert "venue_minimum" in failed(d)


def test_drawdown_cut_halves_size() -> None:
    status = BreakerStatus(True, D("0.5"), (), "cut")
    assert decide(status=status).quantity == D(75)


def test_quantity_rounds_down_to_lot_step() -> None:
    d = decide(entry(stop="93"), m=market(lot="0.001"))
    assert d.quantity == D("142.857")  # 1000 / 7 = 142.857142...


def test_venue_minimums() -> None:
    d = decide(m=market(min_qty="200"))
    assert not d.approved
    assert "min quantity" in d.reason
    d = decide(m=market(min_notional="20000"))
    assert not d.approved
    assert "below 20000" in d.reason
    assert decide(m=market(min_qty="100", min_notional="100")).approved


def test_risk_capital_ignores_money_above_trading_capital() -> None:
    d = decide(pf=portfolio("200000", capital="100000"))
    assert d.quantity == D(150)  # 15% of 100k, not of 200k


# -- pre-trade checks ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("kwargs", "name"),
    [
        ({"entries_enabled": False}, "entries_enabled"),
        ({"b": None}, "bot_known"),
        ({"b": bot(paused=True)}, "bot_active"),
        ({"b": bot(classes=frozenset({AssetClass.CRYPTO}))}, "bot_market"),
        ({"m": market(known_rules=False)}, "rules_known"),
        ({"m": market(age_seconds=3 * 24 * 3600)}, "data_fresh"),
        ({"m": market(age_seconds=-60)}, "data_fresh"),
        ({"m": market(price="110")}, "price_band"),
        ({"proposal": entry(stop=None)}, "stop_valid"),
        ({"proposal": entry(stop="101")}, "stop_valid"),
        ({"proposal": entry(stop="99.999")}, "stop_valid"),  # rounds up to the entry
        ({"pf": portfolio(orders_today=20)}, "daily_orders"),
        ({"exposure": Exposure(reserved_orders=20)}, "daily_orders"),
        ({"pf": portfolio(open_orders=frozenset({ref()}))}, "no_duplicate"),
        ({"exposure": Exposure(reserved_refs=frozenset({ref()}))}, "no_duplicate"),
        ({"pf": portfolio(cash="0")}, "cash"),
        ({"status": BreakerStatus(False, D(1), (), "daily")}, "breakers"),
        ({"m": market(vol=None)}, "volatility_known"),
        ({"m": market(adv=None)}, "liquidity_known"),
    ],
)
def test_each_check_fails_closed(kwargs: dict[str, object], name: str) -> None:
    d = decide(**kwargs)  # type: ignore[arg-type]
    assert not d.approved
    assert d.quantity == 0
    assert d.stop is None
    assert name in failed(d)


def test_exclusions_min_price_and_asset_classes() -> None:
    eng = RiskEngine(replace(P, exclusions=frozenset({"AAPL"})))
    assert "not_excluded" in failed(decide(engine=eng))
    eng = RiskEngine(replace(P, min_price=D(5)))
    cheap = entry(price="4", stop="3")
    assert "min_price" in failed(decide(cheap, m=market(price="4"), engine=eng))
    eng = RiskEngine(replace(P, allowed_asset_classes=frozenset({AssetClass.EQUITY})))
    r = crypto()
    assert "asset_class_allowed" in failed(decide(entry(r), m=market(r), engine=eng))


def test_kill_flag_is_passed_through_on_rejected_entries() -> None:
    status = BreakerStatus(False, D(1), (), "kill", kill_triggered=True)
    assert decide(status=status).kill_triggered


def test_every_check_is_logged_with_detail() -> None:
    d = decide()
    names = [c.name for c in d.checks]
    assert len(names) == len(set(names))
    assert {"rules_known", "data_fresh", "price_band", "breakers", "venue_minimum"} <= set(names)
    assert all(c.detail for c in d.checks)


# -- exits are always allowed ----------------------------------------------------------------
def test_exit_closes_the_whole_position_by_default() -> None:
    pf = portfolio(holdings=(holding(qty="10"),))
    d = decide(exit_(), pf)
    assert d.approved
    assert d.quantity == D(10)


def test_exit_is_capped_at_held_quantity_and_partial_exits_work() -> None:
    pf = portfolio(holdings=(holding(qty="10"),))
    assert decide(exit_(qty="4"), pf).quantity == D(4)
    assert decide(exit_(qty="40"), pf).quantity == D(10)  # never sells into a short


def test_exit_only_counts_the_bots_own_position() -> None:
    pf = portfolio(holdings=(holding(bot_id="other", qty="10"),))
    d = decide(exit_(), pf)
    assert not d.approved
    assert d.quantity == 0
    assert failed(d) == {"position_held"}


def test_exits_pass_even_when_killed_halted_and_flag_off() -> None:
    pf = portfolio("50000", peak="100000", holdings=(holding(qty="10"),))
    b = Breakers()
    status = b.evaluate(pf, P)
    assert status.kill_triggered
    assert not status.allow_entries
    d = decide(
        exit_(),
        pf,
        market(known_rules=False, vol=None, adv=None),
        b=None,
        status=status,
        entries_enabled=False,
    )
    assert d.approved
    assert d.quantity == D(10)
    assert d.kill_triggered


def test_exposure_of_holdings() -> None:
    hs = (
        holding(ref("A"), bot_id="x", value="10"),
        holding(ref("A"), bot_id="y", value="5"),
        holding(crypto(), bot_id="x", value="7"),
    )
    e = exposure_of(hs)
    assert e.total == D(22)
    assert e.by_ref == {ref("A"): D(15), crypto(): D(7)}
    assert e.by_bot == {"x": D(17), "y": D(5)}
    assert e.positions_by_bot == {"x": 2, "y": 1}
    assert e.open_positions == 2
    assert e.by_asset_class == {AssetClass.EQUITY: D(15), AssetClass.CRYPTO: D(7)}


def test_a_remainder_too_small_to_sell_is_exposure_but_not_a_position() -> None:
    """Spec 020: it must not cost a bot a position, nor get it one above its maximum."""
    rest = replace(holding(ref("MSFT"), value="1"), tradable=False)
    e = exposure_of((rest,))
    assert (e.total, e.by_bot, e.by_ref) == (D(1), {"b1": D(1)}, {ref("MSFT"): D(1)})
    assert (e.positions_by_bot, e.open_positions, e.position_refs) == ({}, 0, frozenset())
    assert decide(pf=portfolio(holdings=(rest,)), b=bot(max_positions=1)).approved
    # Buying the same thing again is a new position, not adding to one.
    same = replace(holding(ref(), value="1"), tradable=False)
    full = portfolio(holdings=(same, holding(ref("MSFT"))))
    d = decide(pf=full, b=bot(max_positions=1))
    assert (d.approved, d.binding_limit) == (False, "open_positions")
    assert decide(pf=full, b=bot(max_positions=2)).approved


def test_exposure_counts_reservations_and_distinct_positions() -> None:
    hs = (holding(ref("A"), bot_id="x", value="10"),)
    rs = (
        Reservation("r1", "y", ref("A"), "single:A", D(4), D(1)),  # new position for y
        Reservation("r2", "x", ref("A"), "single:A", D(3), D(1)),  # adds to x's position
        Reservation("r3", "x", crypto(), "crypto", D(5), D(1)),
    )
    e = exposure_of(hs, rs)
    assert e.total == D(22)
    assert e.by_ref[ref("A")] == D(17)
    assert e.positions_by_bot == {"x": 2, "y": 1}
    assert e.open_positions == 2
    assert e.position_refs == {ref("A"), crypto()}
    assert e.reserved_cash == D(12)
    assert e.reserved_refs == {ref("A"), crypto()}
    assert e.reserved_orders == 3
    assert Exposure().by_ref == {}
