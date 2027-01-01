# 021 — Dollar fees on crypto sells

Status: draft · Owner: Kehinde · Date: 2026-12-31 · Money path: yes

## Goal
Book the dollar fee Alpaca takes on every crypto sale, so cash, profit and loss limits are exact.

## The problem
Alpaca takes 0.25% (0.15% for resting orders) of a crypto sale in dollars. We record 0, because the fill doesn't show it.
- **Profit is too high** by the fee, so scores, loss limits and the journal are too optimistic.
- **A false withdrawal:** reconciliation accepts cash differences up to $1. The missing fees add up, and after about $400 of sales it records them as a withdrawal, which can lower trading capital.

## Acceptance criteria
- [ ] Every crypto sale gets its fee in cents, once, on its fills.
- [ ] After any number of trades, our cash equals the account's to the cent.
- [ ] Fees are never recorded as a withdrawal, and a real withdrawal is still found.
- [ ] A difference the published fee can't explain is not booked as a fee.

## Design
Same approach as spec 020: measure, then accept only the published fee.
- After a crypto sale, the expected cash minus the account's cash is the fee, if it equals the published rate on those fills, rounded to cents.
- One unsettled sale at a time is measured against the cash. Cash is shared by all bots, so nothing is booked while any order has unbooked fills.
- Until it is booked, P&L assumes the highest fee, so a loss limit trips a little early and never late.
- An unexplained difference keeps today's behaviour (recorded as a transfer), but a difference that a pending fee explains waits.

**First step:** one paper sale, to see when Alpaca takes the fee from the cash and how it rounds. Its documentation says neither. The leftover BTC of the 2026-12-31 test can be that sale.

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| A withdrawal is taken for a fee | The fee of one sale | Must equal the published fee to the cent; booked once per sale |
| A deposit arrives during a sale | The fee stays unbooked, entries wait | Never guessed; reported |
| Fee counted twice | Wrong P&L, early loss stop | Tests compare P&L with the broker's equity to the cent |

Property tests: our cash equals the broker's after any sequence of trades, deposits and withdrawals; fees never exceed the published rate; replaying changes nothing.

## Risks & security
No new permissions or endpoints. Behind the same switch as spec 020.

## Test plan
Regression first: the false withdrawal after $400 of sales. Unit, property and Postgres tests; coverage at least 95%, mutation score at least 85%; one paper rehearsal.

## Docs to update
Execution and API READMEs, `CHANGELOG.md`, ADR 0004, a progress note.

## Out of scope
Regulatory fees on stock sales; cheaper fee tiers.
