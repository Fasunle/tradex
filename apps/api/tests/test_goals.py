"""Goals (doc 04, spec 010): tightening is free, loosening needs re-auth, values are capped."""

from decimal import Decimal

import pytest

from tradex_api.auth.deps import REAUTH_REQUIRED
from tradex_api.routers.goals import DEFAULTS, MAX_DRAWDOWN_CAP
from tradex_api.testing import Rig
from tradex_risk.limits import (
    HARD_CAPS,
    KILL_SAFETY_MARGIN,
    PRESETS,
    RiskLevel,
    profile_from_goals,
)


def put(rig: Rig, body: dict[str, str], **headers: str) -> int:
    return rig.client.put("/goals", json=body, headers=rig.csrf(**headers)).status_code


def test_defaults_until_you_set_goals(signed_in: Rig) -> None:
    g = signed_in.client.get("/goals").json()
    assert g["risk_level"] == "moderate"
    assert g["stored"] is False


def test_tightening_is_free_loosening_needs_reauth(signed_in: Rig) -> None:
    signed_in.stale_reauth()
    assert put(signed_in, {"risk_level": "conservative", "max_drawdown": "0.10"}) == 200
    g = signed_in.client.get("/goals").json()
    assert g["stored"] is True
    assert g["risk_level"] == "conservative"
    assert put(signed_in, {"risk_level": "moderate", "max_drawdown": "0.10"}) == 403
    r = signed_in.client.put(
        "/goals", json={"risk_level": "moderate", "max_drawdown": "0.10"}, headers=signed_in.csrf()
    )
    assert r.json()["detail"] == REAUTH_REQUIRED  # the dashboard asks for a code on this
    assert put(signed_in, {"risk_level": "conservative", "max_drawdown": "0.12"}) == 403
    loosen = {"risk_level": "aggressive", "max_drawdown": "0.30", "goal": "grow"}
    assert put(signed_in, loosen, **{"X-Reauth-TOTP": signed_in.next_code()}) == 200
    assert signed_in.ctx.snapshots.goals() == {
        "risk_level": "aggressive",
        "max_drawdown": "0.30",
        "goal": "grow",
    }
    audit = next(e for e in signed_in.ctx.audit.page() if e.action == "goals_updated")
    assert audit.payload["reauthenticated"] is True
    assert audit.payload["from"]["risk_level"] == "conservative"


@pytest.mark.parametrize(
    "body",
    [
        {"risk_level": "yolo", "max_drawdown": "0.1"},
        {"risk_level": "moderate", "max_drawdown": "0.5"},
        {"risk_level": "moderate", "max_drawdown": "0"},
        {"risk_level": "moderate", "max_drawdown": "0.1", "goal": "x" * 501},
    ],
)
def test_goals_are_bounded(signed_in: Rig, body: dict[str, str]) -> None:
    assert put(signed_in, body) == 422


def test_goals_need_csrf(signed_in: Rig) -> None:
    r = signed_in.client.put("/goals", json={"risk_level": "moderate", "max_drawdown": "0.1"})
    assert r.status_code == 403


def test_the_caps_match_the_risk_engine() -> None:
    # Above this, a larger tolerance can't move the kill switch past the hard cap.
    assert HARD_CAPS.kill_drawdown == MAX_DRAWDOWN_CAP * KILL_SAFETY_MARGIN
    # The defaults reproduce the moderate preset's kill switch exactly.
    default = Decimal(DEFAULTS["max_drawdown"]) * KILL_SAFETY_MARGIN
    assert default == PRESETS[RiskLevel.MODERATE].kill_drawdown


def test_limits_show_what_each_level_would_run_with(signed_in: Rig) -> None:
    r = signed_in.client.get("/goals/limits", params={"max_drawdown": "0.10"})
    assert r.status_code == 200
    levels = {row["risk_level"]: row for row in r.json()}
    assert list(levels) == ["conservative", "moderate", "aggressive"]
    for level, row in levels.items():
        expected = profile_from_goals(RiskLevel(level), Decimal("0.10"))
        assert Decimal(row["risk_per_trade"]) == expected.risk_per_trade
        assert Decimal(row["kill_drawdown"]) == expected.kill_drawdown
        assert row["max_open_positions"] == expected.max_open_positions
    assert Decimal(levels["aggressive"]["kill_drawdown"]) == Decimal("0.08")  # 80% of 10%
    assert signed_in.client.get("/goals/limits", params={"max_drawdown": "0.9"}).status_code == 422
