from datetime import UTC, datetime
from decimal import Decimal

import pytest

from tradex_capital.book import Approval, ApprovalRequiredError, CapitalBook
from tradex_capital.ledger import Account, LedgerError, MovementKind
from tradex_capital.sweeps import DrawdownShrink, SweepRules
from tradex_core.money import Money

D = Decimal
AT = datetime(2026, 6, 1, tzinfo=UTC)
OK = Approval("you", reauthenticated=True)


def usd(x: str | int) -> Money:
    return Money(D(x), "USD")


def funded(rules: SweepRules | None = None, amount: int = 10_000) -> CapitalBook:
    b = CapitalBook("alpaca", "usd", rules)
    b.deposit(D(amount), AT)
    b.approve_to_trading(D(amount), AT, OK)
    return b


def test_deposits_land_in_the_vault_until_approved() -> None:
    b = CapitalBook("alpaca", "USD")
    b.deposit(D(1000), AT, "wire")
    assert b.balances().vault == usd(1000)
    assert b.trading_capital == 0
    g = b.approve_to_trading(D(600), AT, OK)
    assert g.approved_by == "you"
    assert g.kind is MovementKind.APPROVE_TO_TRADING
    bal = b.balances()
    assert (bal.trading, bal.vault, bal.paid_out) == (usd(600), usd(400), usd(0))


@pytest.mark.parametrize(
    "approval", [Approval("you", reauthenticated=False), Approval("  ", reauthenticated=True)]
)
def test_raising_trading_capital_needs_a_reauthenticated_approval(approval: Approval) -> None:
    b = CapitalBook("alpaca", "USD")
    b.deposit(D(1000), AT)
    with pytest.raises(ApprovalRequiredError):
        b.approve_to_trading(D(100), AT, approval)
    assert b.trading_capital == 0


def test_cannot_approve_more_than_the_vault_holds() -> None:
    b = CapitalBook("alpaca", "USD")
    b.deposit(D(100), AT)
    with pytest.raises(LedgerError, match="negative"):
        b.approve_to_trading(D(101), AT, OK)


def test_locking_is_always_allowed_without_approval() -> None:
    b = funded()
    b.lock(D(2500), AT, "lower the cap")
    assert b.trading_capital == D(7500)
    assert b.balances().vault == usd(2500)


@pytest.mark.parametrize("amount", [D(0), D(-5), D("NaN")])
def test_amounts_must_be_positive(amount: Decimal) -> None:
    b = funded()
    for call in (
        lambda: b.deposit(amount, AT),
        lambda: b.lock(amount, AT),
        lambda: b.withdrawal(amount, AT),
        lambda: b.approve_to_trading(amount, AT, OK),
    ):
        with pytest.raises(LedgerError, match="positive"):
            call()


def test_withdrawal_from_vault() -> None:
    b = funded()
    b.lock(D(1000), AT)
    r = b.withdrawal(D(400), AT)
    assert not r.alert
    assert r.from_vault == usd(400)
    assert r.from_trading == usd(0)
    assert b.balances().paid_out == usd(400)
    assert b.trading_capital == D(10_000) - D(1000)


def test_withdrawal_bigger_than_vault_lowers_trading_capital_and_alerts() -> None:
    b = funded()
    b.lock(D(100), AT)
    r = b.withdrawal(D(600), AT)
    assert r.alert
    assert (r.from_vault, r.from_trading) == (usd(100), usd(500))
    assert b.trading_capital == D(9400)
    assert b.balances().vault == usd(0)
    r2 = b.withdrawal(D(400), AT)  # empty vault: all from trading
    assert r2.from_vault == usd(0)
    assert r2.alert


def test_withdrawal_beyond_everything_is_a_reconciliation_error() -> None:
    b = funded(amount=100)
    with pytest.raises(LedgerError, match="negative"):
        b.withdrawal(D(101), AT)


def test_realized_pnl_and_per_trade_lock() -> None:
    b = funded(SweepRules(per_trade_lock=D("0.5")))
    booking = b.record_trade(D(200), AT, "AAPL")
    assert booking.pnl_group is not None
    assert booking.sweeps.lock == D(100)
    assert booking.sweep_group is not None
    assert b.trading_capital == D(10_100)
    assert b.balances().vault == usd(100)
    assert b.cumulative_realized == D(200)


def test_loss_then_recovery_is_not_swept_with_high_water_mark() -> None:
    b = funded(SweepRules(per_trade_lock=D("0.5")))
    b.record_trade(D(100), AT)  # +100, locks 50
    b.record_trade(D(-80), AT)  # cumulative 20
    rec = b.record_trade(D(70), AT)  # cumulative 90 < peak 100: nothing new
    assert rec.sweeps.total == 0
    assert rec.sweep_group is None
    new = b.record_trade(D(30), AT)  # cumulative 120: 20 above the peak
    assert new.sweeps.lock == D(10)


def test_zero_pnl_books_nothing() -> None:
    b = funded()
    booking = b.record_trade(D(0), AT)
    assert booking.pnl_group is None
    assert booking.sweep_group is None


def test_ceiling_and_shrink_through_the_book() -> None:
    b = funded(SweepRules(capital_ceiling=D(10_000)))
    b.record_trade(D(500), AT)
    assert b.trading_capital == D(10_000)
    assert b.balances().vault == usd(500)
    s = funded(SweepRules(drawdown_shrink=DrawdownShrink(D("0.15"), D(8000))))
    s.record_trade(D(-1600), AT)  # 8400 = 16% down from 10k
    assert s.trading_capital == D(8000)


def test_bad_pnl_and_loss_beyond_capital() -> None:
    b = funded(amount=100)
    with pytest.raises(LedgerError, match="finite"):
        b.record_trade(D("NaN"), AT)
    with pytest.raises(LedgerError, match="negative"):
        b.record_trade(D(-101), AT)


def test_every_movement_is_labelled_in_the_ledger() -> None:
    b = CapitalBook("alpaca", "usd", SweepRules(per_trade_lock=D("0.5")))
    b.deposit(D(1000), AT, "wire")
    b.approve_to_trading(D(1000), AT, OK)
    b.lock(D(100), AT, "lower the cap")
    withdrawn = b.withdrawal(D(50), AT, "rent")
    b.record_trade(D(20), AT, "AAPL")
    assert [(g.kind, g.memo) for g in b.ledger] == [
        (MovementKind.DEPOSIT, "wire"),
        (MovementKind.APPROVE_TO_TRADING, ""),
        (MovementKind.LOCK, "lower the cap"),
        (MovementKind.WITHDRAWAL, "rent"),
        (MovementKind.REALIZED_PNL, "AAPL"),
        (MovementKind.SWEEP, "lock 10.00, ceiling 0, shrink 0"),
    ]
    assert withdrawn.group.kind is MovementKind.WITHDRAWAL


def test_movements_without_a_memo_have_an_empty_one() -> None:
    b = funded()
    b.lock(D(100), AT)
    b.withdrawal(D(50), AT)
    b.record_trade(D(20), AT)
    assert {g.memo for g in b.ledger} == {""}


def test_cent_sized_movements_are_booked() -> None:
    b = funded(SweepRules(per_trade_lock=D("0.5")))
    b.lock(D("0.50"), AT)
    r = b.withdrawal(D("0.75"), AT)  # 0.50 from the vault, 0.25 from trading
    assert (r.from_vault, r.from_trading) == (usd("0.50"), usd("0.25"))
    assert b.record_trade(D(1), AT).sweep_group is not None
    assert b.balances().vault == usd("0.50")


def test_withdrawals_only_touch_the_accounts_they_use() -> None:
    b = funded()
    b.lock(D(100), AT)
    vault_only = b.withdrawal(D(100), AT).group
    trading_only = b.withdrawal(D(100), AT).group
    assert [p.account for p in vault_only.postings] == [Account.PAID_OUT, Account.VAULT]
    assert [p.account for p in trading_only.postings] == [Account.PAID_OUT, Account.TRADING]


def test_errors_name_the_problem() -> None:
    b = funded()
    for call, message in (
        (lambda: b.deposit(D(0), AT), "deposit must be a positive amount"),
        (lambda: b.lock(D(0), AT), "amount must be a positive amount"),
        (lambda: b.approve_to_trading(D(0), AT, OK), "amount must be a positive amount"),
        (lambda: b.withdrawal(D(0), AT), "withdrawal must be a positive amount"),
        (lambda: b.record_trade(D("NaN"), AT), "pnl must be finite"),
    ):
        with pytest.raises(LedgerError) as err:
            call()
        assert str(err.value) == message
    with pytest.raises(ApprovalRequiredError, match=r"^re-authenticated approval required$"):
        b.approve_to_trading(D(1), AT, Approval("", reauthenticated=True))
