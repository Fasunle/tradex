# 0004 — Fees taken in the coin are measured, not estimated

Status: accepted · Date: 2026-12-31

## Context
Alpaca takes the fee of a crypto buy in the coin. The fill doesn't show it, and Alpaca's own fee record comes at the end of the day without an order id. The stop loss needs the right quantity within seconds, and our records must equal the account.

## Decision
- The fee is our quantity of the coin minus the account's, booked once per buy on the order and its fills (`fee_quantity`, with `fee_settled` because a very small buy's fee is 0).
- It is booked only if it equals the published fee on those fills, in whole units. One buy per coin is settled at a time, so a fee is never split between orders by guessing. Anything else is not a fee, and reconciliation halts new entries.
- Until it is booked, stops and exits assume the highest fee.
- It is not cash: `fees` stays the cash fee. The coin fee lowers the holding, which lowers the P&L once.

## Consequences
- Records match the account to the last unit, and an unexplained difference is never hidden.
- A change of Alpaca's fees, or reaching a cheaper tier, halts entries until the rates in `fees.py` are updated.
- Rejected: always deducting 0.25% (wrong for maker fills), and trusting the account's quantity (it would hide real mistakes).
