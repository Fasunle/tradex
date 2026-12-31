"""Property tests (doc 10 §2a): no proposal sequence breaks a cap; exposure ≤ trading capital."""

from decimal import ROUND_FLOOR, Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_core.settings import TradingMode
from tradex_risk.bots import BotBook, BotConfigError
from tradex_risk.engine import RiskEngine
from tradex_risk.gate import RiskGate
from tradex_risk.limits import HARD_CAPS, PRESETS, RiskLevel
from tradex_risk.model import Holding, LlmVerdict, Proposal
from tradex_risk.testing import book, bot, crypto, entry, market, portfolio, ref

D = Decimal
SYMBOLS = [ref("A"), ref("B"), ref("C"), crypto("BTC/USD"), crypto("ETH/USD")]

proposal_st = st.tuples(
    st.integers(0, len(SYMBOLS) - 1),  # symbol
    st.integers(0, 2),  # bot
    st.integers(1, 500),  # price
    st.integers(1, 99),  # stop distance %
    st.integers(0, 100),  # strength %
    st.sampled_from(list(LlmVerdict)),
    st.floats(0.01, 2.0),  # volatility
    st.sampled_from(["tech", None]),
    st.booleans(),  # fill (commit) or cancel (release)
)


@settings(max_examples=60, deadline=None)
@given(
    level=st.sampled_from(list(RiskLevel)),
    equity=st.integers(1_000, 1_000_000),
    capital_pct=st.integers(10, 150),
    steps=st.lists(proposal_st, min_size=1, max_size=25),
)
def test_no_sequence_breaks_a_cap(
    level: RiskLevel,
    equity: int,
    capital_pct: int,
    steps: list[tuple],  # type: ignore[type-arg]
) -> None:
    profile = PRESETS[level]
    capital = D(equity * capital_pct // 100)
    share = (capital / 3).quantize(D("0.01"), rounding=ROUND_FLOOR)
    bots = [bot(f"b{i}", allocation=str(share)) for i in range(3)]
    g = RiskGate(RiskEngine(profile), book(*bots, capital=str(capital)), mode=TradingMode.PAPER)
    holdings: list[Holding] = []
    cash = D(equity)
    for sym_i, bot_i, price_i, dist, strength, verdict, vol, cluster, fill in steps:
        r = SYMBOLS[sym_i]
        price = D(price_i)
        stop = price * (100 - dist) / 100
        pf = portfolio(str(equity), cash=str(cash), capital=str(capital), holdings=tuple(holdings))
        proposal: Proposal = entry(
            r,
            bot_id=f"b{bot_i}",
            price=str(price),
            stop=str(stop),
            strength=str(D(strength) / 100),
            llm_verdict=verdict,
            cluster=cluster,
        )
        d = g.evaluate_and_reserve(proposal, pf, market(r, price=str(price), vol=vol))
        risk_capital = pf.risk_capital
        notional = d.quantity * price
        # per-order caps
        assert d.quantity >= 0
        if d.approved:
            assert d.stop is not None
            assert d.stop < price
            assert d.quantity * (price - d.stop) <= risk_capital * HARD_CAPS.risk_per_trade
            assert d.quantity * (price - d.stop) <= risk_capital * profile.risk_per_trade
            assert notional <= risk_capital * profile.max_position
            assert notional <= cash
        else:
            assert d.quantity == 0
        if d.approved and d.reservation_id:
            if fill:
                g.commit(d.reservation_id)
                holdings.append(Holding(proposal.bot_id, r, d.quantity, notional, cluster))
                cash -= notional
            else:
                g.release(d.reservation_id)
        # portfolio-wide invariants after every step (holdings + open reservations)
        total = sum((h.market_value for h in holdings), D(0))
        total += sum((x.notional for x in g.reservations()), D(0))
        assert total <= capital  # exposure never exceeds trading capital
        assert total <= risk_capital * profile.max_gross
        crypto_total = sum(
            (h.market_value for h in holdings if h.ref.asset_class.value == "crypto"), D(0)
        )
        assert crypto_total <= D(equity).min(capital) * profile.max_crypto
        for b in bots:
            used = sum((h.market_value for h in holdings if h.bot_id == b.id), D(0))
            assert used <= b.allocation
        assert cash >= 0


_bot_ops = st.lists(
    st.tuples(
        st.sampled_from(["add", "remove"]),
        st.sampled_from(["a", "b", "c", "d"]),
        st.integers(min_value=0, max_value=600),
    ),
    max_size=40,
)


@given(ops=_bot_ops)
@settings(max_examples=200, deadline=None)
def test_bot_book_allocated_is_the_remaining_bots_and_fits_capital(
    ops: list[tuple[str, str, int]],
) -> None:
    """Spec 013: any sequence of creates and deletes keeps allocated = sum of the bots that
    remain, and never above trading capital (deleting only ever frees allocation)."""
    capital = Decimal(1000)
    b = BotBook(capital)
    for op, name, amount in ops:
        before = b.allocated
        try:
            if op == "add":
                b.upsert(bot(name, allocation=str(amount)))
            else:
                b.remove(name)
                assert b.allocated <= before
        except BotConfigError:
            assert b.allocated == before  # a refused change changes nothing
        assert b.allocated == sum((x.allocation for x in b), Decimal(0))
        assert b.allocated <= capital
