# Stop-loss limits per bot (2026-12-31)

Spec: [015](../specs/015-short-term-trading.md), stage 0 · **Money path: please review this PR.**

## Done
- Four limits per bot, set in percent: stop-loss, risk per trade, daily loss, maximum loss.
- The engine checks them every minute, closes positions when one is hit, and remembers losses across restarts.
- Bot page: limits, today's loss and the loss from the peak. Backtests apply the same limits.

## Found on the way
- An exit left the old stop working at the broker.
- Stock stops expired at the market close.
- A property test found that a position whose stop lapsed could go two checks unprotected in a falling market. It is now sold at once.

## Refactor step
- One `_stop_order` builder for first and replacement stops.
- One loss calculation for the engine and backtests.

## Next
Spec 015, stage 1: short-term bars, strategies and honest tests, with the ADR for the scope change.
