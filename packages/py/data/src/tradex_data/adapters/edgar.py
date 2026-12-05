"""SEC EDGAR filings (https://www.sec.gov/os/accessing-edgar-data).

Fair-access rules: a declared User-Agent with a contact address, and at most 10 requests per
second. The User-Agent comes from settings (the user's own contact; never hard-coded).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from tradex_data.config import DataSettings
from tradex_data.http import HttpClient
from tradex_data.provider import ConfigurationError, ProviderError

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
DATA_URL = "https://data.sec.gov"
DEFAULT_FORMS = frozenset({"10-K", "10-Q", "8-K"})
MIN_INTERVAL = 0.1  # seconds between requests -> <= 10 requests/second


@dataclass(frozen=True, slots=True)
class Filing:
    cik: str
    form: str
    accession_number: str
    filed: date
    primary_document: str

    @property
    def url(self) -> str:
        accession = self.accession_number.replace("-", "")
        return (
            f"https://www.sec.gov/Archives/edgar/data/{int(self.cik)}/{accession}/"
            f"{self.primary_document}"
        )


class Throttle:
    """Keeps at least ``interval`` seconds between calls."""

    def __init__(
        self,
        interval: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._interval = interval
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None

    def wait(self) -> None:
        now = self._clock()
        if self._last is not None:
            remaining = self._interval - (now - self._last)
            if remaining > 0:
                self._sleep(remaining)
                now += remaining
        self._last = now


class EdgarClient:
    def __init__(self, http: HttpClient, throttle: Throttle | None = None) -> None:
        self._http = http
        self._throttle = throttle or Throttle(MIN_INTERVAL)
        self._ciks: dict[str, str] | None = None

    @classmethod
    def from_settings(cls, settings: DataSettings, **http_kwargs: Any) -> EdgarClient:
        if settings.sec_user_agent is None:
            raise ConfigurationError(
                "SEC User-Agent missing: set TRADEX_SEC_USER_AGENT (name + contact email)"
            )
        headers = {"User-Agent": settings.sec_user_agent.get_secret_value()}
        return cls(HttpClient(DATA_URL, headers=headers, **http_kwargs))

    def _get(self, url: str) -> Any:
        self._throttle.wait()
        return self._http.get_json(url)

    def cik_for(self, ticker: str) -> str:
        """Zero-padded 10-digit CIK for a ticker."""
        if self._ciks is None:
            payload = self._get(TICKERS_URL)
            try:
                self._ciks = {
                    str(row["ticker"]).upper(): f"{int(row['cik_str']):010d}"
                    for row in payload.values()
                }
            except (AttributeError, KeyError, TypeError, ValueError) as exc:
                raise ProviderError("malformed SEC ticker map") from exc
        try:
            return self._ciks[ticker.upper()]
        except KeyError as exc:
            raise ProviderError(f"unknown ticker for SEC: {ticker}") from exc

    def recent_filings(
        self, ticker: str, forms: Iterable[str] = DEFAULT_FORMS, since: date | None = None
    ) -> list[Filing]:
        """Most recent filings (newest first) of the given forms."""
        cik = self.cik_for(ticker)
        payload = self._get(f"/submissions/CIK{cik}.json")
        wanted = set(forms)
        try:
            recent = payload["filings"]["recent"]
            rows = zip(
                recent["form"],
                recent["accessionNumber"],
                recent["filingDate"],
                recent["primaryDocument"],
                strict=True,
            )
            filings = [
                Filing(cik, form, acc, date.fromisoformat(filed), doc)
                for form, acc, filed, doc in rows
                if form in wanted
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError(f"malformed SEC submissions for {ticker}") from exc
        return [f for f in filings if since is None or f.filed >= since]
