# Run now and test trade (2026-12-31)

Spec: [016](../specs/016-run-now-and-test-trade.md) · **Money path: please review this PR.**

## Done
- **Run now:** a bot checks the market at once and gives a reason per instrument.
- **Test trade:** about $20 of paper money through proposal, approval, buy, stop loss and sell, kept out of the bot's results.

## Found on the way
- Approving a waiting proposal after a Halt still sent the buy. Fixed.
- A bot created while the engine was running saw no instruments until a restart. Fixed.
- Alpaca charges crypto fees in the coin you receive. If paper accounts do that too, crypto stops are refused and new entries halt. Not fixed: the first test trade will show it.
- The engine never refreshes daily prices; `pnpm backfill` has to run daily. Not fixed.

## Refactor step
- The entry rule of `pullback_mr` is written once and used for both signals and reasons.
- One `_run_all` for the scheduled and the manual market check; one `reload_bots`.

## Next
Run a test trade on the paper account. Then spec 015, stage 1.
