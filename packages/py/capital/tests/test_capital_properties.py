"""Property tests (doc 10 §2a): ledger groups sum to zero, balances never go negative, sweeps
never touch unrealized P&L (total swept ≤ the realized high-water mark)."""

from datetime import UTC, datetime
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_capital.book import Approval, CapitalBook
from tradex_capital.ledger import Account, LedgerError, MovementKind
from tradex_capital.sweeps import DrawdownShrink, SweepRules

D = Decimal
AT = datetime(2026, 6, 1, tzinfo=UTC)
OK = Approval("you", reauthenticated=True)

action = st.tuples(
    st.sampled_from(["deposit", "approve", "lock", "withdraw", "trade"]),
    st.integers(-5_000, 5_000),
)


@settings(max_examples=80, deadline=None)
@given(
    lock=st.integers(0, 100),
    ceiling=st.one_of(st.none(), st.integers(1_000, 20_000)),
    hwm=st.booleans(),
    shrink=st.booleans(),
    actions=st.lists(action, max_size=40),
)
def test_ledger_invariants(
    lock: int,
    ceiling: int | None,
    hwm: bool,
    shrink: bool,
    actions: list[tuple[str, int]],
) -> None:
    rules = SweepRules(
        per_trade_lock=D(lock) / 100,
        capital_ceiling=D(ceiling) if ceiling is not None else None,
        high_water_mark=hwm,
        drawdown_shrink=DrawdownShrink(D("0.2"), D(3000)) if shrink else None,
    )
    book = CapitalBook("alpaca", "USD", rules)
    swept_by_lock = D(0)
    realized_peak = D(0)
    gains = D(0)
    for kind, n in actions:
        amount = D(abs(n)) if n else D(1)
        try:
            if kind == "deposit":
                book.deposit(amount, AT)
            elif kind == "approve":
                book.approve_to_trading(amount, AT, OK)
            elif kind == "lock":
                book.lock(amount, AT)
            elif kind == "withdraw":
                book.withdrawal(amount, AT)
            else:
                booking = book.record_trade(D(n), AT)
                swept_by_lock += booking.sweeps.lock
                gains += max(D(n), D(0))
                realized_peak = max(realized_peak, book.cumulative_realized)
        except LedgerError:
            pass  # refused movements must leave the books untouched (checked below)
        bal = book.balances()
        assert bal.trading.amount >= 0
        assert bal.vault.amount >= 0
        assert bal.paid_out.amount >= 0
    for group in book.ledger:
        assert sum((p.amount.amount for p in group.postings), D(0)) == 0
    # profit locks only ever come from realized gains
    assert swept_by_lock <= gains
    if hwm:
        assert swept_by_lock <= realized_peak
    # every account balance equals the sum of its postings
    for account in Account:
        total = sum(
            (p.amount.amount for g in book.ledger for p in g.postings if p.account is account),
            D(0),
        )
        assert book.ledger.balance("alpaca", account, "USD").amount == total
    sweeps = [g for g in book.ledger if g.kind is MovementKind.SWEEP]
    assert all(g.postings[0].account is Account.TRADING for g in sweeps)
