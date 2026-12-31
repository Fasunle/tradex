from dataclasses import replace
from decimal import Decimal

import pytest

from tradex_core.market import AssetClass
from tradex_risk.limits import (
    HARD_CAPS,
    KILL_SAFETY_MARGIN,
    PRESETS,
    ProfileError,
    RiskLevel,
    profile_from_goals,
)

D = Decimal
MODERATE = PRESETS[RiskLevel.MODERATE]


def test_presets_match_doc_04_and_sit_within_hard_caps() -> None:
    assert PRESETS[RiskLevel.CONSERVATIVE].risk_per_trade == D("0.005")
    assert MODERATE.max_open_positions == 12
    assert PRESETS[RiskLevel.AGGRESSIVE].kill_drawdown == D("0.22")
    for profile in PRESETS.values():
        profile.validate()


@pytest.mark.parametrize(
    ("name", "cap"),
    [
        ("risk_per_trade", HARD_CAPS.risk_per_trade),
        ("max_position", HARD_CAPS.max_position),
        ("max_cluster", HARD_CAPS.max_cluster),
        ("max_crypto", HARD_CAPS.max_crypto),
        ("max_gross", HARD_CAPS.max_gross),
        ("daily_loss", HARD_CAPS.daily_loss),
        ("weekly_loss", HARD_CAPS.weekly_loss),
        ("kill_drawdown", HARD_CAPS.kill_drawdown),
        ("vol_target", HARD_CAPS.vol_target),
    ],
)
def test_values_above_a_hard_cap_are_rejected_not_clipped(name: str, cap: Decimal) -> None:
    with pytest.raises(ProfileError, match="hard cap"):
        replace(MODERATE, **{name: cap + D("0.0001")})  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["risk_per_trade", "max_gross", "vol_target"])
def test_zero_limits_are_rejected(name: str) -> None:
    with pytest.raises(ProfileError):
        replace(MODERATE, **{name: D(0)})  # type: ignore[arg-type]


def test_non_finite_and_negative_values_are_rejected() -> None:
    with pytest.raises(ProfileError, match="finite"):
        replace(MODERATE, risk_per_trade=D("NaN"))
    with pytest.raises(ProfileError, match="finite"):
        replace(MODERATE, min_price=D(-1))


@pytest.mark.parametrize("n", [0, 26])
def test_open_positions_outside_cap(n: int) -> None:
    with pytest.raises(ProfileError, match="max_open_positions"):
        replace(MODERATE, max_open_positions=n)


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"cut_drawdown": D("0.15")}, "cut_drawdown"),
        ({"cut_drawdown": D(0)}, "cut_drawdown"),
        ({"daily_loss": D("0.06"), "weekly_loss": D("0.05")}, None),
        ({"daily_loss": D("0.05"), "weekly_loss": D("0.04")}, "daily_loss"),
        ({"max_gross": D("0.10")}, "max_gross"),
        ({"max_errors": 0}, "max_errors"),
        ({"max_orders_per_day": 0}, "max_orders_per_day"),
        ({"max_data_age_seconds": 0}, "max_data_age"),
        ({"price_band": D(1)}, "price_band"),
        ({"allowed_asset_classes": frozenset({AssetClass.FX})}, "FX"),
    ],
)
def test_inconsistent_profiles_are_rejected(changes: dict[str, object], match: str | None) -> None:
    with pytest.raises(ProfileError, match=match):
        replace(MODERATE, **changes)  # type: ignore[arg-type]


def test_kill_switch_fires_before_your_stated_tolerance() -> None:
    p = profile_from_goals(RiskLevel.MODERATE, D("0.10"))
    assert p.kill_drawdown == D("0.10") * KILL_SAFETY_MARGIN  # 8% < preset 15%
    assert p.cut_drawdown < p.kill_drawdown
    assert p.cut_drawdown == p.kill_drawdown * D("0.6")


def test_kill_switch_keeps_preset_when_tolerance_is_loose() -> None:
    p = profile_from_goals(RiskLevel.AGGRESSIVE, D("0.60"))
    assert p.kill_drawdown == D("0.22")
    assert p.cut_drawdown == D("0.15")


def test_kill_switch_never_above_hard_cap() -> None:
    custom = replace(PRESETS[RiskLevel.AGGRESSIVE], kill_drawdown=D("0.30"))
    assert custom.kill_drawdown == HARD_CAPS.kill_drawdown
    p = profile_from_goals(RiskLevel.AGGRESSIVE, D("0.99"))
    assert p.kill_drawdown <= HARD_CAPS.kill_drawdown


def test_profile_from_goals_overrides_are_validated() -> None:
    p = profile_from_goals(RiskLevel.MODERATE, D("0.2"), max_crypto=D("0.25"))
    assert p.max_crypto == D("0.25")
    with pytest.raises(ProfileError, match="hard cap"):
        profile_from_goals(RiskLevel.MODERATE, D("0.2"), max_crypto=D("0.31"))
    with pytest.raises(ProfileError):
        profile_from_goals(RiskLevel.MODERATE, D("0.2"), not_a_field=1)


@pytest.mark.parametrize("dd", [D(0), D(1), D("-0.1"), D("NaN")])
def test_profile_from_goals_rejects_bad_drawdown(dd: Decimal) -> None:
    with pytest.raises(ProfileError, match="max_drawdown"):
        profile_from_goals(RiskLevel.MODERATE, dd)


@pytest.mark.parametrize(
    "changes",
    [
        {"min_price": D(0)},
        {"max_open_positions": 1},
        {"max_open_positions": HARD_CAPS.max_open_positions},
        {"daily_loss": MODERATE.weekly_loss},
        {"max_position": D("0.25"), "max_cluster": D("0.25"), "max_gross": D("0.25")},
        {"max_data_age_seconds": 1},
        {"max_orders_per_day": 1},
        {"max_errors": 1},
    ],
)
def test_values_exactly_on_a_limit_are_allowed(changes: dict[str, object]) -> None:
    profile = replace(MODERATE, **changes)  # type: ignore[arg-type]
    assert {name: getattr(profile, name) for name in changes} == changes


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"cut_drawdown": D(0)}, "cut_drawdown must be positive and below kill_drawdown"),
        (
            {"daily_loss": D("0.05"), "weekly_loss": D("0.04")},
            "daily_loss cannot exceed weekly_loss",
        ),
        # Each of the two alone is enough to reject.
        (
            {"max_gross": D("0.20"), "max_position": D("0.10")},
            "max_position and max_cluster cannot exceed max_gross",
        ),
        (
            {"max_gross": D("0.20"), "max_position": D("0.25"), "max_cluster": D("0.10")},
            "max_position and max_cluster cannot exceed max_gross",
        ),
        (
            {"max_errors": 0},
            "max_data_age_seconds, max_orders_per_day, max_errors must be >= 1",
        ),
        ({"price_band": D(0)}, "price_band must be within (0, 1)"),
        ({"allowed_asset_classes": frozenset({AssetClass.FX})}, "FX is not supported in v1"),
    ],
)
def test_rejections_say_which_rule_broke(changes: dict[str, object], message: str) -> None:
    with pytest.raises(ProfileError) as err:
        replace(MODERATE, **changes)  # type: ignore[arg-type]
    assert str(err.value) == message


def test_cut_level_drops_when_the_kill_level_lands_on_it() -> None:
    p = profile_from_goals(RiskLevel.MODERATE, D("0.125"))  # kill 10% = the preset's cut level
    assert (p.kill_drawdown, p.cut_drawdown) == (D("0.1"), D("0.06"))


def test_unknown_override_is_named_in_the_error() -> None:
    with pytest.raises(ProfileError, match="not_a_field"):
        profile_from_goals(RiskLevel.MODERATE, D("0.2"), not_a_field=1)
