from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from tradex_capital.book import Approval, CapitalBook
from tradex_execution.broker import BrokerUnavailableError
from tradex_execution.reconcile import Reconciler, compare_positions
from tradex_execution.testing import T0, Rig, make_rig

D = Decimal


def make(rig: Rig, book: CapitalBook | None = None) -> Reconciler:
    return Reconciler(
        rig.oms,
        rig.broker,
        rig.gate,
        rig.clock,
        rig.events,
        book=book,
        lot_steps={"AAPL": D(1), "BTC/USD": D("0.0001")},
    )


def test_matching_books_set_a_baseline_then_stay_quiet(rig: Rig) -> None:
    rec = make(rig)
    first = rec.run()
    assert first.notes == ("cash baseline set",)
    rig.oms.submit(rig.entry())
    rig.broker.set_price("AAPL", D(100))
    rig.oms.sync()
    report = rec.run()
    assert not report.halted
    assert report.mismatches == ()
    assert report.cash_difference == 0
    assert rig.gate.halts == []


def test_position_mismatch_halts_entries(rig: Rig) -> None:
    rig.broker.force_position("AAPL", D(3))  # a manual trade outside Tradex
    report = make(rig).run()
    assert report.halted
    assert report.mismatches[0].broker == D(3)
    assert rig.gate.halts == ["AAPL: ours 0, broker 3"]
    assert "reconciliation_mismatch" in rig.events.kinds()


def test_small_drift_is_logged_and_deposits_go_to_the_vault(rig: Rig) -> None:
    book = CapitalBook("sim", "USD")
    book.deposit(D(1000), T0)
    rec = make(rig, book)
    rec.run()
    rig.broker.deposit(D("0.40"))
    assert rec.run().notes == ("cash drift 0.40 within tolerance",)
    rig.broker.deposit(D(500))
    report = rec.run()
    assert report.transfer == D("500.40")
    assert book.balances().vault.amount == D("1500.40")
    assert ("external_transfer", {"kind": "deposit", "amount": "500.40"}) in rig.events.events
    assert rec.run().transfer is None  # new baseline
    rig.broker.deposit(D(-100))  # covered by the vault: no alert
    assert rec.run().transfer == D(-100)
    assert "withdrawal_lowered_capital" not in rig.events.kinds()


def test_withdrawal_bigger_than_the_vault_lowers_capital_and_alerts(rig: Rig) -> None:
    book = CapitalBook("sim", "USD")
    book.deposit(D(1000), T0)
    book.approve_to_trading(D(800), T0, approval=_approval())
    rec = make(rig, book)
    rec.run()
    rig.broker.deposit(D(-500))
    report = rec.run()
    assert not report.halted
    assert book.trading_capital == D(500)
    assert "withdrawal_lowered_capital" in rig.events.kinds()


def test_withdrawal_bigger_than_everything_halts(rig: Rig) -> None:
    book = CapitalBook("sim", "USD")
    book.deposit(D(10), T0)  # our books hold less than the broker
    rec = make(rig, book)
    rec.run()
    rig.broker.deposit(D(-50))
    report = rec.run()
    assert report.halted
    assert rig.gate.halts[0].startswith("capital ledger refused the withdrawal")


def test_first_run_books_the_broker_cash_to_the_vault_once(rig: Rig) -> None:
    book = CapitalBook("sim", "USD")
    report = make(rig, book).run()
    assert book.balances().vault.amount == D(100_000)
    assert book.trading_capital == 0  # you decide how much the bots may use
    assert report.notes == ("opening balance of 100000 booked", "cash baseline set")
    assert report.transfer is None
    assert [g.memo for g in book.ledger] == ["opening balance"]
    assert ("opening_balance", {"amount": "100000"}) in rig.events.events
    # not an external transfer: the equity history would read it as new money
    assert "external_transfer" not in rig.events.kinds()


def test_opening_balance_is_not_booked_over_existing_trades(rig: Rig) -> None:
    rig.oms.submit(rig.entry())
    rig.broker.set_price("AAPL", D(100))
    rig.oms.sync()
    book = CapitalBook("sim", "USD")
    report = make(rig, book).run()
    assert len(book.ledger) == 0
    detail = "opening balance not booked: the ledger is empty but there are trades"
    assert ("opening_balance_skipped", {"detail": detail}) in rig.events.events
    assert report.notes[0] == detail


def test_opening_balance_is_not_booked_over_unknown_positions(rig: Rig) -> None:
    rig.broker.force_position("AAPL", D(3))
    book = CapitalBook("sim", "USD")
    report = make(rig, book).run()
    assert report.halted
    assert len(book.ledger) == 0


def test_an_empty_account_has_no_opening_balance(rig: Rig) -> None:
    rig.broker.deposit(D(-100_000))
    book = CapitalBook("sim", "USD")
    assert make(rig, book).run().notes == ("cash baseline set",)
    assert len(book.ledger) == 0


@given(
    cash=st.decimals(min_value="0.01", max_value=10_000_000, places=2),
    restarts=st.integers(min_value=1, max_value=5),
)
def test_restarts_never_book_the_opening_balance_twice(cash: Decimal, restarts: int) -> None:
    rig = make_rig(cash)
    book = CapitalBook("sim", "USD")
    for _ in range(restarts):
        make(rig, book).run()  # a new reconciler has no baseline, like after a restart
    balances = book.balances()
    assert balances.vault.amount + balances.trading.amount == cash
    assert len(book.ledger) == 1


def test_without_a_book_transfers_are_only_reported(rig: Rig) -> None:
    rec = make(rig)
    rec.run()
    rig.broker.deposit(D(-50))
    assert rec.run().transfer == D(-50)


def test_unreadable_broker_halts(rig: Rig) -> None:
    rig.broker.fail_next.append(BrokerUnavailableError("down"))
    report = make(rig).run()
    assert report.halted
    assert rig.gate.errors == 1
    assert rig.gate.halts == ["broker unreadable: down"]


def _approval() -> Approval:
    return Approval("me", reauthenticated=True)


qty = st.decimals(min_value=0, max_value=100, places=4)


@given(
    st.dictionaries(st.sampled_from(["A", "B", "C"]), qty),
    st.dictionaries(st.sampled_from(["A", "B", "C"]), qty),
)
def test_any_difference_above_the_lot_step_is_reported(
    ours: dict[str, Decimal], theirs: dict[str, Decimal]
) -> None:
    steps = {"A": D("0.0001"), "B": D(1)}
    found = {m.symbol for m in compare_positions(ours, theirs, steps)}
    for s in ("A", "B", "C"):
        gap = abs(ours.get(s, D(0)) - theirs.get(s, D(0)))
        assert (s in found) == (gap > steps.get(s, D(0)))
