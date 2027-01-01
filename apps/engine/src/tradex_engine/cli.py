"""``tradex-engine`` command line.

    tradex-engine backfill [--timeframe 1d] [--since 2018-01-01] [--universe FILE] [--symbols ...]
    tradex-engine backtest --strategy trend_rotation [--since 2025-06-01] [--risk-level moderate]
    tradex-engine walkforward --strategy trend_rotation [--train-days 730] [--out report.md]
    tradex-engine factors [--horizon 21] [--step 21] [--benchmark BTC/USD] [--out factors.md]
    tradex-engine research AAPL [--benchmark SPY] [--no-web] [--out report.md]
    tradex-engine research-nightly [--shortlist 20] [--deep-dives 5] [--no-news]
    tradex-engine scorecard [--benchmark SPY] [--days 180]
    tradex-engine broker-check   (paper keys: permissions + account; refuses withdrawal keys)
    tradex-engine run [--risk-level moderate] [--benchmark SPY]   (the 24/7 paper engine)

Exit code 0 when every instrument ingested, 1 when any failed, 2 on bad arguments.
"""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TextIO

from sqlalchemy import Engine

from tradex_backtest.walkforward import WalkForwardConfig, WalkForwardResult
from tradex_core.clock import Clock, SystemClock
from tradex_core.market import InstrumentRef, Timeframe
from tradex_core.settings import Settings
from tradex_data.config import DataSettings
from tradex_data.ingest import Ingestor
from tradex_data.universe import load_universe
from tradex_db.bar_store import SqlBarStore
from tradex_db.session import make_engine
from tradex_db.snapshot_store import SqlSnapshotStore
from tradex_engine import engine_cli, research_cli
from tradex_engine.backfill import (
    ProviderFactory,
    build_providers,
    default_provider,
    format_reports,
)
from tradex_engine.backtest_job import BacktestRequest, format_backtest, run_backtest
from tradex_engine.execution_wiring import (
    ExecutionConfigError,
    broker_check,
    build_broker,
    format_check,
    live_execution_allowed,
)
from tradex_engine.validation_job import (
    DEFAULT_GRIDS,
    STRATEGY_RETURNS_KEY,
    WALKFORWARD_PREFIX,
    FactorRequest,
    WalkForwardRequest,
    format_factors,
    format_walk_forward,
    run_factor_study,
    run_walk_forward,
    strategy_returns_payload,
    walkforward_payload,
)
from tradex_execution.broker import Broker
from tradex_quant.strategies import REGISTRY
from tradex_risk.limits import LOSS_CEILINGS, LossLimits, RiskLevel

DEFAULT_SINCE = date(2018, 1, 1)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tradex-engine")
    sub = parser.add_subparsers(dest="command", required=True)
    bf = sub.add_parser("backfill", help="download and store price history for the universe")
    bf.add_argument("--timeframe", choices=[t.value for t in Timeframe], default="1d")
    bf.add_argument("--since", type=date.fromisoformat, default=DEFAULT_SINCE)
    bf.add_argument("--universe", type=Path, default=None, help="YAML file (default: packaged)")
    bf.add_argument("--symbols", nargs="*", default=None, help="only these symbols")
    bf.add_argument("--full", action="store_true", help="re-download from --since (extend history)")
    bt = sub.add_parser("backtest", help="run a strategy over stored bars")
    bt.add_argument("--strategy", choices=sorted(REGISTRY), required=True)
    bt.add_argument("--timeframe", choices=[t.value for t in Timeframe], default="1d")
    bt.add_argument(
        "--since",
        type=date.fromisoformat,
        default=date(2025, 6, 1),
        help="first decision date; earlier bars are indicator warm-up",
    )
    bt.add_argument("--cash", type=Decimal, default=Decimal(10_000))
    bt.add_argument("--max-positions", type=int, default=5)
    bt.add_argument("--symbols", nargs="*", default=None, help="only these symbols")
    bt.add_argument("--benchmark", default=None, help="symbol for the regime filter, e.g. SPY")
    bt.add_argument(
        "--risk-level",
        choices=[r.value for r in RiskLevel],
        default=None,
        help="size through the risk engine with this preset (default: equal weight)",
    )
    _loss_args(bt)
    wf = sub.add_parser("walkforward", help="tune on the past, judge on unseen windows")
    wf.add_argument("--strategy", choices=sorted(DEFAULT_GRIDS), required=True)
    _selection_args(wf)
    wf.add_argument(
        "--since", type=date.fromisoformat, default=date(2022, 1, 1), help="first train decision"
    )
    wf.add_argument("--train-days", type=int, default=730)
    wf.add_argument("--test-days", type=int, default=182)
    wf.add_argument("--objective", default="sharpe", help="Metrics field to maximize")
    wf.add_argument("--min-trades", type=int, default=0)
    wf.add_argument("--cash", type=Decimal, default=Decimal(10_000))
    wf.add_argument("--max-positions", type=int, default=5)
    wf.add_argument("--risk-level", choices=[r.value for r in RiskLevel], default=None)
    wf.add_argument("--out", type=Path, default=None, help="also write the markdown here")
    _loss_args(wf)
    fs = sub.add_parser("factors", help="information coefficient of each factor")
    _selection_args(fs)
    fs.add_argument("--since", type=date.fromisoformat, default=None)
    fs.add_argument("--horizon", type=int, default=21, help="forward return window (days)")
    fs.add_argument("--step", type=int, default=21, help="days between evaluation dates")
    fs.add_argument("--out", type=Path, default=None)
    research_cli.add_commands(sub)
    sub.add_parser("broker-check", help="verify the broker keys (no withdrawal) and account")
    engine_cli.add_command(sub)
    return parser


def _selection_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--timeframe", choices=[t.value for t in Timeframe], default="1d")
    p.add_argument("--symbols", nargs="*", default=None, help="only these symbols")
    p.add_argument("--benchmark", default=None, help="symbol for the regime filter / RS factor")


def _loss_args(p: argparse.ArgumentParser) -> None:
    """The bot's own loss limits (spec 015), with a new bot's defaults."""
    for name, cap in LOSS_CEILINGS.items():
        default = getattr(LossLimits(), name)
        text = f"fraction, at most {cap} (default {default})"
        p.add_argument(f"--{name.replace('_', '-')}", type=Decimal, default=default, help=text)
    p.add_argument("--no-loss-limits", action="store_true", help="only the strategy's own stops")


def _limits(args: argparse.Namespace) -> LossLimits | None:
    if args.no_loss_limits:
        return None
    return LossLimits(**{name: getattr(args, name) for name in LOSS_CEILINGS})


def _console(stream: TextIO) -> TextIO:
    """Never crash on output: a Windows console (cp1252) can't encode e.g. arrows, so
    characters it can't show are replaced instead of raising after the work is done."""
    if isinstance(stream, io.TextIOWrapper):
        stream.reconfigure(errors="replace")
    return stream


def _utc(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time(), tzinfo=UTC)


def main(
    argv: Sequence[str] | None = None,
    *,
    engine_factory: Callable[[], Engine] | None = None,
    provider_factory: ProviderFactory = default_provider,
    clock: Clock | None = None,
    out: TextIO | None = None,
    research: research_cli.ResearchDeps | None = None,
    broker_factory: Callable[[], Broker] | None = None,
    engine_deps: engine_cli.EngineDeps | None = None,
) -> int:
    args = _parser().parse_args(argv)
    stream = _console(out or sys.stdout)
    if args.command == engine_cli.COMMAND:
        deps = engine_deps or engine_cli.EngineDeps(research=_nightly(engine_factory, clock))
        return engine_cli.run(args, engine_factory, stream, clock, deps)
    if args.command == "broker-check":
        return _broker_check(broker_factory, stream)
    if args.command in research_cli.COMMANDS:
        engine = engine_factory() if engine_factory else make_engine(Settings())
        research_deps = research or research_cli.ResearchDeps()
        return research_cli.run(args, engine, stream, clock or SystemClock(), research_deps)
    if args.command in {"backtest", "walkforward", "factors"}:
        return _analysis(args, engine_factory, stream)
    return _backfill(args, engine_factory, provider_factory, clock, stream)


def _analysis(
    args: argparse.Namespace, engine_factory: Callable[[], Engine] | None, stream: TextIO
) -> int:
    if args.command == "backtest":
        return _backtest(args, engine_factory, stream)
    return _validation(args, engine_factory, stream)


def _backfill(
    args: argparse.Namespace,
    engine_factory: Callable[[], Engine] | None,
    provider_factory: ProviderFactory,
    clock: Clock | None,
    stream: TextIO,
) -> int:
    refs = load_universe(args.universe)
    if args.symbols:
        wanted = {s.upper() for s in args.symbols}
        refs = [r for r in refs if r.symbol in wanted]
        if not refs:
            stream.write("no instruments match --symbols\n")
            return 2
    engine = engine_factory() if engine_factory else make_engine(Settings())
    providers = build_providers(refs, DataSettings(), provider_factory, out=stream)
    start = _utc(args.since)
    ingestor = Ingestor(
        providers, SqlBarStore(engine), clock or SystemClock(), start, full_refresh=args.full
    )
    reports = ingestor.run(refs, Timeframe(args.timeframe))
    stream.write(format_reports(reports))
    return 0 if all(r.ok for r in reports) else 1


def _nightly(
    engine_factory: Callable[[], Engine] | None, clock: Clock | None
) -> Callable[[], object]:
    """The research sidecar (ADR 0003): the nightly pipeline, run in-process by the scheduler."""
    return lambda: main(["research-nightly"], engine_factory=engine_factory, clock=clock)


def _broker_check(factory: Callable[[], Broker] | None, stream: TextIO) -> int:
    settings = Settings()
    try:
        symbols = [ref.symbol for ref in load_universe()]
        broker = factory() if factory else build_broker(settings, DataSettings(), symbols=symbols)
    except ExecutionConfigError as exc:
        stream.write(f"{exc}\n")
        return 2
    check = broker_check(broker, live=live_execution_allowed(settings))
    stream.write(format_check(check))
    return 0 if check.ok else 1


def _publish_returns(
    engine: Engine, result: WalkForwardResult, level: RiskLevel | None, sizing: str
) -> None:
    """Keep the run: per strategy for the viewer and health bands (spec 012 D3), and as the
    latest of any strategy for the goal wizard's feasibility check (spec 011 D3)."""
    lvl = level.value if level else None
    store, now = SqlSnapshotStore(engine), SystemClock().now()
    store.put(
        f"{WALKFORWARD_PREFIX}{result.strategy_id}", walkforward_payload(result, lvl, sizing), now
    )
    store.put(
        STRATEGY_RETURNS_KEY,
        strategy_returns_payload(result.strategy_id, lvl, result.oos.equity_curve),
        now,
    )


def _store(engine_factory: Callable[[], Engine] | None) -> SqlBarStore:
    return SqlBarStore(engine_factory() if engine_factory else make_engine(Settings()))


def _select(
    store: SqlBarStore, symbols: list[str] | None, benchmark_symbol: str | None
) -> tuple[list[InstrumentRef], InstrumentRef | None]:
    """Stored instruments (filtered by --symbols) plus the benchmark, which is always loaded."""
    stored = store.list_instruments()
    refs = stored
    if symbols:
        wanted = {s.upper() for s in symbols}
        refs = [r for r in stored if r.symbol in wanted]
    name = (benchmark_symbol or "").upper()
    benchmark = next((r for r in stored if r.symbol == name), None)
    extra = [benchmark] if benchmark is not None and benchmark not in refs else []
    return [*refs, *extra], benchmark


def _backtest(
    args: argparse.Namespace, engine_factory: Callable[[], Engine] | None, stream: TextIO
) -> int:
    store = _store(engine_factory)
    refs, benchmark = _select(store, args.symbols, args.benchmark)
    try:
        request = BacktestRequest(
            strategy=REGISTRY[args.strategy](),
            refs=refs,
            timeframe=Timeframe(args.timeframe),
            start=_utc(args.since),
            cash=args.cash,
            max_positions=args.max_positions,
            benchmark=benchmark,
            risk_level=RiskLevel(args.risk_level) if args.risk_level else None,
            limits=_limits(args),
        )
        result, metrics = run_backtest(store, request)
    except ValueError as exc:  # no bars stored, or a loss limit above its ceiling
        stream.write(f"error: {exc}\n")
        return 2
    stream.write(format_backtest(result, metrics))
    return 0


def _validation(
    args: argparse.Namespace, engine_factory: Callable[[], Engine] | None, stream: TextIO
) -> int:
    engine = engine_factory() if engine_factory else make_engine(Settings())
    store = SqlBarStore(engine)
    refs, benchmark = _select(store, args.symbols, args.benchmark)
    timeframe = Timeframe(args.timeframe)
    try:
        if args.command == "walkforward":
            level = RiskLevel(args.risk_level) if args.risk_level else None
            result = run_walk_forward(
                store,
                WalkForwardRequest(
                    strategy_id=args.strategy,
                    refs=refs,
                    timeframe=timeframe,
                    first=_utc(args.since),
                    cash=args.cash,
                    max_positions=args.max_positions,
                    benchmark=benchmark,
                    risk_level=level,
                    limits=_limits(args),
                    wf=WalkForwardConfig(
                        args.train_days, args.test_days, args.objective, args.min_trades
                    ),
                ),
            )
            sizing = f"risk engine ({level})" if level else f"equal weight, {args.max_positions}"
            text = format_walk_forward(result, sizing)
            _publish_returns(engine, result, level, sizing)
        else:
            rows, n_instruments = run_factor_study(
                store,
                FactorRequest(
                    refs=refs,
                    timeframe=timeframe,
                    benchmark=benchmark,
                    horizon_days=args.horizon,
                    step_days=args.step,
                    start=_utc(args.since) if args.since else None,
                ),
            )
            text = format_factors(rows, n_instruments, args.horizon)
    except ValueError as exc:  # no bars, history too short, bad objective
        stream.write(f"error: {exc}\n")
        return 2
    if args.out is not None:  # the file first: it keeps every character
        args.out.write_text(text, encoding="utf-8")
    stream.write(text)
    return 0


if __name__ == "__main__":  # pragma: no cover - thin wrapper, main() is tested
    sys.exit(main())
