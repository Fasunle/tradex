# Trade journal (2026-12-31)

Spec: [019](../specs/019-trade-journal.md) · **Please review:** it adds a recording step to the trading cycle.

## Done
- Every buy and sell a strategy decides on is stored with its settings, reason, market conditions and outcome (migration 0011).
- A Journal page: won and lost trades, buys that never happened, winners against losers, CSV export.

## Refactor step
- Each step of the cycle now returns what became of the trade, instead of leaving it to be worked out from the result lists.
- The export builds its rows for trades and missed buys in one place.

## To know
- It starts from now: earlier decisions weren't recorded.
- It is data for learning, not learning itself. A model needs hundreds of trades and its own approved spec.

## Next
Spec 018 (waiting for approval).
