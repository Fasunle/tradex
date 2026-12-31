# 015 — Short-term trading (5, 10, 15, 20, 30 and 60 minutes)

Status: approved 2026-12-31 (D1–D4 as recommended); stop-loss section added on request, its percentages confirmed the same day · Owner: Claude · Date: 2026-12-31 · **Money path: yes** · Depends on: 014

## Goal
Predict and trade on 5 to 60 minute bars, only let a strategy trade where it earns more than it costs, and cap how much each trade, day and bot can lose with percentages you set. This changes the v1 scope: doc 01 chose daily bars and excluded scalping, so approval also means an ADR.

## What the data says (measured 2026-12-31)
One year (2026-01-01 to 2026-12-30): BTC, ETH and SOL from 5-minute bars; the 18 stocks and ETFs in the universe from 15-minute bars, regular hours, no overnight holds. Signal at a bar's close, entry at the next open. 1 bps = 0.01%.

Costs are the backtester's own round-trip defaults: **crypto 70 bps** (0.25% fee + 0.10% slippage, each way), **stocks 10 bps** (no commission, 0.05% slippage each way).

| Bars | Market | Typical move | Bars that move more than the cost | Model picks the right direction | Best result per trade, before costs | After costs |
|---|---|---|---|---|---|---|
| 5 min | crypto | 7 bps | 0.9% | 51.1% | +0.2 bps | **−69.8 bps** |
| 10 min | crypto | 10 bps | 2.3% | 50.8% | +0.2 bps | **−69.8 bps** |
| 15 min | crypto | 12 bps | 3.7% | 50.7% | +0.5 bps | **−69.5 bps** |
| 20 min | crypto | 14 bps | 5.2% | 50.5% | +0.6 bps | **−69.4 bps** |
| 30 min | crypto | 17 bps | 7.7% | 50.3% | +2.2 bps | **−67.8 bps** |
| 60 min | crypto | 24 bps | 14.9% | 49.5% | +6.1 bps | **−63.9 bps** |
| 15 min | stocks | 10 bps | 50.7% | 50.3% | +1.1 bps | **−8.9 bps** |
| 30 min | stocks | 15 bps | 62.9% | 49.0% | +2.1 bps | **−7.9 bps** |
| 60 min | stocks | 20 bps | 71.4% | 49.2% | +11.5 bps | **+1.5 bps** |

"Best result" is the best of three rules (pullback, breakout, momentum) at two holding times, plus the model's strongest 5% of predictions. Picking the best of seven flatters every row.

- **Crypto at 5 to 60 minutes loses at these fees.** Even at an optimistic 30 bps round trip (0.15% maker fee, no slippage) the best case is about −24 bps a trade.
- **The only positive result** is hourly momentum on stocks held about 4 hours: +1.5 bps with a standard error of 4.5 over 302 trades. That can't be told apart from luck.
- **Not tested:** 5, 10 and 20 minute stock bars, news-driven trades, order-book signals, short selling, other years.

## Decisions for you
| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D1 | What short-term bots may do at first | **Watch only (L0):** they record each prediction and what it would have earned after costs, and place no orders | Paper orders straight away: more to look at, but the study expects losses |
| D2 | What unlocks paper orders, per strategy, market and timeframe | **Positive after costs in walk-forward, with a t-statistic of at least 2 over at least 200 trades**, corrected for how many combinations were tried | You unlock each one by hand |
| D3 | Where to look first | **Stocks at 60 and 30 minutes**, holding 1 to 4 hours; then 5 to 20 minutes | All timeframes and markets at once |
| D4 | Stock price data | **Start with the current feed**; decide on a paid full-market feed only if a strategy gets close to D2 | Paid feed now |

## Stop-loss: how much you're willing to lose
You set these per bot. The defaults below are starting points; each has a ceiling you can't exceed.

| Limit | Default | Ceiling | What happens when it's hit |
|---|---|---|---|
| **Stop-loss per trade** (price drop from entry) | 1% | 10% | That position is sold |
| **Risk per trade** (share of the bot's allocation lost if the stop is hit) | 0.5% | 2% (existing hard cap) | Decides the size: a wider stop means a smaller position |
| **Daily loss per bot** (share of its allocation) | 2% | 5% | Its positions are closed; it trades again the next day |
| **Maximum loss per bot** (from its highest value) | 10% | 30% | Its positions are closed and it halts until you resume it with a written reason |

**Example:** a bot with $10,000, a 1% stop and 0.5% risk buys at most $5,000 of an asset. If the stop is hit it loses about $50. It stops for the day at −$200 and halts at −$1,000 from its peak.

- The account-wide limits stay on top: daily and weekly loss, sizes halved in a drawdown, and the kill switch. The tightest limit always wins.
- **Every entry has a stop, or it isn't sent.** The stop rests at the broker, so it still works if the engine or your computer is off. For crypto the engine places it right after the fill.
- A stop never moves down. Trailing stops are not part of this stage.
- Tightening a limit is instant. Loosening one asks for a code.
- These limits work for daily bots too, not only short-term ones.

**What a stop can't do:** guarantee the exact loss. If the price jumps past the stop, the sale happens at the next available price, or a stop-limit order may not fill at all. The daily and maximum limits act on what was really lost, and positions still open below their stop raise an alert and are sold with a new order.

## Acceptance criteria
### Stage 0: stop-loss (built first, before any short-term bot)
- [x] The four limits are stored per bot, checked against their ceilings in the risk engine, and shown and editable on the bot page.
- [x] A bot's losses include open positions, not only closed trades. If a price is missing, it can't open new positions (fail closed).
- [x] The bot page shows today's loss and the loss from the peak against each limit; every hit is in the event feed and the audit log.
- [x] A position trading below its stop for more than one check is sold and raises an alert.
- [x] Backtests apply the same limits, including gaps past the stop.

**As built (stage 0, 2026-12-31)**
- `LossLimits` and its ceilings are in `tradex_risk.limits`, the loss calculation in `tradex_risk.loss_state` (shared with backtests), enforcement in `tradex_execution.loss_guard`, run after every order sync (each minute) and after a change to a bot. State is stored in `bot_loss_states` (migration 0010).
- The bot page shows percentages; days are UTC. The daily loss is measured from the last value seen the day before, so an overnight gap counts.
- Limits are shares of the bot's **current** allocation. With an allocation of $0, any loss closes its positions.
- The planned loss uses the price at the decision. The fill can be up to 0.5% (stocks) or 1% (crypto) higher, the order's price band, so with a 1% stop a trade can lose more than planned.
- Without a live price the guard blocks new positions and never sells on an old closing price.
- Fixed on the way: a strategy's exit now cancels the resting stop first. Before, the broker would refuse the exit, or the stop could later sell shares the bot no longer held. Stock stops lapsed at the market close (day orders); they are now replaced.
- Effect on the two existing daily strategies (`pnpm backtest --since 2024-01-01 --benchmark SPY`, three years, all stored instruments; one run each, so a guide and not proof):

| Strategy | Limits | Return | Worst drop | Halted |
|---|---|---|---|---|
| trend_rotation | none | +0.9% | −39.7% | never |
| trend_rotation | defaults | +15.2% | −10.4% | May 2024 |
| trend_rotation | 5% stop, 20% maximum loss | +5.9% | −15.3% | never |
| pullback_mr | none | +23.4% | −12.4% | never |
| pullback_mr | defaults | −7.2% | −10.4% | June 2024 |
| pullback_mr | 5% stop, 20% maximum loss | +14.7% | −7.6% | never |

- Watch-only bots have no simulated results yet, so applying the limits to them moved to stage 2, which creates those results.

### Stage 1: data and honest tests
- [ ] Timeframes 5m, 10m, 20m and 30m join 15m, 1h and 1d. 10m and 20m are built from stored 5m bars, never across a session break.
- [ ] Backtests and walk-forward run on every timeframe with real costs, regular hours only, and close stock positions before the session ends.
- [ ] Strategies: intraday momentum, opening-range breakout, pullback to the volume-weighted average price, and a prediction model trained only on the past.

### Stage 2: live predictions, no orders
- [ ] A bot has its own timeframe and runs right after each bar closes (today: crypto every 4 hours, stocks once a day).
- [ ] Watch-only bots apply the loss limits to their simulated results.
- [ ] A Predictions page: direction, confidence, expected move against cost, and the running score of past predictions after costs.

### Stage 3: paper orders for whatever passes D2
- [ ] A trade needs an expected move larger than its round-trip cost; otherwise it is skipped, and the reason is shown.
- [ ] Limits in the risk engine: trades per day, daily loss per bot, cool-down after a loss, no new entries near the close.

## Money impact
| What can go wrong | Prevention |
|---|---|
| Many small losses from costs | Cost check on every trade; D2 gate; daily loss per bot |
| Trading on an old bar or price | Freshness limit tied to the timeframe (today's limit is 2 days, far too loose here) |
| Overlapping or duplicate orders in fast cycles | Existing idempotent order ids and one working entry per bot and instrument; property tests at 5-minute speed |
| A stop doesn't fill in a fast fall | Resting stop at the broker, a check on every sync, a replacement exit, then the bot and account limits |
| The loss limit is reset by a restart | The peak and the day's start are stored, not kept in memory |
| Backtest luck mistaken for skill | Out-of-sample only, corrected for the number of combinations tried |

Invariants with property tests: a filled entry is never without a stop order for longer than one sync; planned loss at the stop never exceeds the risk per trade; a halted bot never opens a position; a stop never moves down; exits are never blocked by a limit.

Hard caps and total exposure ≤ trading capital don't change. Before any live use, check the day-trading rules that apply to your account size.

## Test plan
No-lookahead property tests for bar building and the model; session and holiday edges; hand-computed costs; scheduler timing with frozen time; ≥ 95% coverage and ≥ 85% mutation score on the money paths.

## Docs to update
ADR for the scope change; docs 01, 02, 04 and 06; engine, quant and web READMEs; CHANGELOG.

## Out of scope
Live money, leverage, short selling, trading faster than 5 minutes.
