"""Backfill job: universe -> providers -> QA -> store (spec 002)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TextIO

from tradex_core.market import InstrumentRef
from tradex_data.adapters.alpaca import VENUE as ALPACA
from tradex_data.adapters.alpaca import AlpacaMarketData
from tradex_data.adapters.ccxt_crypto import CcxtCryptoData
from tradex_data.config import DataSettings
from tradex_data.ingest import IngestReport
from tradex_data.provider import BarProvider, ConfigurationError

ProviderFactory = Callable[[str, DataSettings], BarProvider]


def default_provider(venue: str, settings: DataSettings) -> BarProvider:
    """Alpaca for US stocks; any other venue is a CCXT crypto exchange (public data)."""
    if venue == ALPACA:
        return AlpacaMarketData.from_settings(settings)
    return CcxtCryptoData.for_venue(venue)


def build_providers(
    refs: Iterable[InstrumentRef],
    settings: DataSettings,
    factory: ProviderFactory = default_provider,
    out: TextIO | None = None,
) -> dict[str, BarProvider]:
    """One provider per venue. A venue that isn't configured is skipped with a warning; its
    instruments then fail individually in the report instead of aborting the whole run."""
    providers: dict[str, BarProvider] = {}
    for venue in sorted({r.venue for r in refs}):
        try:
            providers[venue] = factory(venue, settings)
        except ConfigurationError as exc:
            if out is not None:
                out.write(f"warning: skipping venue {venue}: {exc}\n")
    return providers


def format_reports(reports: list[IngestReport]) -> str:
    lines = [f"{'instrument':<22} {'fetched':>8} {'stored':>7} {'rejected':>8} {'warn':>5}  note"]
    for r in reports:
        if r.error is not None:
            note = f"FAILED {r.error}"
        else:
            note = f"full refresh ({r.refresh_reason})" if r.full_refresh else ""
        warnings = sum(1 for i in r.issues if i.severity == "warning")
        lines.append(
            f"{r.ref!s:<22} {r.fetched:>8} {r.stored:>7} {r.rejected:>8} {warnings:>5}  {note}"
        )
    failed = sum(1 for r in reports if not r.ok)
    lines.append(f"{len(reports)} instruments, {failed} failed")
    return "\n".join(lines) + "\n"
