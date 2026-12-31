# Crypto fees in the coin (2026-12-31)

Spec: [020](../specs/020-crypto-fee-in-coin.md) · ADR: [0004](../adr/0004-coin-fees-are-measured.md) · **Please review: money path.**

## Done
- Stops and exits are sized to the coins received; the fee is booked only if it equals Alpaca's published fee.
- The running engine recognises Alpaca's coin names.
- A test trade that still holds coins stays watched.
- Seven findings of a second code review fixed, each with a regression test (`test_coin_fee_review.py`). One of them changes the risk engine: a remainder too small to sell is exposure, but not a position.

## Refactor step
- The fee rules are one module without side effects (`fees.py`), tested on its own.
- "Can the venue sell this?" is one rule, `InstrumentSpec.sellable`, used by the order manager, loss guard, risk snapshot, test trade, Halt and the API.

## To do on the paper account
1. Stop the engine, run `pnpm db:migrate` (0012), start it again.
2. Check that the test trade shows `stuck` and BTC/USD shows 0.000391008.
3. Reset the reconciliation breaker with a reason, then press the test button to sell the rest.
4. Run one new test trade. It should end as `done`.

## Decisions for you
- Spec 020, "Decision needed": a command to settle a buy by hand.

## Next
Spec [021](../specs/021-crypto-sell-fees.md) (waiting for approval): the dollar fee on crypto sells.
