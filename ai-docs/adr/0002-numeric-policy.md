# 0002 — Numeric policy: Decimal for amounts, float for statistics

Status: accepted · Date: 2026-12-05

## Context
Money rules (doc 10 §2a) forbid floats for money. Quant work (indicators, factor ranks, Sharpe ratios, volatility) is statistics over long series, where Decimal is slow and has no numeric library support.

## Decision
- **Decimal** (`Money`, `Quantity`, `Decimal`) for every amount that can become an order or a balance: prices used for fills, stops and limits, quantities, cash, fees, P&L, capital, sizing results.
- **float** (numpy/pandas) for analytics: indicators, factor scores, regime measures, signal strength, performance statistics.
- The boundary is explicit: a float that becomes an amount (e.g. an ATR-based stop hint) is converted once with `Decimal(str(x))` and then rounded with the risk-reducing helpers in `tradex_core.money` (stops toward entry, quantities down).

## Consequences
- Indicators and statistics run on fast vectorized code.
- Code review checks the boundary: no float arithmetic on balances, fills or sizes.
