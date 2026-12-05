from datetime import UTC, datetime

import pytest

from tradex_capital.ledger import Account, Ledger, LedgerError, MovementKind, Posting
from tradex_core.money import Money

AT = datetime(2026, 6, 1, tzinfo=UTC)


def usd(x: str) -> Money:
    return Money.of(x, "USD")


def test_balanced_group_is_appended_and_balances_derived() -> None:
    led = Ledger()
    g = led.post(
        MovementKind.DEPOSIT,
        "alpaca",
        AT,
        [Posting(Account.EXTERNAL, usd("-100")), Posting(Account.VAULT, usd("100"))],
        memo="wire",
    )
    assert g.seq == 1
    assert len(led) == 1
    assert list(led) == [g]
    assert led.balance("alpaca", Account.VAULT, "usd") == usd("100")
    assert led.balance("alpaca", Account.EXTERNAL, "USD") == usd("-100")
    assert led.balance("other", Account.VAULT, "USD") == usd("0")


@pytest.mark.parametrize(
    ("venue", "at", "postings", "match"),
    [
        ("", AT, [], "venue"),
        ("v", datetime(2026, 1, 1), [], "timezone"),  # noqa: DTZ001
        ("v", AT, [Posting(Account.VAULT, usd("1"))], "two postings"),
        (
            "v",
            AT,
            [Posting(Account.EXTERNAL, usd("-1")), Posting(Account.VAULT, usd("2"))],
            "sum to zero",
        ),
        (
            "v",
            AT,
            [Posting(Account.VAULT, usd("-1")), Posting(Account.TRADING, usd("1"))],
            "negative",
        ),
    ],
)
def test_invalid_groups_are_rejected_atomically(
    venue: str, at: datetime, postings: list[Posting], match: str
) -> None:
    led = Ledger()
    with pytest.raises(LedgerError, match=match):
        led.post(MovementKind.LOCK, venue, at, postings)
    assert len(led) == 0
    assert led.balance("v", Account.TRADING, "USD") == usd("0")


def test_multi_currency_groups_must_balance_per_currency() -> None:
    led = Ledger()
    with pytest.raises(LedgerError, match="sum to zero"):
        led.post(
            MovementKind.DEPOSIT,
            "v",
            AT,
            [Posting(Account.EXTERNAL, usd("-1")), Posting(Account.VAULT, Money.of("1", "USDT"))],
        )


def test_iteration_is_a_snapshot() -> None:
    led = Ledger()
    it = iter(led)
    led.post(
        MovementKind.DEPOSIT,
        "v",
        AT,
        [Posting(Account.EXTERNAL, usd("-1")), Posting(Account.VAULT, usd("1"))],
    )
    assert list(it) == []
