# 04 — Goals, Risk & Guardrails

How "set goals and risk level" becomes limits the bot is mechanically unable to break.

## 1. Goal setup (dashboard wizard)
You enter:
| Field | Example |
|---|---|
| Starting capital | $10,000 |
| Target annual return | 20% |
| Time horizon | 3 years |
| Max drawdown you can stomach | 15% |
| Risk level | Conservative / Moderate / Aggressive (or custom) |
| Markets allowed | US stocks, ETFs, BTC/ETH |
| Exclusions | e.g. no leverage, no shorting, no penny stocks, sector exclusions |
| Autonomy level | L0–L3 (doc 01 §3) |
| Monthly contribution (optional) | $500 |

### Goal feasibility check
Before saving, the engine compares your target with:
- historical return and drawdown of the chosen strategy mix at that risk level (from walk-forward backtests),
- a Monte Carlo simulation of the equity curve (probability of hitting the target, median drawdown, 95th-percentile drawdown).

Output example: *"Target 20%/yr with max drawdown 15%: estimated probability 35%. Historical median for Moderate is 11–14%/yr with a 12–18% max drawdown. Options: lower the target to 12%, accept a 22% drawdown, or extend the horizon."*

This stops the system from taking excessive risk to chase an unrealistic goal.

## 2. Risk profiles (defaults; editable within hard caps)

| Parameter | Conservative | Moderate | Aggressive | **Hard cap in code** |
|---|---|---|---|---|
| Risk per trade (loss at stop, % of equity) | 0.5% | 1.0% | 1.5% | 2.0% |
| Max single position (% of equity) | 10% | 15% | 20% | 25% |
| Max sector / correlated cluster | 25% | 35% | 45% | 50% |
| Max crypto allocation | 5% | 10% | 20% | 30% |
| Max gross exposure | 80% | 100% | 100% | 100% (no leverage in v1) |
| Max open positions | 8 | 12 | 15 | 25 |
| Daily loss limit → stop new entries for the day | 1.5% | 2.5% | 3.5% | 5% |
| Weekly loss limit → stop new entries until reviewed | 3% | 5% | 7% | 10% |
| Drawdown from peak → cut exposure by 50% | 6% | 10% | 15% | — |
| Drawdown from peak → **kill switch** (flatten + halt, needs manual restart) | 10% | 15% | 22% | 30% |
| Annualized volatility target | 8% | 12% | 18% | 25% |
| Shorting / options / leverage | ❌ | ❌ | ❌ (v1) | disabled in v1 |

The kill-switch drawdown is set from **your** stated max drawdown, minus a safety margin, so the bot stops before it breaches your tolerance.

### Each bot's own loss limits (spec 015)
| Limit | Default | Hard cap |
|---|---|---|
| Stop-loss per trade (price drop from entry) | 1% | 10% |
| Risk per trade (% of allocation) | 0.5% | 2% |
| Daily loss (% of allocation) → close its positions until the next day | 2% | 5% |
| Maximum loss from its peak (% of allocation) → close its positions, halt until resumed with a reason | 10% | 30% |

They come on top of the account limits above; the tightest one wins.

## 3. Position sizing
For each approved proposal, the size is the **minimum** of:
1. **Risk-based:** `qty = (equity × risk_per_trade) / (entry − stop)`. The stop comes from ATR (e.g. 2–3 × ATR(14)) or the strategy's invalidation level.
2. **Volatility-target:** the position's contribution to portfolio volatility ≤ its budget.
3. **Concentration caps:** position / sector / asset-class limits.
4. **Liquidity cap:** ≤ 1% of the 20-day average dollar volume.
5. **Conviction scaling:** quant strength × LLM verdict (`confirm` = 1.0, `downsize` = 0.5, `veto` = 0). The LLM can only **reduce** size, never increase it.

Optional (off by default): fractional Kelly (¼ Kelly), capped by everything above. Only once we have enough live trade statistics.

## 4. Pre-trade rule checks (all must pass, all are logged)
- Market open / instrument tradeable / not halted; data fresh (bar age < threshold).
- Spread within limit; price within a ±X% band of the last trade (fat-finger guard).
- No new entry within N days before earnings unless the strategy allows it (configurable).
- Not on the exclusion list; satisfies min price / min market cap / min liquidity.
- Order count per day below the max; no duplicate open order for the symbol.
- Portfolio limits after the trade are still within the profile.
- Cash available (no margin in v1).
- Circuit breakers not tripped.

## 5. Promotion gates (paper → live, L1 → L2)
To move from **paper to live (small size)**, all of these must hold:
- ≥ **4 weeks** of paper trading (≥ 8 weeks recommended) and ≥ 30 closed trades,
- paper results within the backtest's expected range (Sharpe, hit rate, average win/loss, drawdown); no unexplained divergence,
- zero unresolved reconciliation errors, zero risk-rule violations,
- every circuit breaker and the kill switch tested in a drill,
- your explicit confirmation in the UI.

Live then starts at **25% of the intended capital** for 4 weeks before scaling up. Moving from L1 to L2 autonomy needs ≥ 4 weeks at L1 where at least 90% of your approvals matched the bot's recommendation (i.e. you trusted it anyway) and no limit breaches.

**Automatic demotion:** if live performance falls below the backtest's 5th-percentile expectation, or a drawdown limit is hit, the bot drops to L1 or L0 automatically and notifies you.

## 5b. Capital cap & profit vault
Total exposure can never exceed the **trading capital** you approve, whatever the account balance is. Profits are swept into a locked vault by your rules. See [doc 09](09-capital-funding-payouts.md).

## 6. Kill switch & manual controls
- Dashboard + Telegram command: **Pause new entries**, **Flatten all**, **Halt engine**.
- Restarting after a kill switch needs a manual confirmation plus a written reason (stored in the audit log).

## 7. Performance analytics ("is the bot working right now?")
The analytics page should answer one question at any moment: **should I keep the bot running, scale it up, scale it down, or stop it?**

**Headline health panel (top of the page, updated live)**
- A status badge for each bot (strategy × market) and each market: 🟢 performing as backtested · 🟡 drifting · 🔴 broken. It compares live and paper results with the backtest's expected range (rolling Sharpe, hit rate and drawdown against walk-forward confidence bands).
- Current drawdown vs your limit, today's P&L vs the daily-loss breaker, and progress toward your goal.
- A suggested action with the reason, e.g. "Momentum (crypto) is 2.1σ below expectation over 30 trades, so consider pausing it". The bot only suggests. You decide.

**Metrics (all filterable by bot, market, strategy, asset and time range)**
- Returns: total, annualized, CAGR vs benchmark (SPY for stocks, BTC for crypto, DXY or carry for FX), rolling 30/90-day returns.
- Risk: Sharpe, Sortino, Calmar, volatility, max and current drawdown, time underwater, exposure by market.
- Trade quality: win rate, profit factor, average R-multiple, expectancy, average hold time, MAE/MFE.
- Execution: slippage vs intended price, fees, fill rate, and costs as a % of gross P&L.
- Attribution: P&L by strategy, market, asset and research call. LLM overlay value-add (P&L with vs without vetoes/downsizes). Research scorecard hit rate.
- Drift: live vs backtest equity curve with confidence bands, so you can see when the edge is decaying.

**Visualizations:** equity and drawdown curves, a monthly-returns heatmap, R-multiple distribution, an exposure treemap, rolling Sharpe, and a strategy correlation matrix.
