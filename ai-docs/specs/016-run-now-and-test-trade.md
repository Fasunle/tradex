# 016 — Run now and test trade

Status: implemented 2026-12-31, not yet run against Alpaca · Approved 2026-12-31 (in chat) · Owner: Claude · Date: 2026-12-31 · **Money path: yes** (places paper orders; new exit path)

## Goal
Let you check in minutes that a bot works, instead of waiting for the market to give a signal:

1. **Run now:** the bot checks the market at once and says, per instrument, why it did or didn't trade.
2. **Test trade:** one small trade with paper money through the real path: proposal → your approval → buy → stop loss → sell.

Neither says whether a strategy makes money. Backtests and the 20-day health check do that.

## Acceptance criteria
### Run now
- [x] `POST /bots/{id}/run` queues `run_bot`. It runs the same cycle as the schedule, through the same risk gate, autonomy and approval queue.
- [x] The result lists every instrument with a plain reason (no signal and why, no position to sell, blocked by a risk check, waiting for approval, order sent) and the date of the newest daily price used.
- [x] Refused with a reason if the bot is paused or crashed, if a check is already running, or for stocks outside 9:30–16:00 New York time, Monday to Friday.
- [x] A bot created while the engine runs sees its instruments without a restart (bug found while writing this spec).

### Test trade
- [x] `POST /bots/{id}/test-trade` queues `test_trade`. **Paper mode only:** the engine refuses it in live mode.
- [x] About $20 of one coin. The risk gate decides like for any entry; if it allows less than $10 the test is refused with the reason.
- [x] You approve it on the Proposals page. Nothing is bought before that.
- [x] After the buy fills, the test waits for the stop loss to be working at the broker, then cancels it and sells. If the stop can't be placed it sells at once and the test fails with the broker's reason.
- [x] The bot page shows each step with its time and the final result.
- [x] Kept out of the bot's positions, loss limits, trades, win rate and health. Portfolio cash and equity do include its small cost, because the paper cash is really spent.
- [x] One test at a time. It survives an engine restart (a proposal that was waiting expires, as for every bot). Halt closes it too.

## Design
- **Own bot id:** its orders belong to the reserved id `test:trade`. Bot names can't contain `:`, so it can't collide with one of yours. Everything that groups by bot is therefore separate without extra filters. Only the per-bot analytics list drops it explicitly.
- **In the gate** it is a temporary bot with a $20 allocation, one position and a 2% stop, so every account limit and breaker applies. It needs $20 of trading capital no bot is using. It leaves the gate when the test ends.
- **`PaperTest`** (engine) is a small state machine: `approval → buying → protecting → selling → done | failed | stuck`. A job calls it every 10 seconds, only while a test is active. Its state is the `paper_test` snapshot, so no migration.
- **`LossGuard`** watches the test position every minute like any other, so it stays protected if the state machine stops.
- **Coin:** the first of BTC, ETH, SOL, then the others, that no bot holds or is trading. Alpaca nets positions per coin and refuses opposite orders on it, so sharing one could disturb a real bot.
- **Sell quantity:** what our records say, but never more than the broker says we hold (see the fee risk).
- **Reasons:** strategies get `explain(ctx)`: why an instrument has no signal. It shares the code that makes the signals, so the two can't disagree.
- **Crypto only:** it trades at any hour and in small amounts. One whole share of most stocks costs more than a small test.

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| It runs in live mode | About $20 of real money traded | The engine refuses unless in paper mode; it still needs your approval |
| The buy never fills | Money reserved | Cancelled after 5 minutes; the reservation is released |
| The sell fails | A $20 paper position | Up to 5 tries, one a minute, then `stuck` with the reason; the loss guard keeps watching; pressing the button again retries |
| It sells a bot's coins | A real bot loses its position | A coin no bot holds; never more than the test bought |
| Pressed twice, or a restart midway | Two trades | One active test; deterministic order ids; stored state |

Invariants with property tests: it never sells more than it bought; a finished test holds nothing in our records, or says exactly what differs.

## Known risk this will uncover: Alpaca's crypto fee
Alpaca charges the crypto fee [on the asset you receive](https://docs.alpaca.markets/docs/crypto-fees), so after a buy the account may hold about 0.25% less than the filled quantity. The docs don't say whether paper accounts do this. If they do, **every** crypto trade is affected, not only the test: the stop would be refused, and reconciliation would halt new entries because the position differs from our records. The test reports this in plain words and still sells. The fix (booking fees taken in the coin) needs its own spec once a test shows how Alpaca behaves.

**Confirmed on 2026-12-31:** paper accounts do take it in the coin. Fixed by spec 020.

## Test plan
- Strategies: every instrument gets either a signal or an explanation (property test).
- Engine: each step, each failure (rejected, unfilled, partly filled, stop refused, fee taken in the coin, sell refused), restart, halt, live mode, second test, coin choice.
- API: the two commands, the result on the bot page, analytics without the test.
- Web: both sections and all their states.

## Docs to update
Engine, API and web READMEs, CHANGELOG, progress note.

## Out of scope
Stock test trades; refreshing prices from the engine (`pnpm backfill` still does it); the fee fix; short-term strategies (spec 015).

## As built (2026-12-31)
- **Second bug found:** approving a proposal that was already waiting when trading was halted still sent the buy. Halt and Flatten now reject waiting proposals, and `RiskGate.entry_block` refuses an approval while trading is halted.
- The 2% stop and 2% risk per trade are the test's own, so the $20 size decides the quantity. They don't use the bot's limits.
- A test won't start while our records still show a coin left from an earlier one (the fee case above).
- `stuck` ends by itself if the loss guard or a Halt closes the position.
- "Run now" checks stock hours but not holidays, like the schedule.
