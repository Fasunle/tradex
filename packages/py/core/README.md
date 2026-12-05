# tradex-core

Building blocks every other package uses. **Depends on nothing else in Tradex** (enforced by import-linter).

| Module | What it does |
|---|---|
| `settings.py` | Env config (`TRADEX_` prefix). Paper by default; `live` refuses to load without `TRADEX_LIVE_TRADING_CONFIRMED=true`. Secrets are `SecretStr` |
| `logging.py` | JSON logs with automatic secret redaction (URL credentials, API keys, tokens, bearer headers) |
| `clock.py` | `SystemClock` and `FixedClock` (UTC only, never goes backwards). Code never calls `datetime.now()` directly |
| `money.py` | **Money path.** `Money` and `Quantity`: exact `Decimal`, floats rejected, cross-currency math raises, rounding always toward less risk |
| `audit.py` | Hash chain for the tamper-evident audit log |

Coverage: ≥ 80% package-wide, ≥ 95% for `money.py` (currently 100%), with property-based tests for every money invariant.
