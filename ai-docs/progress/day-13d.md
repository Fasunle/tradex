# Bot and strategy scores (2026-12-31)

Spec: [017](../specs/017-bot-and-strategy-scores.md) · Advice only: it reads P&L and never changes a bot.

## Done
- A score from 0 to 100 per bot for profit relative to risk, with a suggestion and a funding amount.
- A rating per strategy from its walk-forward and from every bot that used it, deleted ones included.
- Shown on the analytics page, the bot cards and the bot page.

## Refactor step
- `bot_health.histories` and `walkforwards` load marks, trades and backtests for both health and scores.
- The funding step follows from the advice through one table, so the two can't disagree.

## To know
- `pullback_mr` on daily prices closed 56 trades in 3 years on three coins, so a bot like that needs many months for 30 trades. The strategy ratings are useful sooner.

## Next
Spec 015, stage 1. Acting on the scores automatically needs its own approved spec.
