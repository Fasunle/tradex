# 008 — Execution & order management (OMS)

Status: approved by the user 2026-12-05 · Owner: Claude · Date: 2026-12-05 · **Money path: yes** (doc 10 §2a)

## Goal
Day 8 of doc 06. Turn an approved risk decision into a broker order exactly once, track it to a fill, keep our books equal to the broker's, and stop trading the moment anything doesn't add up. Paper (Alpaca paper + a simulated broker) only. Live stays off behind two flags and your explicit approval.

## Acceptance criteria
### Orders (`tradex_execution`, new package, money path)
- [x] An order can only be created from an approved `Decision` that holds a risk-gate reservation (no reservation, no order). Long-only, no margin, no shorting: a sell can never exceed the held quantity.
- [x] **Idempotent client order IDs:** deterministic from (bot, instrument, intent, decision/reservation id). Submitting the same order twice never sends a second broker request. After a timeout or an unknown result, the OMS **queries the broker by client order ID before any retry**.
- [x] Order types: **limit with a price band** (buy limit ≤ last × (1 + band), default 0.5% stocks / 1% crypto) and an **attached stop-loss** (bracket on Alpaca stocks; for crypto, where Alpaca has no brackets, a separate stop order placed right after the entry fill, and the position is flagged "unprotected" until it is acknowledged). Prices rounded with the risk-reducing helpers (buy limits down, stops toward entry), quantities rounded down to the lot.
- [x] **Order state machine:** new → submitted → accepted → partially filled → filled / cancelled / rejected / expired. Illegal transitions raise; fills can't exceed the order quantity; duplicate fill events (same fill id) are ignored.
- [x] **Risk-gate integration:** fill → `commit` the filled part; reject/cancel/expire → `release` the unfilled rest; every broker error → `record_error` (the error breaker halts after N consecutive errors); success → `record_success`.
- [x] **Order-rate limits:** token bucket per venue (Alpaca: well under 200 requests/min) plus the hard cap on orders per minute; an OMS queue with exponential backoff on 429/5xx. Duplicate-order protection: one open entry order per (bot, instrument).
- [x] **Async workers** per venue and per bot. An exception in one bot pauses that bot (status `halted`, alert event) and doesn't affect the others.

### Brokers
- [x] `Broker` interface: `submit`, `cancel`, `get_order(client_id)`, `open_orders`, `positions`, `account`, `fills(since)`, `key_permissions`.
- [x] `SimulatedBroker`: deterministic fills from a price feed (limit/stop logic, partial fills, rejections, injectable failures and latency). Used by unit tests, paper-offline and the Day 9 end-to-end test.
- [x] `AlpacaBroker` (paper endpoint by default): orders with `client_order_id`, bracket orders for stocks, fills via the account activities endpoint (polling; streaming later), recorded HTTP fixtures in tests (no live network).
- [x] **Key permission check at startup:** refuse to run if a key can withdraw or if permissions can't be determined for a live key. Alpaca *Trading API* keys have no transfer/withdrawal endpoints (to be confirmed in the first paper session; the check also refuses a key whose account reports a transfer capability).

### Reconciliation & safety
- [x] **Position reconciliation** every N minutes (default 5 in market hours, also after every fill batch): internal positions (from our fills) vs broker positions per instrument. Any mismatch above one lot step → **halt new entries** (new breaker kind `reconciliation`, manual reset with a written reason), alert event; exits stay allowed.
- [x] **Balance reconciliation:** broker cash/equity vs our expected value; the difference that isn't explained by fills/fees is classified as an external deposit or withdrawal and fed to `CapitalBook` (deposit → vault; withdrawal → `withdrawal()`, which lowers trading capital and alerts if bigger than the vault). Unexplained small drift (≤ $1) is logged, larger drift halts entries.
- [x] **Fail closed:** stale broker data, unknown order status after retries, or a broker that's down → no new entries; open protective stops stay at the broker.
- [x] **Feature flags:** `TRADEX_EXECUTION_LIVE_ENABLED` (default false). A live broker can only be built when `TRADEX_TRADING_MODE=live` + `TRADEX_LIVE_TRADING_CONFIRMED=true` + this flag, and you'll be asked before any of these is switched on.

### Persistence (migration 0005)
- [x] `orders` (client order id **unique**, bot, instrument, side, qty, limit, stop, status, broker id, reservation id, timestamps), `fills` (fill id **unique**, order, qty, price, fee, time), `positions` view derived from fills, `capital_ledger` writes from `CapitalBook` (table exists since 0001; append-only trigger already enforced), `external_transfers`.
- [x] Restart safety: on startup the OMS reloads open orders and re-queries the broker for each before doing anything else.

### Quality (money-path bar)
- [x] Coverage ≥ 95% line + branch for `execution`; mypy strict; mutation testing ≥ 85% (CI job extended to `execution`; the score is measured in CI on Linux).
- [x] Property tests (hypothesis): random event sequences (submit/ack/partial/fill/cancel/reject/duplicate/out-of-order) never produce filled > ordered, never a negative position, never a second broker submit for one client id, and committed + released = reserved for every terminal order. Random reconciliation inputs: any mismatch above tolerance always halts entries.

## Design
```
tradex_core ← tradex_risk ← tradex_execution (orders, OMS, brokers, reconciliation, rate limits)
                tradex_capital ↗ (balance reconciliation feeds CapitalBook)
tradex_engine → tradex_execution + tradex_db (stores) + settings (wiring, workers)
```
- Pure state machine and OMS logic over ports (`Broker`, `OrderStore`, `Clock`, `EventSink`); `asyncio` workers in the engine.
- All amounts `Decimal`; no floats anywhere in the package (enforced by a test that scans for `float(`).
- Import contracts: `tradex_execution` may import core, risk and capital only; nothing imports execution except the engine and API; `tradex_research` can never import it (already forbidden).

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| Retry after a timeout sends a second order | Double position | Deterministic client IDs; query-before-retry; unique constraint in the DB; property test |
| Order without a risk check | Oversized position | Orders only from approved decisions with a reservation; no other constructor |
| Fill events lost or duplicated | Books ≠ broker, wrong sizing | Fill ids unique; reconciliation halts on mismatch |
| Fat-finger price | Bad fill | Limit with a price band around a fresh last price; stale price rejects |
| Stop never placed (crypto) | Unlimited loss on one position | Stop placed right after the fill; "unprotected" flag; alert; reconciliation checks open stops |
| Broker down / unknown order state | Unmanaged orders | Fail closed for entries; stops live at the broker; restart re-queries open orders |
| Key with withdrawal rights | Funds stolen if leaked | Startup permission check refuses to run |
| External withdrawal not noticed | Trading money that isn't there | Balance reconciliation lowers trading capital and alerts |
| Accidental live trading | Real money at risk | Live needs three settings + your approval; paper endpoint by default |

## Risks & security
Broker keys stay in the environment / secret store (`SecretStr`), never logged; the research package (LLM side) can't import execution; rate limits protect against loops that hammer the broker.

## Test plan
State machine and OMS unit tests with the simulated broker; property tests above; Alpaca adapter against recorded HTTP fixtures; reconciliation tests (positions, balances, deposits, withdrawals bigger than the vault); worker isolation test (one bot raises, others keep trading); restart test; flag tests (live refused without all three settings).

## Docs to update
Package README, engine README, CHANGELOG, `.env.example`, doc 08 checklist cross-reference, progress note.

## Out of scope
IBKR and other venues (weeks 3–4), streaming fills (polling first), the orchestrator and approval queue (Day 9), API/dashboard (Days 10–12), forex.

## Implementation notes (2026-12-05)
- **Where things live:** pure logic in `packages/py/execution`; SQL stores and wiring in `apps/engine` (`execution_store`, `execution_wiring`), because execution may not import `tradex_db` and `tradex_db` may not import execution.
- **Unknown outcomes:** after a lost response the OMS queries by client id. If every query fails too, the order is left `submitted` with the reservation held (fail closed). A later sync settles it. If the broker still doesn't know the order after 2 minutes, it is rejected and the reservation released.
- **Cancel during an outage:** `cancel()` returns `False`, counts a broker error and emits `cancel_failed`; the order stays open (found by the property test, regression test added).
- **Reservations and partial fills:** resolved once when the order finishes (commit if filled, else release). While an order fills, exposure counts the full reserved size (conservative).
- **Stops:** stock entries carry an Alpaca OTO stop-loss leg, adopted under the alias `<entry id>-sl`. Crypto entries get an OMS-placed stop-limit (limit one band below the stop) once the entry stops filling; until then `unprotected` is emitted each sync.
- **Reconciliation:** positions compare within one lot step; cash compares broker cash with the first baseline plus our fills' cash effect; a difference above $1 is booked as an external transfer and stored (`external_transfers`).
- **Capital ledger:** `SqlLedgerStore` appends movement groups (`seq`, `occurred_at` since 0005) and rebuilds a `Ledger` on start-up. Sweep high-water marks are not persisted yet (sweeps aren't scheduled before Day 9).
- **Rate limits:** `TokenBucket(rate, burst)` per venue in front of every submit; a submit that can't get a slot within `max_wait_seconds` is rejected locally (never sent) and its reservation released.
- **Tests:** 74 in `execution` (state machine, orders, OMS, reconciliation incl. a hypothesis property, supervisor, Alpaca over `httpx.MockTransport`, a random-event property test, the no-float scan) and 10 engine tests (SQL stores incl. restart, broker factory flags, broker check, CLI).
