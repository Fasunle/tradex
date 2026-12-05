from datetime import timedelta
from decimal import Decimal

import pytest

from tradex_orchestrator.autonomy import DEFAULT_AUTONOMY, Autonomy
from tradex_orchestrator.fusion import (
    ReportVerdict,
    Skip,
    fuse,
    regime_multiplier,
    research_exit,
    verdict_for,
)
from tradex_orchestrator.testing import STOCK, T0, report, signal
from tradex_quant.regime import RISK_ON, Regime, RegimeState
from tradex_quant.strategy import Direction
from tradex_risk.model import LLM_FACTORS, Intent, LlmVerdict

D = Decimal
RISK_OFF = RegimeState(Regime.RISK_OFF, 0.5, ("test",))


@pytest.mark.parametrize(
    ("rep", "expected"),
    [
        (report(conviction=3), LlmVerdict.CONFIRM),
        (report(conviction=5), LlmVerdict.CONFIRM),
        (report(conviction=2), LlmVerdict.DOWNSIZE),
        (report(red_flags=1), LlmVerdict.DOWNSIZE),
        (report(verdict=ReportVerdict.NEUTRAL), LlmVerdict.DOWNSIZE),
        (report(verdict=ReportVerdict.BEARISH), LlmVerdict.VETO),
        (report(verdict=ReportVerdict.AVOID, conviction=1), LlmVerdict.VETO),
        (None, LlmVerdict.DOWNSIZE),
        (report(as_of=T0 - timedelta(days=8), horizon_days=60), LlmVerdict.DOWNSIZE),
        (report(as_of=T0 - timedelta(days=3), horizon_days=2), LlmVerdict.DOWNSIZE),
        (report(as_of=T0 + timedelta(days=1)), LlmVerdict.DOWNSIZE),  # from the future: distrust
        (report(verdict=ReportVerdict.BEARISH, as_of=T0 - timedelta(days=30)), LlmVerdict.DOWNSIZE),
    ],
)
def test_verdict_table(rep: object, expected: LlmVerdict) -> None:
    assert verdict_for(rep, T0).verdict is expected  # type: ignore[arg-type]


def test_the_llm_can_only_reduce_size() -> None:
    assert max(LLM_FACTORS.values()) == 1
    assert "stale" in verdict_for(report(as_of=T0 - timedelta(days=9)), T0).reason


def test_entry_signal_becomes_a_proposal() -> None:
    fused = fuse(
        signal(strength=0.8),
        report(),
        bot_id="b1",
        entry_price=D(100),
        held=D(0),
        regime=RISK_OFF,
        now=T0,
    )
    p = fused.proposal
    assert p is not None
    assert p.intent is Intent.ENTRY
    assert p.strength == D("0.8")
    assert p.stop == D(95)
    assert p.llm_verdict is LlmVerdict.CONFIRM
    assert p.regime_multiplier == D("0.5")
    assert regime_multiplier(RISK_ON) == 1
    assert regime_multiplier(RegimeState(Regime.RISK_OFF, 1.7, ())) == 1  # clamped


def test_vetoes_missing_stops_and_flat_signals() -> None:
    common = {"bot_id": "b1", "entry_price": D(100), "regime": RISK_ON, "now": T0}
    veto = fuse(signal(), report(verdict=ReportVerdict.AVOID), held=D(0), **common)  # type: ignore[arg-type]
    assert veto.proposal is None
    assert veto.skipped is Skip.VETOED
    no_stop = fuse(signal(stop=None), None, held=D(0), **common)  # type: ignore[arg-type]
    assert no_stop.skipped is Skip.NO_STOP
    flat = signal(direction=Direction.FLAT, stop=None)
    assert fuse(flat, None, held=D(0), **common).skipped is Skip.NOT_HELD  # type: ignore[arg-type]
    exit_ = fuse(flat, report(verdict=ReportVerdict.AVOID), held=D(5), **common)  # type: ignore[arg-type]
    assert exit_.proposal is not None
    assert exit_.proposal.intent is Intent.EXIT  # exits are never vetoed


def test_research_exit_only_on_a_fresh_negative_report() -> None:
    kw = {"bot_id": "b1", "ref": STOCK, "entry_price": D(100), "now": T0}
    assert research_exit(None, **kw) is None  # type: ignore[arg-type]
    assert research_exit(report(), **kw) is None  # type: ignore[arg-type]
    out = research_exit(report(verdict=ReportVerdict.BEARISH), **kw)  # type: ignore[arg-type]
    assert out is not None
    assert out.intent is Intent.EXIT


def test_autonomy_levels() -> None:
    assert DEFAULT_AUTONOMY is Autonomy.L1
    assert not Autonomy.L0.reserves
    assert not Autonomy.L0.sends_exits
    assert Autonomy.L1.needs_approval
    assert Autonomy.L2.sends_exits
    assert not Autonomy.L2.needs_approval
