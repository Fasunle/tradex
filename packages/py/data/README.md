# tradex-data

Market data, macro data and filings for Tradex (spec [002](../../../ai-docs/specs/002-data-layer.md)). It reads external data and validates it. It never stores data (that's `tradex-db`) and never trades.

```
src/tradex_data/
├─ provider.py          BarProvider protocol + typed errors (ProviderError, RateLimitedError, ConfigurationError)
├─ http.py              HttpClient: timeouts, retry with backoff on 429/5xx, JSON floats parsed as Decimal
├─ config.py            DataSettings (TRADEX_ALPACA_*, TRADEX_FRED_API_KEY, TRADEX_SEC_USER_AGENT)
├─ adapters/
│  ├─ alpaca.py         US stocks (adjusted, keys needed) + crypto bars (no keys); crypto rules via trading API
│  ├─ ccxt_crypto.py    crypto OHLCV via CCXT public endpoints (exchanges are DNS-blocked on our network today)
│  ├─ fred.py           FRED series observations ("." -> None)
│  └─ edgar.py          SEC ticker -> CIK, recent 10-K/10-Q/8-K, <= 10 req/s throttle
├─ qa.py                validate_bars(): errors block a bar, warnings are reported
├─ universe.py          load_universe() from a versioned YAML file
├─ universe.yaml        default universe: liquid US ETFs + large caps (alpaca), BTC/ETH/SOL (alpaca)
└─ ingest.py            Ingestor: backfill, incremental with overlap, re-adjustment refresh
```

## Rules
- **Decimal end to end.** Alpaca JSON is parsed straight to `Decimal`. CCXT floats are converted once with `Decimal(str(x))`. `Bar` rejects floats.
- **Untrusted input.** Missing or malformed fields raise `ProviderError`, never a crash later. QA runs before anything is stored.
- **Secrets.** Keys are `SecretStr` and never logged. The FRED key travels in the query string; error messages only include the path, and the JSON log formatter redacts `api_key=`.
- **Bars don't need trading rules.** If the provider can't supply rules (no keys), bars are still stored and the instrument has NULL rules = **not tradable** until the venue provides them. Rules are never guessed.
- **Only closed bars are stored.** A bar still forming would otherwise look like a re-adjustment on the next run.

## Data QA
| Rule | Severity |
|---|---|
| non-positive price, negative volume, high/low not bounding open/close, duplicate timestamp | error (bar dropped) |
| outlier close-to-close move (40% equity, 50% crypto, 10% FX) | warning |
| gap: equity daily skips weekends and up to 2 weekdays (holidays); equity intraday ignores overnight; crypto/FX continuous | warning |
| stale: no new bar for 3 bars (plus 2 days for equities) | warning |

## Ingest flow
No stored bars: fetch from `backfill_start`. Otherwise fetch from `latest - 5 bars`. If any overlapping close differs from what's stored, the vendor re-adjusted history (split/dividend), so the full history is fetched again (`full_refresh` in the report). Then QA, then upsert. `Ingestor.run()` isolates failures per instrument.

## Tests
`uv run pytest packages/py/data`. All HTTP is mocked (`httpx.MockTransport`) and the exchange is a fake. No network.
