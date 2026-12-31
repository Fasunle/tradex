# 019 — Trade journal

Status: implemented 2026-12-31, not yet run against Alpaca · Requested 2026-12-31 (in chat) · Owner: Claude · Date: 2026-12-31 · **Money path: touches the trading cycle, records only**

## Goal
Record every trade, won or lost, with the reason and the market conditions at that moment, so you can review them and so later versions of the strategies can learn from them.

## Acceptance criteria
- [x] Every buy or sell a strategy decides on is stored: bot, strategy and its settings, price, stop, reason, market conditions and what happened (sent, waiting, refused, skipped, signal only).
- [x] A failure to store never stops, delays or changes a trade; it is reported as an event.
- [x] The Journal page shows closed trades (won, lost), why each was opened and closed, the result in money, percent and multiples of the planned loss, and buys that never happened with the reason.
- [x] With at least 10 wins and 10 losses it compares market conditions between them.
- [x] A CSV export has one row per trade and per missed buy, ready for training.
- [x] Test trades are left out.
- [x] Nothing changes a strategy automatically.

## Design
- `tradex_quant.facts.market_facts`: returns, distance from averages, RSI, volatility, volume, from the same bars the strategy saw.
- `TradingCycle` records a `DecisionRecord` after each decision; `SqlDecisionLog` writes `trade_decisions` (migration 0011, only ever added to).
- `GET /journal`, `GET /journal/export.csv`: join decisions with orders, fills and proposals. Profit comes from the fills, as everywhere else.

## Learning from it
The journal is the data, not the learning. Learning needs hundreds of trades: with fewer, a model memorises luck. Tuning on past prices did not carry over (spec 018). Any model needs its own approved spec, must beat the current rules on trades it hasn't seen, and starts on paper.

## Money impact
| What can go wrong | Prevention |
|---|---|
| Recording breaks trading | Written after the order step; every error is caught and reported (tested) |
| Later knowledge leaks into the record | Conditions come from the bars the strategy saw and are stored at once |
| A wrong profit teaches the wrong lesson | Same fill calculation as the rest of the app |

## Out of scope
Training a model, best and worst price during a trade, decisions made before this version.
