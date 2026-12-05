"""Backfill and incremental updates: provider -> QA -> store (spec 002).

Per instrument: the first run fetches from ``backfill_start``. Later runs fetch from the latest
stored bar minus an overlap window. If an overlapping close changed, the vendor re-adjusted
history (split/dividend), so the full history is fetched again. Only closed bars are stored, so a
bar that is still forming never looks like a re-adjustment.

Bars don't depend on trading rules: if the provider can't supply them (missing keys), bars are
still stored and the instrument is registered without rules, which makes it untradable until the
rules are known (fail closed, spec 002 change 1).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from tradex_core.clock import Clock
from tradex_core.market import Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_data.provider import BarProvider, ConfigurationError, DataError
from tradex_data.qa import Issue, QAConfig, Severity, validate_bars

DEFAULT_OVERLAP_BARS = 5


class BarStore(Protocol):
    """Persistence the ingestor needs. ``tradex_db.SqlBarStore`` implements it."""

    def ensure_instrument(self, ref: InstrumentRef, spec: InstrumentSpec | None) -> None:
        """Register the instrument; ``spec=None`` means rules unknown (keep any stored ones)."""
        ...

    def latest_ts(self, ref: InstrumentRef, timeframe: Timeframe) -> datetime | None: ...

    def read_bars(
        self, ref: InstrumentRef, timeframe: Timeframe, start: datetime, end: datetime
    ) -> list[Bar]: ...

    def upsert_bars(self, ref: InstrumentRef, timeframe: Timeframe, bars: list[Bar]) -> int: ...


@dataclass(frozen=True, slots=True)
class IngestReport:
    ref: InstrumentRef
    timeframe: Timeframe
    fetched: int = 0
    stored: int = 0
    rejected: int = 0
    full_refresh: bool = False
    refresh_reason: str | None = None  # "requested" or "history re-adjusted"
    issues: list[Issue] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


class Ingestor:
    def __init__(
        self,
        providers: Mapping[str, BarProvider],
        store: BarStore,
        clock: Clock,
        backfill_start: datetime,
        *,
        overlap_bars: int = DEFAULT_OVERLAP_BARS,
        qa_config: QAConfig | None = None,
        full_refresh: bool = False,
    ) -> None:
        """``full_refresh=True`` re-downloads from ``backfill_start`` even when bars are stored,
        e.g. to extend history further back."""
        if backfill_start.tzinfo is None:
            raise ValueError("backfill_start must be timezone-aware")
        if overlap_bars < 1:
            raise ValueError("overlap_bars must be >= 1")
        self._providers = providers
        self._store = store
        self._clock = clock
        self._backfill_start = backfill_start
        self._overlap = overlap_bars
        self._qa = qa_config
        self._force_full = full_refresh

    def run(self, refs: Iterable[InstrumentRef], timeframe: Timeframe) -> list[IngestReport]:
        """Ingest every instrument; one failing vendor doesn't stop the others."""
        reports = []
        for ref in refs:
            try:
                reports.append(self.ingest(ref, timeframe))
            except DataError as exc:
                reports.append(IngestReport(ref, timeframe, error=f"{type(exc).__name__}: {exc}"))
        return reports

    def ingest(self, ref: InstrumentRef, timeframe: Timeframe) -> IngestReport:
        provider = self._providers.get(ref.venue)
        if provider is None:
            raise ConfigurationError(f"no data provider for venue {ref.venue!r}")
        spec, rules_issue = self._trading_rules(provider, ref)
        self._store.ensure_instrument(ref, spec)
        now = self._clock.now()
        latest = self._store.latest_ts(ref, timeframe)

        full_refresh = self._force_full and latest is not None
        reason = "requested" if full_refresh else None
        if latest is None or self._force_full:
            bars = self._fetch_closed(provider, ref, timeframe, self._backfill_start, now)
        else:
            start = latest - timeframe.step * self._overlap
            bars = self._fetch_closed(provider, ref, timeframe, start, now)
            if self._history_changed(ref, timeframe, bars, start, latest):
                full_refresh = True
                reason = "history re-adjusted"
                bars = self._fetch_closed(provider, ref, timeframe, self._backfill_start, now)

        report = validate_bars(bars, ref.asset_class, timeframe, config=self._qa, now=now)
        stored = self._store.upsert_bars(ref, timeframe, report.accepted)
        issues = report.issues if rules_issue is None else [rules_issue, *report.issues]
        return IngestReport(
            ref,
            timeframe,
            fetched=len(bars),
            stored=stored,
            rejected=len(bars) - len(report.accepted),
            full_refresh=full_refresh,
            refresh_reason=reason,
            issues=issues,
        )

    @staticmethod
    def _trading_rules(
        provider: BarProvider, ref: InstrumentRef
    ) -> tuple[InstrumentSpec | None, Issue | None]:
        try:
            return provider.instrument_spec(ref), None
        except ConfigurationError as exc:
            return None, Issue("no_trading_rules", Severity.WARNING, str(exc))

    @staticmethod
    def _fetch_closed(
        provider: BarProvider,
        ref: InstrumentRef,
        timeframe: Timeframe,
        start: datetime,
        now: datetime,
    ) -> list[Bar]:
        bars = provider.fetch_bars(ref, timeframe, start, now)
        return [b for b in bars if b.ts + timeframe.step <= now]

    def _history_changed(
        self,
        ref: InstrumentRef,
        timeframe: Timeframe,
        fetched: list[Bar],
        start: datetime,
        latest: datetime,
    ) -> bool:
        end = latest + timeframe.step  # read_bars' end is exclusive; include the latest bar
        stored = {b.ts: b.close for b in self._store.read_bars(ref, timeframe, start, end)}
        return any(b.ts in stored and stored[b.ts] != b.close for b in fetched)
