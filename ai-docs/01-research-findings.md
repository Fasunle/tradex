# 01 — Research Findings

What the evidence says about AI trading systems as of December 2026, and the design decisions that follow from it.

## 1. What the evidence says

### 1.1 LLMs on their own are not a trading edge
- **StockBench** (revised Mar 2026): most LLM agents **fail to beat a simple buy-and-hold baseline** on both total return and risk-adjusted return.
- **LiveTradeBench** (Nov 2025): high scores on general reasoning benchmarks **do not translate** into better live trading results.
- **"What LLM Trading Agents Actually Do in Production"** (Sep 2026, six months of real-money data from two fleets of agents): **neither fleet shows a directional edge**. One loses money and trails its retail benchmark.
- **FINSABER** (arXiv 2505.07078): published LLM strategies tested over short windows on a few tickers lose their reported advantage over longer periods and wider universes.
- **"The Alpha Illusion"** (May 2026) and **"What survives honest evaluation?"** (Aug 2026): much of the alpha reported for LLM strategies **can't be told apart from temporal contamination**. The model may have seen the "future" during training.

### 1.2 The look-ahead trap that's specific to LLMs
Normal backtests guard against using future data. LLMs add a new leak: **the model's training data already contains the outcomes**. If you ask Claude in 2026 to "analyze NVDA news from March 2024", it already knows what NVDA did next. So:
- **We cannot honestly backtest the LLM layer on any period before the model's knowledge cutoff.**
- The quant layer *can* be backtested (it only sees point-in-time data).
- The LLM layer can only be validated **going forward** (paper trading, plus a scorecard that tracks every recommendation it makes).

This single finding shapes much of the architecture.

### 1.3 What does have durable evidence (retail-accessible)
| Approach | Evidence | Fit for us |
|---|---|---|
| Time-series trend following / momentum | Decades of academic and practitioner evidence across asset classes | ✅ Core strategy |
| Cross-sectional momentum (12-1 month) and relative strength rotation | Well documented; works best on liquid stocks and ETFs | ✅ Core of the screener |
| Volatility targeting / risk parity sizing | Improves risk-adjusted returns and reduces drawdowns | ✅ In the risk engine |
| Short-horizon mean reversion inside an uptrend | Works on liquid equities; sensitive to costs | ✅ Second strategy |
| Earnings drift / news catalysts | Real but decaying; LLMs are good at *reading* the news | ✅ LLM overlay |
| High-frequency / scalping | Retail can't compete on latency or costs | ❌ Excluded |
| LLM picks stocks directly with no quant filter | See 1.1 | ❌ Excluded |
| Pure RL agents trained on price | Overfit badly; brittle when market regimes change | ❌ v2 research only |

### 1.4 Where LLMs *do* add value
LLMs are excellent **analysts** and poor **oracles**. Use them to:
- read and summarize news, SEC filings, earnings call transcripts, and macro events quickly and at scale,
- extract structured facts: catalysts, dates, risks, guidance changes, sentiment, with citations,
- write a human-readable thesis and an **invalidation condition** for each trade,
- flag what the numbers miss (lawsuit, CEO exit, dilution, delisting risk) and **veto** or **downsize** trades,
- explain to you, in plain language, why the system did what it did.

Don't use them to pick price targets, set position size, or be the final authority on risk.

## 2. Architecture patterns we evaluated

| Pattern | Description | Verdict |
|---|---|---|
| **A. LLM-as-trader** | The LLM gets data and outputs buy/sell decisions | ❌ No evidence of an edge; not reproducible; can't be backtested honestly |
| **B. Multi-agent "trading firm"** (e.g. TradingAgents: analyst, bull/bear debate, trader, risk agents) | Popular on GitHub; good explanations | ⚠️ We borrow the bull/bear *debate* idea for research, but reported results don't hold up under fair evaluation, and LLM risk agents aren't hard limits |
| **C. Quant core + LLM research overlay + deterministic risk engine** | Quant signals generate candidates, the LLM researches and adjusts conviction or vetoes, and code-based risk controls size and approve | ✅ **Recommended.** Each layer can be tested on its own, and the parts that can be backtested are backtested |
| **D. End-to-end ML (deep learning / RL on prices)** | Train a model to predict returns | ❌ Not achievable in 2 weeks; high overfitting risk |

**Recommendation: Pattern C.** It's the only design where:
- the quant layer is backtestable with walk-forward validation,
- the LLM layer is measured forward with its own scorecard,
- the risk layer is deterministic, unit-tested, and **cannot be talked out of its limits** by a prompt, a hallucination, or a prompt injection hidden in a news article.

## 3. Better options than "AI takes over completely"

You asked for the AI to "take over and make precise decisions". I recommend a **graduated autonomy** model instead of full takeover on day one:

| Level | Name | What happens | When |
|---|---|---|---|
| L0 | Research only | Bot researches and ranks assets; you trade manually | Day 1 |
| L1 | Propose & approve | Bot proposes trades with a thesis; you approve with one click (dashboard or Telegram) | Paper trading, weeks 1–4 |
| L2 | Auto within limits | Bot trades on its own inside the risk budget; you are notified | After passing the paper-trading gates |
| L3 | Full auto + rebalancing | Bot also changes allocation between strategies | Only after 3+ months of L2 data |

The bot moves up a level only by passing **objective gates** (doc 04 §5), not on a gut feeling. This is how professional desks deploy new strategies.

## 4. Other recommendations
1. **Swing/daily timeframe, not intraday.** Lower costs, better data quality, LLM latency doesn't matter, and it fits a 2-week build.
2. **Start with liquid US equities and ETFs (plus optionally BTC/ETH).** The best free data, the tightest spreads, and the best broker APIs. Add markets later through adapters.
3. **Track every research call.** The research engine logs every recommendation with its price, date, and thesis, then scores it after 5, 20, and 60 days. Within weeks you'll know *empirically* whether the AI research adds value.
4. **"What you test is what you trade."** The backtester, paper trading, and live trading run the **same strategy and risk code**. Only the data feed and broker adapter change.
5. **Goal feasibility check.** If you ask for 100%/year with a 5% max drawdown, the system says so and shows what's realistic for your risk level.

## Sources
- [StockBench / LLM agents vs baselines (arXiv 2510.02209)](https://arxiv.org/html/2510.02209v2)
- [LiveTradeBench (arXiv 2511.03628)](https://arxiv.org/html/2511.03628v1)
- [What LLM Trading Agents Actually Do in Production (arXiv 2609.05663)](https://arxiv.org/pdf/2609.05663)
- [Agent Market Arena — live multi-market benchmark (arXiv 2510.11695)](https://arxiv.org/abs/2510.11695)
- [AI-Trader benchmark (arXiv 2512.10971)](https://arxiv.org/abs/2512.10971v1)
- [HKU Agentic Trader live FX report](https://www.hkubs.hku.hk/aimodelrankings_en/report/En_Agentic%20Trader%20Short%20Report.pdf)
- [FINSABER — can LLM strategies beat the market long-run? (arXiv 2505.07078)](https://arxiv.org/html/2505.07078v2)
- [The Alpha Illusion (arXiv 2605.16895)](https://www.alphaxiv.org/abs/2605.16895.md)
- [What survives honest evaluation? (arXiv 2608.27734)](https://arxiv.org/pdf/2608.27734)
- [TradingAgents look-ahead / knowledge-cutoff issue](https://github.com/TauricResearch/TradingAgents/issues/805)
