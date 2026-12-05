"""``tradex-engine`` command line.

    tradex-engine backfill [--timeframe 1d] [--since 2018-01-01] [--universe FILE] [--symbols ...]
    tradex-engine backtest --strategy trend_rotation [--since 2025-06-01] [--risk-level moderate]

Exit code 0 when every instrument ingested, 1 when any failed, 2 on bad arguments.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TextIO

from sqlalchemy import Engine

from tradex_core.clock import Clock, SystemClock
from tradex_core.market import Timeframe
from tradex_core.settings import Settings
from tradex_data.config import DataSettings
from tradex_data.ingest import Ingestor
from tradex_data.universe import load_universe
from tradex_db.bar_store import SqlBarStore
from tradex_db.session import make_engine
from tradex_engine.backfill import (
    ProviderFactory,
    build_providers,
    default_provider,
    format_reports,
)
from tradex_engine.backtest_job import BacktestRequest, format_backtest, run_backtest
from tradex_quant.strategies import REGISTRY
from tradex_risk.limits import RiskLevel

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
    return parser


def _utc(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time(), tzinfo=UTC)


def main(
    argv: Sequence[str] | None = None,
    *,
    engine_factory: Callable[[], Engine] | None = None,
    provider_factory: ProviderFactory = default_provider,
    clock: Clock | None = None,
    out: TextIO | None = None,
) -> int:
    args = _parser().parse_args(argv)
    stream = out or sys.stdout
    if args.command == "backtest":
        return _backtest(args, engine_factory, stream)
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


def _backtest(
    args: argparse.Namespace, engine_factory: Callable[[], Engine] | None, stream: TextIO
) -> int:
    store = SqlBarStore(engine_factory() if engine_factory else make_engine(Settings()))
    stored = store.list_instruments()
    refs = stored
    if args.symbols:
        wanted = {s.upper() for s in args.symbols}
        refs = [r for r in stored if r.symbol in wanted]
    name = (args.benchmark or "").upper()
    benchmark = next((r for r in stored if r.symbol == name), None)
    extra = [benchmark] if benchmark is not None and benchmark not in refs else []
    request = BacktestRequest(
        strategy=REGISTRY[args.strategy](),
        refs=[*refs, *extra],
        timeframe=Timeframe(args.timeframe),
        start=_utc(args.since),
        cash=args.cash,
        max_positions=args.max_positions,
        benchmark=benchmark,
        risk_level=RiskLevel(args.risk_level) if args.risk_level else None,
    )
    try:
        result, metrics = run_backtest(store, request)
    except ValueError as exc:  # e.g. no bars stored for these instruments/timeframe
        stream.write(f"error: {exc}\n")
        return 2
    stream.write(format_backtest(result, metrics))
    return 0


if __name__ == "__main__":  # pragma: no cover - thin wrapper, main() is tested
    sys.exit(main())
