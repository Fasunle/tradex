"""The latest walk-forward run per strategy (spec 012 D3), as ``pnpm walkforward`` stored it.

The engine writes ``walkforward:<strategy>`` snapshots; statistics there are floats (ADR 0002)
and are served as 6-place Decimal strings, equity as the Decimal strings it was stored as.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, status

from tradex_api.auth.deps import Ctx, current_session
from tradex_api.bot_health import WALKFORWARD_PREFIX, stat
from tradex_api.schemas import (
    BacktestOut,
    BacktestSummaryOut,
    EquityPointOut,
    FoldOut,
    ParamCountOut,
)
from tradex_db.snapshot_store import Snapshot

StrategyPath = Annotated[str, Path(pattern=r"^[a-z0-9_]{1,64}$")]

router = APIRouter(prefix="/backtests", tags=["backtests"], dependencies=[Depends(current_session)])


def _value(v: object) -> Decimal | None:
    """Counts stay whole; ratios get 6 places; anything else (null, text) is None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return Decimal(v)
    return stat(v) if isinstance(v, float) else None


def _stats(values: dict[str, Any]) -> dict[str, Decimal | None]:
    return {k: _value(v) for k, v in values.items()}


def _summary(snap: Snapshot) -> BacktestSummaryOut:
    p = snap.payload
    return BacktestSummaryOut(
        strategy=p["strategy"],
        ran_at=snap.updated_at,
        risk_level=p.get("risk_level"),
        sizing=p.get("sizing", ""),
        start=p["start"],
        end=p["end"],
        folds=len(p.get("folds", [])),
        metrics=_stats(p.get("metrics", {})),
    )


@router.get("", response_model=list[BacktestSummaryOut])
def list_backtests(ctx: Ctx) -> list[BacktestSummaryOut]:
    """One row per strategy that has been walk-forward tested, by strategy name."""
    return [_summary(s) for s in ctx.snapshots.with_prefix(WALKFORWARD_PREFIX)]


@router.get("/{strategy}", response_model=BacktestOut)
def get_backtest(strategy: StrategyPath, ctx: Ctx) -> BacktestOut:
    """Out-of-sample equity, metrics, folds and parameter stability of the latest run."""
    snap = ctx.snapshots.get(f"{WALKFORWARD_PREFIX}{strategy}")
    if snap is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"no walk-forward for {strategy}: run pnpm walkforward"
        )
    p = snap.payload
    return BacktestOut(
        **_summary(snap).model_dump(),
        objective=p.get("objective", ""),
        in_sample_score=stat(p.get("in_sample_score")),
        out_of_sample_score=stat(p.get("out_of_sample_score")),
        equity=[EquityPointOut(at=e["ts"], equity=e["equity"]) for e in p.get("equity", [])],
        fold_results=[
            FoldOut(
                index=f["index"],
                train_start=f["train_start"],
                train_end=f["train_end"],
                test_start=f["test_start"],
                test_end=f["test_end"],
                params=f.get("params", {}),
                train_score=stat(f.get("train_score")),
                test=_stats(f.get("test", {})),
            )
            for f in p.get("folds", [])
        ],
        param_stability={
            name: [ParamCountOut(value=c["value"], count=c["count"]) for c in counts]
            for name, counts in p.get("param_stability", {}).items()
        },
    )


__all__ = ["router"]
