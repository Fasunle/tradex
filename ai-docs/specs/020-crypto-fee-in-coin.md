# 020 — Crypto fees taken in the coin

Status: approved 2026-12-31, built, waiting for the paper rehearsal · Owner: Kehinde · Date: 2026-12-31 · Money path: yes

## Goal
Every crypto buy on Alpaca must end up with a working stop loss and records that match the account. The first real test trade (2026-12-31) showed that neither happens today.

## What happened
The test bought 0.000391988 BTC at $51,023.54 (about $20, paper).

| Time (UTC) | Event | Cause |
|---|---|---|
| 08:19:06 | Bought 0.000391988. The account received 0.000391008 | Alpaca took its 0.25% fee in BTC |
| 08:19:11 | Stop loss refused: insufficient balance | **Bug 1:** we tried to sell what we bought, not what we received |
| 08:20:22 | The loss guard's replacement stop was refused | Bug 1 again |
| 08:20:22 | "The account holds no more BTC/USD". No sell was ever sent | **Bug 2:** the coin was looked up under the wrong name |
| after | The test ended as `failed`, so the loss guard stopped watching a position that still exists | **Bug 3** |

- **Bug 1, fee in the coin.** `AlpacaBroker.fills` reports a fee of 0, and everything downstream assumes held = filled. This is the risk spec 016 predicted. It affects every crypto trade of every bot.
- **Bug 2, coin names.** Alpaca lists positions as `BTCUSD`; we use `BTC/USD`. `AlpacaBroker` translates only the symbols it is given, and `engine_cli` gives it none. So reconciliation sees two mismatches for any coin held and halts entries, even with no fee, and the test's check for a coin nobody holds doesn't work. Unit tests passed because they supply the symbols.
- **Bug 3, abandoned position.** The test treats "nothing to sell at the broker" as finished even while our records show a holding.

## Acceptance criteria
- [x] After a crypto buy, the stop is accepted for the quantity received, rounded down to the lot step.
- [x] Our position equals the broker's within one lot step, so reconciliation doesn't halt.
- [x] Exits, flatten, the loss guard and the test trade sell the quantity received.
- [x] The engine recognises Alpaca's positions for every coin in the universe.
- [x] A difference the fee can't explain still halts entries, as now.
- [x] A test trade that leaves a holding ends as `stuck` (watched, can be retried), never `failed`.
- [x] The coin fee counts once in P&L and appears in fees (API, dashboard, exports).
- [ ] (tested; to be confirmed on the paper account) The position left by the 2026-12-31 test is repaired without editing the database by hand.

## Design
### Booking the fee (bug 1)
- `Order` gets `fee_quantity` (coin taken as a fee, default 0) and `held_quantity = filled_quantity - fee_quantity`. Filled quantity, notional and average price keep their meaning. Migration `0012` adds the column.
- Alpaca's fill has no fee field, and the separate `CFEE` record is posted at the end of the day without an order id ([docs](https://docs.alpaca.markets/docs/crypto-fees)). The stop can't wait for it. So the fee is **measured**: our quantity of the coin minus the broker's.
- The difference is booked only when all of these hold: crypto; the buy has finished and all its fills are booked; no other order of that coin has unbooked fills; and the difference equals Alpaca's published fee on exactly those fills (0.25% taker, then 0.15% maker once the order rests) in whole units of 0.000000001, rounded once or on every fill in the same direction.
- While a buy of a coin is open or its fee isn't booked, no other buy of that coin is sent. So each fee belongs to one buy and is never guessed.
- Anything else is not booked. It is retried on the next sync and reconciliation halts as today.
- **The stop never waits.** If the fee can't be measured yet, the stop is placed for filled × (1 − 0.25%), rounded down. That can leave at most the fee itself uncovered.
- The rates are constants in code: Alpaca's tier for up to $100,000 a month.
- `SimulatedBroker` gets a coin-fee option, so paper-offline and tests behave like Alpaca.

Everything that adds up holdings moves to `held_quantity`: `OrderManager._held`, `positions` and stops; `open_positions`; `bot_pnl`; the orchestrator snapshot; the runtime's average cost; `PaperTest`; API trades. `cash_effect` doesn't change, because the fee isn't cash. P&L already falls through the smaller holding, so the fee's dollar value is only displayed, never subtracted again.

### Coin names (bug 2)
The engine and `broker-check` pass the stored instruments' symbols to `build_broker`, and `symbols` becomes a required argument, so it can't be forgotten again.

### Test trade (bug 3)
- "Nothing to sell" while our records show a holding moves to `stuck`, not `failed`. The message states both quantities instead of guessing the reason.
- On start-up, a `failed` test that still has a holding becomes `stuck`.

### Repairing the current position
No special code. After the restart the names match and the difference (0.00000098) is within the limit, so the fee is booked; the test becomes `stuck`. You then reset the reconciliation breaker with a reason and press the test button again, which sells the rest.

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| **Today, unfixed** | Every crypto position has no stop: a loss far beyond the planned risk | This spec. No live crypto until it ships and a paper test passes |
| A real discrepancy is booked as a fee | Less than one unit (0.000000001) per fill | Must equal the published fee; each buy settles once; any other difference halts |
| Measured while a fill is missing | Wrong holding | Only when all fills are booked; negative or oversized differences are never booked |
| We sell more than we hold | Refused order, no stop | Quantity rounds down |
| Fee counted twice | Wrong P&L, early loss stop | Tests compare P&L with the broker's equity |

Property tests: held never exceeds filled; sells never exceed the quantity received; booked fees never exceed the limit; settling twice changes nothing; after settlement our position equals the broker's within one lot step; P&L equals the change in broker equity.

Rollback: a flag, `TRADEX_COIN_FEES_ENABLED`, on for paper and off for live until you turn it on. While it is off, live crypto entries are refused, because their stops would fail.

## Risks & security
- One observed trade backs the 0.25%. A higher fee is not booked and halts entries, which is the safe side.
- No new permissions, endpoints or secrets.

## As built (2026-12-31)
- **Tighter than first approved:** you asked for no room for a mistake of 0.0000001 BTC, so a difference must equal the published fee instead of only staying below it.
- **A fee that can't be judged yet** (the buy is still filling, or the broker can't be read): a difference no larger than that fee doesn't halt entries.
- **Remainders** below the venue's minimum order are ignored by the loss guard and the test trade. Trying to sell them would only be refused and count as broker errors.
- **Exits are capped at the bot's own holding** for every instrument, stocks included. A property test found that one bot's exit could sell another bot's position.
- **Known limit:** if the account wrongly shows zero coins just after a bot sold before its fee was known, a 0.15% fee can be booked as 0.25%. Reconciliation halts entries as soon as the account shows the coins.
- **Review findings fixed:** the loss guard uses only what was surely received; a sold entry's stop can't land on a later position; a new position doesn't inherit the stop of a sold one; exits below the venue's minimum aren't sent; time in trade restarts after a sale.
- **Speed:** a sync reads the order history a fixed number of times. With 400 past trades it went from 2,805 queries (18.7 s) to 5 (0.08 s).
- **`positions` view** and the state snapshot's average cost use the coins received.
- A refused stop is retried at once when the quantity changes, not a day later.
- **A fee can be zero.** A very small buy's fee rounds to nothing, so "settled" is stored on its own (`orders.fee_settled`), not read from a fee above 0.
- **Small sells:** if the broker refuses a crypto sell under $10, the same or less isn't sent again for an hour, and it doesn't count toward the error breaker. The first try is always sent, because Alpaca doesn't document its minimum.
- **The stop comes first:** nothing that goes wrong while booking a fee can prevent the stop. A holding whose stop was cancelled or lapsed, or that was partly sold, is reported as `unprotected` on every sync.
- **Reconciliation** books fees from the same account reading it compares, and reads the account a second time before it halts entries.
- **A remainder too small to sell** counts in equity and exposure, but not as a position: it takes none of a bot's places, isn't sold by Halt, and doesn't stop the bot from buying the coin again. This changes `tradex_risk` (`Holding.tradable`). The API uses the same rule for time in trade.
- **An unreadable reply to an order** is treated as "outcome unknown", so the order is looked up and never sent twice.

### Known limits
- A remainder worth about $1 to $10 that Alpaca refuses to sell still counts as a position until its value rises or you sell it at Alpaca.
- If the account shows no fee at all on a buy that should have one, or two old buys share one fee, nothing is guessed: `coin_fee_unsettled` is reported once and no bot can buy that coin.

### Decision needed
There is no command to settle such a buy by hand. Proposed: a command with re-authentication and a written reason that marks the buy as settled at the quantity the account shows, recorded in the audit log. It is a new money rule, so it isn't built without approval.

## Test plan
- Regression tests first, from this trade's exact numbers: the stop quantity, `BTCUSD` through the engine's own wiring, and the abandoned test position.
- Unit: partial fills, two bots holding one coin, late fills, delayed broker position, difference above the limit, restart before settlement.
- Integration: migration `0012`; Postgres round trip of `fee_quantity`.
- Gates: ≥ 95% coverage and ≥ 85% mutation score on `execution`.
- Paper rehearsal: one full test trade ending in `done`.

## Docs to update
Execution, engine and API READMEs, `CHANGELOG.md`, an ADR for how coin fees are booked, a progress note, and spec 016's known risk.

## Out of scope
- Checking the booked fee against `CFEE` records.
- Booking the fee Alpaca takes in dollars on crypto sells. It also shows as 0 today, so P&L is slightly too high; on $20 it is about 5 cents and reconciliation tolerates up to $1. It needs its own spec before larger sizes.
- Maker and volume fee tiers in the backtester.
