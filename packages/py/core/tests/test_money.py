"""Tests for the money-path value types (doc 10 §2a invariants)."""

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradex_core.money import (
    CurrencyMismatchError,
    Money,
    PositionSide,
    Quantity,
    round_down_to_step,
    round_limit_price,
    round_quantity,
    round_stop_price,
    round_up_to_step,
)

# Finite decimals in a realistic trading range, no NaN/inf.
amounts = st.decimals(
    min_value=Decimal("-1e12"),
    max_value=Decimal("1e12"),
    allow_nan=False,
    allow_infinity=False,
    places=8,
)
positive = st.decimals(
    min_value=Decimal("0.00000001"),
    max_value=Decimal("1e9"),
    allow_nan=False,
    allow_infinity=False,
    places=8,
)
steps = st.sampled_from(
    [
        Decimal("1"),
        Decimal("0.1"),
        Decimal("0.01"),
        Decimal("0.05"),
        Decimal("0.0001"),
        Decimal("0.00000001"),
        Decimal("25"),
    ]
)
currencies = st.sampled_from(["USD", "NGN", "EUR", "USDT", "BTC"])


# ------------------------------------------------------------------ Money construction


class TestMoneyConstruction:
    def test_builds_from_decimal_and_normalizes_currency_case(self) -> None:
        m = Money(Decimal("10.50"), "usd")
        assert m.amount == Decimal("10.50")
        assert m.currency == "USD"

    def test_accepts_int(self) -> None:
        # Runtime accepts int for convenience; the annotation stays Decimal to steer callers.
        assert Money(5, "USD").amount == Decimal(5)  # type: ignore[arg-type]

    def test_accepts_numeric_string(self) -> None:
        assert Money.of("19.99", "USD").amount == Decimal("19.99")

    @pytest.mark.parametrize("bad", [0.1, 1.0, float("nan")])
    def test_rejects_floats(self, bad: float) -> None:
        with pytest.raises(TypeError, match="float"):
            Money(bad, "USD")  # type: ignore[arg-type]

    def test_rejects_bool(self) -> None:
        with pytest.raises(TypeError):
            Money(True, "USD")  # type: ignore[arg-type]

    @pytest.mark.parametrize("bad", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")])
    def test_rejects_non_finite(self, bad: Decimal) -> None:
        with pytest.raises(ValueError, match="finite"):
            Money(bad, "USD")

    @pytest.mark.parametrize("bad", ["", "US", "U$D", "TOOLONGCODE1", "12"])
    def test_rejects_invalid_currency(self, bad: str) -> None:
        with pytest.raises(ValueError, match="currency"):
            Money(Decimal(1), bad)

    def test_of_rejects_garbage_string(self) -> None:
        with pytest.raises(ValueError, match="not a number"):
            Money.of("abc", "USD")

    def test_zero(self) -> None:
        z = Money.zero("NGN")
        assert z.amount == 0
        assert z.is_zero()
        assert z.currency == "NGN"

    def test_is_immutable(self) -> None:
        m = Money(Decimal(1), "USD")
        with pytest.raises(AttributeError):
            m.amount = Decimal(2)  # type: ignore[misc]

    @given(st.floats(allow_nan=True, allow_infinity=True))
    def test_property_never_built_from_float(self, f: float) -> None:
        with pytest.raises(TypeError):
            Money(f, "USD")  # type: ignore[arg-type]


# ------------------------------------------------------------------ Money arithmetic


class TestMoneyArithmetic:
    def test_add_and_subtract_same_currency(self) -> None:
        a, b = Money(Decimal("10.25"), "USD"), Money(Decimal("0.75"), "USD")
        assert a + b == Money(Decimal("11.00"), "USD")
        assert a - b == Money(Decimal("9.50"), "USD")

    def test_negate_and_abs(self) -> None:
        m = Money(Decimal("-3"), "USD")
        assert -m == Money(Decimal(3), "USD")
        assert abs(m) == Money(Decimal(3), "USD")

    def test_multiply_and_divide_by_decimal_or_int(self) -> None:
        m = Money(Decimal("10"), "USD")
        assert m * Decimal("0.5") == Money(Decimal("5.0"), "USD")
        assert 2 * m == Money(Decimal(20), "USD")
        assert m / 4 == Money(Decimal("2.5"), "USD")

    def test_multiply_by_float_is_rejected(self) -> None:
        with pytest.raises(TypeError):
            Money(Decimal(1), "USD") * 0.5  # type: ignore[operator]

    def test_divide_by_float_is_rejected(self) -> None:
        with pytest.raises(TypeError):
            Money(Decimal(1), "USD") / 0.5  # type: ignore[operator]

    def test_divide_by_zero_raises(self) -> None:
        with pytest.raises(ZeroDivisionError):
            Money(Decimal(1), "USD") / 0

    def test_multiply_money_by_money_is_rejected(self) -> None:
        with pytest.raises(TypeError):
            Money(Decimal(1), "USD") * Money(Decimal(1), "USD")  # type: ignore[operator]

    def test_add_non_money_is_rejected(self) -> None:
        with pytest.raises(TypeError):
            Money(Decimal(1), "USD") + Decimal(1)  # type: ignore[operator]

    def test_subtract_non_money_is_rejected(self) -> None:
        with pytest.raises(TypeError):
            Money(Decimal(1), "USD") - 1  # type: ignore[operator]

    def test_comparisons(self) -> None:
        a, b = Money(Decimal(1), "USD"), Money(Decimal(2), "USD")
        assert a < b
        assert a <= b
        assert b > a
        assert b >= a
        assert a.is_positive()
        assert (-a).is_negative()

    def test_compare_with_non_money_is_rejected(self) -> None:
        with pytest.raises(TypeError):
            _ = Money(Decimal(1), "USD") < 2  # type: ignore[operator]

    def test_equality_with_non_money_is_false(self) -> None:
        assert Money(Decimal(1), "USD") != Decimal(1)

    def test_equal_amounts_with_different_scale_are_equal_and_hash_equal(self) -> None:
        a, b = Money(Decimal("1.0"), "USD"), Money(Decimal("1.00"), "USD")
        assert a == b
        assert hash(a) == hash(b)

    @pytest.mark.parametrize(
        "op",
        [
            lambda a, b: a + b,
            lambda a, b: a - b,
            lambda a, b: a < b,
            lambda a, b: a <= b,
            lambda a, b: a > b,
            lambda a, b: a >= b,
        ],
    )
    def test_cross_currency_operations_raise(self, op: object) -> None:
        with pytest.raises(CurrencyMismatchError):
            op(Money(Decimal(1), "USD"), Money(Decimal(1), "NGN"))  # type: ignore[operator]

    def test_cross_currency_equality_is_false_not_error(self) -> None:
        assert Money(Decimal(1), "USD") != Money(Decimal(1), "NGN")

    def test_quantize(self) -> None:
        assert Money(Decimal("1.239"), "USD").round_down(Decimal("0.01")) == Money(
            Decimal("1.23"), "USD"
        )

    def test_str_and_repr(self) -> None:
        m = Money(Decimal("1.50"), "USD")
        assert str(m) == "1.50 USD"
        assert "USD" in repr(m)

    @given(amounts, amounts, currencies)
    def test_property_add_then_subtract_is_exact(self, a: Decimal, b: Decimal, cur: str) -> None:
        ma, mb = Money(a, cur), Money(b, cur)
        assert (ma + mb) - mb == ma

    @given(amounts, amounts)
    def test_property_cross_currency_add_always_raises(self, a: Decimal, b: Decimal) -> None:
        with pytest.raises(CurrencyMismatchError):
            _ = Money(a, "USD") + Money(b, "USDT")


# ------------------------------------------------------------------ Quantity


class TestQuantity:
    def test_valid(self) -> None:
        assert Quantity(Decimal("0.5")).value == Decimal("0.5")
        assert Quantity.of("2").value == Decimal(2)

    def test_rejects_negative(self) -> None:
        with pytest.raises(ValueError, match="negative"):
            Quantity(Decimal("-1"))

    def test_rejects_float(self) -> None:
        with pytest.raises(TypeError):
            Quantity(0.5)  # type: ignore[arg-type]

    def test_rejects_non_finite(self) -> None:
        with pytest.raises(ValueError, match="finite"):
            Quantity(Decimal("NaN"))

    def test_add_and_compare(self) -> None:
        assert Quantity(Decimal(1)) + Quantity(Decimal(2)) == Quantity(Decimal(3))
        assert Quantity(Decimal(1)) < Quantity(Decimal(2))
        assert Quantity(Decimal(0)).is_zero()

    def test_add_non_quantity_rejected(self) -> None:
        with pytest.raises(TypeError):
            Quantity(Decimal(1)) + 1  # type: ignore[operator]

    def test_compare_non_quantity_rejected(self) -> None:
        with pytest.raises(TypeError):
            _ = Quantity(Decimal(1)) < 1  # type: ignore[operator]

    def test_notional(self) -> None:
        assert Quantity(Decimal("2")).notional(Money(Decimal("10.5"), "USD")) == Money(
            Decimal("21.0"), "USD"
        )

    def test_str(self) -> None:
        assert str(Quantity(Decimal("1.5"))) == "1.5"


# ------------------------------------------------------------------ Rounding (toward less risk)


class TestStepRounding:
    @pytest.mark.parametrize(
        ("value", "step", "down", "up"),
        [
            (Decimal("10.37"), Decimal("0.05"), Decimal("10.35"), Decimal("10.40")),
            (Decimal("10.35"), Decimal("0.05"), Decimal("10.35"), Decimal("10.35")),
            (
                Decimal("0.123456789"),
                Decimal("0.00000001"),
                Decimal("0.12345678"),
                Decimal("0.12345679"),
            ),
            (Decimal("-1.5"), Decimal("1"), Decimal("-2"), Decimal("-1")),
            (Decimal("130"), Decimal("25"), Decimal("125"), Decimal("150")),
        ],
    )
    def test_examples(self, value: Decimal, step: Decimal, down: Decimal, up: Decimal) -> None:
        assert round_down_to_step(value, step) == down
        assert round_up_to_step(value, step) == up

    @pytest.mark.parametrize("step", [Decimal(0), Decimal(-1), Decimal("NaN")])
    def test_invalid_step_value(self, step: Decimal) -> None:
        with pytest.raises(ValueError, match="step"):
            round_down_to_step(Decimal(1), step)

    @pytest.mark.parametrize("step", ["0.01", True, 0.01])
    def test_invalid_step_type(self, step: object) -> None:
        with pytest.raises(TypeError, match="step"):
            round_down_to_step(Decimal(1), step)  # type: ignore[arg-type]

    def test_rejects_float_value(self) -> None:
        with pytest.raises(TypeError):
            round_down_to_step(1.5, Decimal("0.1"))  # type: ignore[arg-type]

    @given(amounts, steps)
    def test_property_round_down(self, value: Decimal, step: Decimal) -> None:
        r = round_down_to_step(value, step)
        assert r <= value
        assert value - r < step
        assert r % step == 0

    @given(amounts, steps)
    def test_property_round_up(self, value: Decimal, step: Decimal) -> None:
        r = round_up_to_step(value, step)
        assert r >= value
        assert r - value < step
        assert r % step == 0


class TestRoundTowardLessRisk:
    def test_quantity_always_rounds_down(self) -> None:
        assert round_quantity(Quantity(Decimal("1.999")), Decimal("0.01")) == Quantity(
            Decimal("1.99")
        )

    def test_quantity_below_step_becomes_zero(self) -> None:
        assert round_quantity(Quantity(Decimal("0.004")), Decimal("0.01")).is_zero()

    def test_long_stop_rounds_up_toward_entry(self) -> None:
        # Long position: stop is below entry, so rounding up moves it closer to entry (less risk).
        assert round_stop_price(Decimal("99.993"), Decimal("0.01"), PositionSide.LONG) == Decimal(
            "100.00"
        )

    def test_short_stop_rounds_down_toward_entry(self) -> None:
        assert round_stop_price(Decimal("100.007"), Decimal("0.01"), PositionSide.SHORT) == Decimal(
            "100.00"
        )

    def test_buy_limit_rounds_down_never_overpays(self) -> None:
        assert round_limit_price(Decimal("50.019"), Decimal("0.01"), PositionSide.LONG) == Decimal(
            "50.01"
        )

    def test_sell_limit_rounds_up_never_undersells(self) -> None:
        assert round_limit_price(Decimal("50.011"), Decimal("0.01"), PositionSide.SHORT) == Decimal(
            "50.02"
        )

    @given(positive, steps)
    def test_property_quantity_never_increases(self, q: Decimal, step: Decimal) -> None:
        assert round_quantity(Quantity(q), step).value <= q

    @given(positive, positive, steps)
    def test_property_stop_never_moves_away_from_entry(
        self, entry: Decimal, gap: Decimal, step: Decimal
    ) -> None:
        long_stop = entry - gap
        short_stop = entry + gap
        assert entry - round_stop_price(long_stop, step, PositionSide.LONG) <= entry - long_stop
        assert round_stop_price(short_stop, step, PositionSide.SHORT) - entry <= short_stop - entry
