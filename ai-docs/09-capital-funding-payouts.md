# 09 — Capital, Funding & Payouts

Decided 2026-12-05. Tradex is your **money control center**. You see and decide everything in the app. The actual money movements happen in your bank, broker or exchange app. **The bot's keys never hold the power to move money out** (doc 08 §2.1).

## 1. Principle: control exposure inside the account, not by moving money
Exposure is controlled the moment a trade closes, by a **capital cap** in the risk engine. Money doesn't have to leave the account to be safe from the bot. Payouts are a separate, scheduled step.

Why not pay out after every trade:
- US stock sales settle the next business day (T+1), so withdrawable cash lags behind trades.
- Fees: IBKR gives about one free withdrawal a month. International wires and crypto network fees would eat small profits.
- IBKR has no withdrawal API for individuals.
- Automatic withdrawals need keys that can withdraw, which breaks the main security protection.

## 2. The three balances
| Balance | Meaning | Can the bot trade it? |
|---|---|---|
| **Trading capital** | The amount you've allowed the bot to use (the capital cap) | Yes, inside the risk limits |
| **Vault (locked)** | Swept profits and unapproved deposits. Still in the account, but fenced off | **No.** The risk engine treats it as untouchable |
| **Paid out** | Money you've withdrawn to your bank or wallet | — |

Each venue (IBKR, crypto exchange) has its own three balances. The dashboard also shows the totals.

- The capital cap is a **hard limit in the risk engine**: total exposure ≤ trading capital, whatever the account balance is.
- Raising the cap or moving money from the vault back into trading capital is a **sensitive action**: you re-authenticate and get an alert (doc 08 §2.3). Lowering the cap or locking more is always allowed instantly.

## 3. Sweep rules (what counts as profit to take)
Rules are configured on the dashboard and evaluated after every closed trade (realized P&L) and daily:

| Rule | Example |
|---|---|
| Per-trade profit lock | After each profitable trade, lock 50% of the realized profit |
| Capital ceiling | Keep trading capital at $5,000. Lock everything above it |
| High-water mark | Only sweep profit above the account's previous peak, so you never pay out money that's just recovering a loss |
| Drawdown shrink | If capital falls 15% from its peak, lower the cap to $4,000 (the bot shrinks after losses) |
| Minimum sweep | Ignore sweeps under $X to avoid noise |

Rules only apply to **realized** and **settled** cash. Unrealized gains are never swept.

## 4. Payouts
**Option A: payouts you confirm (default, all venues)**
- Schedule: weekly, monthly, or when the vault passes a threshold, e.g. $500.
- The bot sends a reminder (dashboard + Telegram): "Withdraw $X from IBKR to your bank" with a link to the broker's withdrawal page.
- You withdraw in the broker or exchange app. The bot detects the withdrawal (read-only API), reduces the vault and logs the payout.
- If a withdrawal is bigger than the vault, the bot alerts you and lowers trading capital to match. It never assumes money is there when it isn't.

**Option B: move profits to a separate sub-account (crypto, where the exchange supports it)**
- The bot moves vault funds from the trading sub-account to a separate "vault" sub-account **on the same exchange**. That money can't be traded, and it never leaves the exchange.
- Uses an internal-transfer permission **only if the exchange offers it separately from withdrawal**. If the exchange can't separate them, Option B is off for that exchange and Option A applies.
- From the vault sub-account, you withdraw as in Option A.

**Option C: fully automatic crypto withdrawal (NOT enabled; open decision D12)**
- The bot withdraws to **one pre-approved wallet address** on a schedule.
- It would need a separate withdrawal-only key, an address whitelist with a lock period, a daily limit and an alert on every withdrawal, plus its own sign-off on the security checklist.
- Not possible for IBKR (stocks/forex). Not recommended until the system has run live for several months.

## 5. Funding (adding money)
The app **guides and tracks** deposits. It can't pull money from your bank. IBKR has no deposit API for individuals. Nigerian open banking can't yet start transfers abroad. Routing your money through payment gateways (Paystack/Flutterwave) would need a payment license. And an app that can pull money from your bank would be a much bigger security target.

**The "Add funds" flow**
1. **Choose the destination:** IBKR (stocks + forex) or the crypto exchange.
2. **How to pay:**
   - IBKR: your wire details and reference, with a link to IBKR's deposit notification page.
   - Crypto: the exchange deposit address as a QR code **with the network shown** (e.g. USDT on TRC-20), a network-mismatch warning, and the naira virtual-account details if the exchange offers them.
   - Shortcut buttons to open the broker or exchange app.
3. **Track:** the deposit shows as pending, the bot detects its arrival (read-only API) and notifies you.
4. **Approve:** new money lands in the **vault**. You choose how much goes into trading capital (a sensitive action: re-authentication + alert).
5. **Record:** every deposit, withdrawal and sweep is logged.

**Opening balance (spec 014):** on the first start, cash already in the account is booked to the vault once, like any other deposit. Nothing is booked if the account already has fills or positions the ledger can't explain. Move money into trading capital on `/capital`; until then no bot can trade.

## 6. Dashboard: "Capital & payouts" page
- Trading capital vs vault vs paid out, per venue and in total.
- **Real performance:** profit excluding money you added (time-weighted return), so deposits never look like profit.
- Total withdrawn vs total deposited (how much of your own money you've got back).
- Upcoming payout reminders, pending deposits, sweep history.
- Exports (CSV) of deposits, withdrawals and realized P&L for tax (doc 04 risks; check with a tax adviser).

## 7. Data model (additions to doc 02 §6)
- `capital_ledger`: every movement (deposit, withdrawal, sweep, unlock, cap change) with venue, amount, currency, source, approval, audit link. Append-only.
- `sweep_rules`: configured rules and their parameters.
- `payout_schedule`: cadence, threshold, venue, last reminder.
- `external_transfers`: deposits/withdrawals detected from the broker or exchange, matched to ledger entries.

## 8. Security (links to doc 08)
- Trading keys: **never** withdraw. Option B uses a separate internal-transfer permission only where the exchange offers it on its own.
- Cap raises, vault unlocks and approving deposits into trading capital require re-authentication and send an alert.
- Withdrawal whitelists on every account, set by you in the broker or exchange.
- Reconciliation also checks balances: any unexplained change in cash halts new trades and alerts you.

## 9. Where it's built
| When | What |
|---|---|
| Day 4 (risk engine) | Capital cap as a hard limit, vault accounting, sweep rules evaluated on realized P&L, property tests ("exposure can never exceed trading capital") |
| Day 8 (execution) | Balance reconciliation, detection of external transfers |
| Day 10 (API) | Capital/sweep/payout endpoints; approval flow for sensitive actions |
| Day 11–12 (dashboard) | Capital & payouts page (paper mode: simulated deposits/withdrawals) |
| Weeks 3–4 | Payout reminders on Telegram |
| At promotion to live | Real "Add funds" flow with IBKR and exchange details, Option B per exchange, pre-live checklist items |
