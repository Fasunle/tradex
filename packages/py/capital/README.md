# tradex-capital

Capital accounting (spec [004](../../../ai-docs/specs/004-risk-engine-and-capital.md), doc [09](../../../ai-docs/09-capital-funding-payouts.md)). **Money path:** ≥ 95% coverage, mypy strict, property tests, mutation testing in CI. Depends on `tradex-core` only.

```
src/tradex_capital/
├─ ledger.py   append-only double-entry ledger; balances derived from postings
├─ sweeps.py   SweepRules + plan_after_trade(): per-trade lock, ceiling, high-water mark, shrink, minimum
└─ book.py     CapitalBook per venue: deposit, approve_to_trading, lock, withdrawal, record_trade
```

## The three balances
| Account | Meaning |
|---|---|
| `TRADING` | trading capital = the capital cap the risk engine enforces |
| `VAULT` | locked: swept profits and deposits you haven't approved |
| `PAID_OUT` | withdrawn to your bank/wallet |

`EXTERNAL` and `MARKET` are contra accounts (money from outside, realized P&L), so every movement group sums to zero. The three balances above can never go negative: a movement that would do that is refused as a whole.

## Rules
- Deposits land in the **vault**. Moving money into trading capital needs an `Approval` with re-authentication (the API wires this on Day 10). Locking money (lowering the cap) is always allowed.
- Sweeps only use **realized** P&L; there's no input for unrealized gains. With the high-water mark on, profit that only recovers an earlier loss is never swept. Sweeps round down to the cent.
- A withdrawal bigger than the vault lowers trading capital to match and sets `alert`. One bigger than vault + trading capital is a reconciliation error (`LedgerError`): the caller halts trading.
- In-memory for now. The OMS persists groups to the append-only `capital_ledger` table on Day 8.
