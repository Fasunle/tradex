import json
from datetime import date

import httpx
import pytest
from pydantic import SecretStr

from tradex_data.adapters.edgar import TICKERS_URL, EdgarClient, Filing, Throttle
from tradex_data.config import DataSettings
from tradex_data.http import HttpClient
from tradex_data.provider import ConfigurationError, ProviderError

TICKERS = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}
SUBMISSIONS = {
    "filings": {
        "recent": {
            "form": ["8-K", "4", "10-Q", "10-K"],
            "accessionNumber": ["0000320193-26-000010", "a", "0000320193-26-000005", "b"],
            "filingDate": ["2026-02-01", "2026-01-20", "2026-01-30", "2025-11-01"],
            "primaryDocument": ["x8k.htm", "f4.xml", "q.htm", "k.htm"],
        }
    }
}


class NoWait(Throttle):
    def __init__(self) -> None:
        super().__init__(0)
        self.calls = 0

    def wait(self) -> None:
        self.calls += 1


def client(
    routes: dict[str, object], seen: list[httpx.Request], throttle: Throttle | None = None
) -> EdgarClient:
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        key = str(req.url) if str(req.url) == TICKERS_URL else req.url.path
        return httpx.Response(200, text=json.dumps(routes[key]))

    http = HttpClient("https://data.sec.gov", transport=httpx.MockTransport(handler))
    return EdgarClient(http, throttle or NoWait())


def test_cik_lookup_is_cached_and_padded() -> None:
    seen: list[httpx.Request] = []
    c = client({TICKERS_URL: TICKERS}, seen)
    assert c.cik_for("aapl") == "0000320193"
    assert c.cik_for("AAPL") == "0000320193"
    assert len(seen) == 1
    with pytest.raises(ProviderError, match="unknown ticker"):
        c.cik_for("ZZZZ")


def test_malformed_ticker_map() -> None:
    with pytest.raises(ProviderError, match="ticker map"):
        client({TICKERS_URL: {"0": {"ticker": "AAPL"}}}, []).cik_for("AAPL")


def test_recent_filings_filters_forms_and_date() -> None:
    seen: list[httpx.Request] = []
    throttle = NoWait()
    routes = {TICKERS_URL: TICKERS, "/submissions/CIK0000320193.json": SUBMISSIONS}
    c = client(routes, seen, throttle)
    filings = c.recent_filings("AAPL")
    assert [f.form for f in filings] == ["8-K", "10-Q", "10-K"]
    assert filings[0].url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000010/x8k.htm"
    )
    assert [f.form for f in c.recent_filings("AAPL", since=date(2026, 1, 15))] == ["8-K", "10-Q"]
    assert c.recent_filings("AAPL", forms={"4"}) == [
        Filing("0000320193", "4", "a", date(2026, 1, 20), "f4.xml")
    ]
    assert throttle.calls == len(seen) == 4


def test_malformed_submissions() -> None:
    routes = {
        TICKERS_URL: TICKERS,
        "/submissions/CIK0000320193.json": {"filings": {"recent": {"form": ["8-K"]}}},
    }
    with pytest.raises(ProviderError, match="submissions"):
        client(routes, []).recent_filings("AAPL")


def test_throttle_spaces_calls() -> None:
    now = [0.0]
    slept: list[float] = []

    def sleep(s: float) -> None:
        slept.append(s)
        now[0] += s

    t = Throttle(0.1, clock=lambda: now[0], sleep=sleep)
    t.wait()  # first call never waits
    now[0] += 0.03
    t.wait()
    now[0] += 0.5
    t.wait()  # enough time passed
    assert slept == [pytest.approx(0.07)]


def test_from_settings_requires_user_agent() -> None:
    with pytest.raises(ConfigurationError, match="User-Agent"):
        EdgarClient.from_settings(DataSettings(_env_file=None))
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, text=json.dumps(TICKERS))

    settings = DataSettings(_env_file=None, sec_user_agent=SecretStr("Tradex test ops@example.com"))
    c = EdgarClient.from_settings(settings, transport=httpx.MockTransport(handler))
    c.cik_for("AAPL")
    assert seen[0].headers["User-Agent"] == "Tradex test ops@example.com"
