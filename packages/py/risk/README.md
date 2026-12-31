# tradex-risk

The deterministic risk engine (spec [004](../../../ai-docs/specs/004-risk-engine-and-capital.md), doc [04](../../../ai-docs/04-goals-risk-and-guardrails.md)). **Money path:** ≥ 95% coverage, mypy strict, property tests, mutation testing in CI. It depends on `tradex-core` only.

```
src/tradex_risk/
├─ limits.py       HARD_CAPS (code constants), RiskProfile + presets, profile_from_goals()
├─ model.py        Proposal, Portfolio, Holding, MarketInfo, Reservation, Decision, CheckResult
├─ engine.py       RiskEngine.evaluate(): pre-trade checks + size = min of the limits (pure)
├─ breakers.py     daily / weekly / drawdown cut / kill switch / error halt
├─ gate.py         RiskGate: one lock for all bots, atomic reservations, live feature flag
├─ bots.py         Bot (strategy x market x allocation), BotBook (allocations ≤ trading capital)
├─ loss_state.py   assess(): a bot's loss today and from its peak, and whether that stops it (pure, spec 015)
├─ feasibility.py  goal check: bootstrap Monte Carlo, probability of target, drawdown percentiles
└─ testing.py      factories for tests (not used in production)
```

## How a proposal is decided
1. **Exits** are approved for up to the quantity the bot holds, whatever the breakers, flag or data say: they only reduce risk.
2. **Entries** must pass every check (each is logged with pass/fail and detail): entries enabled (live flag), bot known/active/market, asset class allowed, venue rules known, data fresh, price within the fat-finger band, stop below entry after tick rounding, not excluded, min price, daily order count, no duplicate open order or reservation, free cash, breakers, volatility and liquidity known.
3. Size = the **minimum** of: risk per trade (`risk capital × risk% / (entry − stop)`), volatility target (`vol_target / √max_positions` per position), single position %, crypto %, cluster %, gross %, **capital cap** (exposure + reservations ≤ trading capital), bot allocation, open-position limits, liquidity (≤ 1% of 20-day dollar volume), free cash. A remainder too small to sell (`Holding.tradable` is false) counts as exposure, but takes no position (spec 020).
4. × conviction (quant strength × LLM factor × regime multiplier, each ≤ 1) × drawdown-cut multiplier, then rounded **down** to the lot step. Below the venue minimum quantity/notional → rejected.

Risk capital = min(trading-bucket equity, trading capital): the vault is never risked.

## Rules
- Hard caps are rejected, never clipped: a profile value above a cap raises `ProfileError`.
- Kill-switch drawdown = min(preset, 80% of your stated max drawdown, 30%).
- Unknown means no: no venue rules, no volatility, no volume history → entry rejected.
- Latched breakers (weekly, kill, error halt) clear only with a written reason (≥ 10 characters) for the audit log.
- `TRADEX_RISK_ENGINE_LIVE_ENABLED=false` (default): in live mode the gate rejects every entry.

## Using the gate
```python
gate = RiskGate(RiskEngine(profile), bots, mode=settings.trading_mode,
                live_enabled=settings.risk_engine_live_enabled)
decision = gate.evaluate_and_reserve(proposal, portfolio, market)
if decision.kill_triggered: ...           # flatten everything and halt (orchestrator)
if decision.approved:
    ...                                    # send the order (OMS, Day 8)
    gate.commit(decision.reservation_id)   # on fill, once the portfolio shows it
    # or gate.release(decision.reservation_id) on reject/cancel
```

## A bot's own loss limits (spec 015)
`LossLimits`: stop-loss per trade (1%, ceiling 10%), risk per trade (0.5% of the allocation, 2%), daily loss (2%, 5%), maximum loss from the peak (10%, 30%). A value above its ceiling is rejected.
- The stop is the closer to the entry of the strategy's and the bot's. `bot_risk` joins the size limits.
- `gate.set_loss_block()` holds the guard's verdict. A bot with limits that hasn't been checked can't enter (fail closed). `gate.entry_block()` is what an approval checks: this verdict, or a halt since the proposal was made. Exits are never blocked.
