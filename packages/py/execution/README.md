# tradex-execution

Orders, the OMS, broker adapters and reconciliation (spec 008). **Money path:** ≥ 95% coverage, ≥ 85% mutation score, Decimal only (a test fails on any `float(` in the package), mypy strict. Imports core, risk and capital only; the research (LLM) side can never import it.

| Module | What |
|---|---|
| `model` | `OrderRequest` (validated: entries are buys with a risk-gate reservation, exits/stops are sells), `Order`, `Fill`, `OrderStatus`, broker views, `KeyPermissions` |
| `state` | The order state machine: forward-only transitions, fills can't exceed the order, duplicate fill ids ignored, late fills after a cancel still counted |
| `orders` | Deterministic client order ids, `build_entry` (buy limit within a price band, stop attached), `build_exit` (never more than held), `build_protective_stop` |
| `broker` | The `Broker` interface, its errors, and `check_key_permissions` (refuses keys that can withdraw) |
| `oms` | `OrderManager`: idempotent submit, query-before-retry, risk-gate commit/release, rate limiting, one working entry per bot and instrument, protective stops, one sell at a time (an exit cancels the resting stop first), restart recovery |
| `reconcile` | `Reconciler`: positions (halt entries on a mismatch above one lot step) and cash (external deposits/withdrawals fed to `CapitalBook`) |
| `supervisor` | `BotSupervisor`: bots run concurrently; one that raises is halted alone; resume needs a written reason |
| `positions` | What each bot holds (quantity, cost, stop, working sells) and its P&L, from our own orders |
| `loss_guard` | `LossGuard` (spec 015): each bot's daily and maximum loss, positions below their stop, lapsed stops |
| `fees` | Fees taken in the coin (spec 020): `match_fees` accepts a difference with the account only if it is the published fee on those fills, rounded the way a venue can round; `after_fee` is the least a buy can leave |
| `ratelimit` | `TokenBucket` per venue |
| `simulated` | `SimulatedBroker`: deterministic fills from a price feed, partial fills, brackets, injectable failures and lost responses |
| `alpaca` | `AlpacaBroker`: Alpaca Trading API v2, **paper by default**; a live URL is refused unless `live=True` |
| `testing` | Test doubles (`FakeGate`, `RecordingEvents`, `StepClock`, `Rig`) |

## How an order flows
1. The risk gate approves a `Decision` and holds a reservation.
2. `build_entry` turns it into an `OrderRequest` with a client id derived from (bot, instrument, intent, reservation).
3. `OrderManager.submit` stores it, then sends it once. If the response is lost, it **queries the broker by client id** before any retry and never resubmits blind. If the outcome is still unknown, the order stays `submitted` and the reservation stays held (fail closed) until a later sync settles it.
4. `OrderManager.sync()` (timer + after restarts) refreshes open orders, pulls fills, commits the reservation on a fill or releases it on reject/cancel/expiry (exactly once), and makes sure every filled entry has a stop. Bracket legs are adopted on stock venues; on crypto the OMS places a stop-limit and emits `unprotected` until it's in place.
5. `Reconciler.run()` compares our positions and cash with the broker's and halts new entries (`reconciliation` breaker, manual reset with a reason) on any mismatch.

## Known limits
- Partial fills: the reservation is resolved once, when the order finishes. While it fills, exposure is counted at the full reserved size (conservative).
- Coin fees assume Alpaca's lowest volume tier (0.25% taker, 0.15% maker). In a lower-fee tier (over $100,000 in 30 days) the fee doesn't match, so entries halt until the tier is added to `fees.py`. A second buy of a coin is refused while the first one's fee isn't booked; `coin_fee_unsettled` says so if that lasts.
- A crypto sell under $10 that the broker refused isn't repeated for an hour. What's left still counts as a position, so it takes one of the bot's places.
- The dollar fee on crypto sells is not booked yet: P&L is too high by about 0.25% of each sale, and once the unbooked fees pass $1 reconciliation records them as a withdrawal. See spec 021 (draft).
- `AlpacaBroker.key_permissions` assumes Trading API keys can't withdraw (Alpaca has no withdrawal endpoint for them). Confirm in the first paper session.
- Fills are polled (account activities). Streaming comes later.

Persistence (Postgres tables `orders`, `fills`, `external_transfers`, capital ledger) and wiring live in `apps/engine` (`execution_store`, `execution_wiring`).
