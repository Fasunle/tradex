"""Data QA: bad bars never reach storage or strategies (spec 002).

Errors block the bar (it is dropped). Warnings are reported but the bar is kept, because the
condition can be real (a holiday gap, a genuine 30% move).
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from tradex_core.market import AssetClass, Bar, Timeframe


class Severity(enum.StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class Issue:
    rule: str
    severity: Severity
    message: str
    ts: datetime | None = None


@dataclass(frozen=True, slots=True)
class QAConfig:
    max_move: dict[AssetClass, Decimal] = field(
        default_factory=lambda: {
            AssetClass.EQUITY: Decimal("0.4"),
            AssetClass.CRYPTO: Decimal("0.5"),
            AssetClass.FX: Decimal("0.1"),
        }
    )
    # Weekdays an equity daily series may skip silently (exchange holidays, e.g. Christmas).
    max_missing_equity_days: int = 2
    # Bars without a new one before the series counts as stale (equity daily adds the weekend).
    stale_after_bars: int = 3


@dataclass(frozen=True, slots=True)
class QAReport:
    accepted: list[Bar]
    issues: list[Issue]

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.WARNING]


def validate_bars(
    bars: list[Bar],
    asset_class: AssetClass,
    timeframe: Timeframe,
    *,
    config: QAConfig | None = None,
    now: datetime | None = None,
) -> QAReport:
    """Validate a series. Input order doesn't matter; ``accepted`` is sorted by time."""
    cfg = config or QAConfig()
    issues: list[Issue] = []
    accepted: list[Bar] = []
    seen: set[datetime] = set()
    for bar in sorted(bars, key=lambda b: b.ts):
        problem = _bar_error(bar)
        if problem is None and bar.ts in seen:
            problem = ("duplicate", "duplicate timestamp")
        if problem is not None:
            issues.append(Issue(problem[0], Severity.ERROR, problem[1], bar.ts))
            continue
        if accepted:
            issues.extend(_continuity(accepted[-1], bar, asset_class, timeframe, cfg))
        seen.add(bar.ts)
        accepted.append(bar)
    if now is not None and accepted:
        issue = _staleness(accepted[-1], asset_class, timeframe, cfg, now)
        if issue is not None:
            issues.append(issue)
    return QAReport(accepted, issues)


def _bar_error(bar: Bar) -> tuple[str, str] | None:
    prices = (bar.open, bar.high, bar.low, bar.close)
    if min(prices) <= 0:
        return ("non_positive_price", "price <= 0")
    if bar.volume < 0:
        return ("negative_volume", "volume < 0")
    if bar.high < max(bar.open, bar.close, bar.low) or bar.low > min(bar.open, bar.close):
        return ("ohlc_inconsistent", "high/low do not bound open/close")
    return None


def _continuity(
    prev: Bar, bar: Bar, asset_class: AssetClass, timeframe: Timeframe, cfg: QAConfig
) -> list[Issue]:
    issues: list[Issue] = []
    move = abs(bar.close / prev.close - 1)
    if move > cfg.max_move[asset_class]:
        issues.append(
            Issue("outlier_move", Severity.WARNING, f"close moved {move:.1%} in one bar", bar.ts)
        )
    missing = _missing_bars(prev.ts, bar.ts, asset_class, timeframe)
    allowed = (
        cfg.max_missing_equity_days
        if asset_class is AssetClass.EQUITY and timeframe is Timeframe.D1
        else 0
    )
    if missing > allowed:
        issues.append(Issue("gap", Severity.WARNING, f"{missing} bar(s) missing", bar.ts))
    return issues


def _missing_bars(
    prev: datetime, cur: datetime, asset_class: AssetClass, timeframe: Timeframe
) -> int:
    if asset_class is not AssetClass.EQUITY:
        return int((cur - prev) / timeframe.step) - 1  # crypto/FX: continuous
    if timeframe is Timeframe.D1:
        return _weekdays_between(prev, cur)
    if prev.date() != cur.date():
        return 0  # equity intraday: overnight/weekend breaks are normal
    return int((cur - prev) / timeframe.step) - 1


def _weekdays_between(prev: datetime, cur: datetime) -> int:
    """Weekdays strictly between two dates."""
    count = 0
    day = prev.date() + timedelta(days=1)
    while day < cur.date():
        if day.weekday() < 5:  # noqa: PLR2004 - Mon..Fri
            count += 1
        day += timedelta(days=1)
    return count


def _staleness(
    last: Bar, asset_class: AssetClass, timeframe: Timeframe, cfg: QAConfig, now: datetime
) -> Issue | None:
    limit = timeframe.step * cfg.stale_after_bars
    if asset_class is AssetClass.EQUITY:
        limit += timedelta(days=2)  # weekends
    age = now - last.ts
    if age > limit:
        return Issue("stale", Severity.WARNING, f"latest bar is {age} old", last.ts)
    return None
