"""``tradex-engine`` command line.

    tradex-engine backfill [--timeframe 1d] [--since 2018-01-01] [--universe FILE] [--symbols ...]

Exit code 0 when every instrument ingested, 1 when any failed, 2 on bad arguments.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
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

DEFAULT_SINCE = date(2018, 1, 1)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tradex-engine")
    sub = parser.add_subparsers(dest="command", required=True)
    bf = sub.add_parser("backfill", help="download and store price history for the universe")
    bf.add_argument("--timeframe", choices=[t.value for t in Timeframe], default="1d")
    bf.add_argument("--since", type=date.fromisoformat, default=DEFAULT_SINCE)
    bf.add_argument("--universe", type=Path, default=None, help="YAML file (default: packaged)")
    bf.add_argument("--symbols", nargs="*", default=None, help="only these symbols")
    return parser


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
    refs = load_universe(args.universe)
    if args.symbols:
        wanted = {s.upper() for s in args.symbols}
        refs = [r for r in refs if r.symbol in wanted]
        if not refs:
            stream.write("no instruments match --symbols\n")
            return 2
    engine = engine_factory() if engine_factory else make_engine(Settings())
    providers = build_providers(refs, DataSettings(), provider_factory, out=stream)
    start = datetime.combine(args.since, datetime.min.time(), tzinfo=UTC)
    ingestor = Ingestor(providers, SqlBarStore(engine), clock or SystemClock(), start)
    reports = ingestor.run(refs, Timeframe(args.timeframe))
    stream.write(format_reports(reports))
    return 0 if all(r.ok for r in reports) else 1


if __name__ == "__main__":  # pragma: no cover - thin wrapper, main() is tested
    sys.exit(main())
