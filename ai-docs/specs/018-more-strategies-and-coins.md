# 018 — More strategies and more coins

Status: draft, waiting for approval · Requested 2026-12-31 (in chat) · Owner: Claude · Date: 2026-12-31 · **Money path: yes** (decides what bots trade)

## Goal
More proven strategies for longer and shorter timeframes, and more coins, chosen by what survives real costs on our own data.

## What was tested (2026-12-31)
Well-known strategies at textbook settings, nothing tuned. Decide at a bar's close, trade at the next open. Costs per side: 0.35% for BTC, ETH and SOL, 0.45% for the 12-coin group, 0.05% for stocks. Two separate periods: up to the end of 2023, and since. Crypto data starts in 2021 (hourly from June), and results count from September 2021. Each cell is yearly return / Sharpe ratio.

| Strategy | Market | Before 2024 | Since 2024 | Verdict |
|---|---|---|---|---|
| Breakout ensemble (Donchian 10 to 90 days, 25% volatility target) | 12 coins, daily | +1% / 0.22 | +6% / 0.56 | **build** |
| same | BTC ETH SOL, daily | +2% / 0.20 | +7% / 0.62 | **build** |
| Average cross 20/100 | BTC ETH SOL, 4-hour | 0% / 0.20 | +11% / 0.48 | **build** |
| Breakout over 168 bars (4 weeks) | BTC ETH SOL, 4-hour | +8% / 0.39 | +5% / 0.31 | **build** |
| Dip below the Bollinger band in an uptrend | 18 stocks, daily | +4% / 1.04 | +3% / 0.69 | **build** |
| Breakout 20/10 (Turtle) | 18 stocks, daily | +7% / 0.73 | +7% / 0.91 | **build** |
| `pullback_mr` rule | BTC ETH SOL, daily | +2% / 0.20 | −1% / 0.04 | weak on crypto |
| `pullback_mr` rule | 18 stocks, daily | +2% / 0.61 | +4% / 0.92 | keep, for stocks |
| Buy and hold | BTC ETH SOL | −9% / 0.16 | −6% / 0.19 | comparison |
| Buy and hold | 18 stocks | +8% / 0.47 | +22% / 1.20 | comparison |

- **Hourly crypto:** 10 of 11 rules lost in both periods, most of them 30% to 95% a year. Only a one-week breakout was positive in one period.
- **15-minute stocks (2026, flat by the close):** opening-range breakout, trend and dip against the volume-weighted average price, and first-half-hour momentum earned about 0% *before* costs over all 18 symbols, and lost after them.
- **Limits of the test:** no stop-losses, long only, one share per instrument. The coins are ones that still trade today, and the stocks are today's large winners, so both flatter the results. The best rows were picked from many. None of it is proof.

## What improves the results (tested 2026-12-31)
Same data and costs; no stop-losses. Yearly return / Sharpe ratio / worst fall.

| Setup | Before 2024 | Since 2024 |
|---|---|---|
| 18 stocks: Turtle, fixed share each | +7% / 0.73 / −9% | +7% / 0.91 / −7% |
| 18 stocks: **Turtle, 50/200 trend and dip in one pool**, idle cash used, at most 20% in one stock | +11% / 0.65 / −22% | +16% / 0.94 / −22% |
| 18 stocks: buy and hold | +8% / 0.47 / −30% | +22% / 1.20 / −21% |
| 10 ETFs: the same pool | +7% / 0.56 / −11% | +13% / 0.98 / −16% |
| 10 ETFs: buy and hold | +5% / 0.39 / −19% | +16% / 1.17 / −15% |

- **Using idle cash raises the return and the falls**, so it adds risk rather than skill (the Sharpe ratio hardly changes).
- **Tuning settings doesn't carry over.** For six strategy and market pairs, 16 to 20 settings were ranked before 2024 and again since. The rankings were unrelated or reversed (rank correlation −0.71 to +0.09). The best crypto dip setting fell from a Sharpe ratio of 1.34 to 0.07.
- **Crypto is sensitive to details.** The breakout ensemble on BTC, ETH and SOL made 0% and +3% here, against +2% and +7% above, only because positions were resized daily and SOL's share stayed in cash while it had no prices. Cutting costs from 0.35% to 0.15% a side adds about 1% a year. Mixing 10% to 30% of it with stocks lowered the return and barely changed the Sharpe ratio.

**Proposed change:** build the three stock strategies as one pooled strategy first (`stock_blend`), with the settings above, and the crypto strategies after it.

## Decisions
| # | Decision | Recommendation |
|---|---|---|
| D1 | Strategies | The five marked "build", with fixed textbook settings |
| D2 | Shortest crypto timeframe | **4 hours.** Bots already check crypto every 4 hours. 5 to 60 minutes stays watch-only (spec 015 D1, D2) |
| D3 | Coins to add | **LINK, UNI, AAVE, DOT, DOGE, XRP.** Spread 0.17% to 0.38%, at least 3 years of prices. Left out for now: AVAX, LTC, BCH (spread near 0.6%) and coins with under 1 year of prices or almost no trading |
| D4 | Existing bots | Each bot gets its own list of coins. Bots that exist today **keep BTC, ETH and SOL** until you change them |
| D5 | When a strategy may be used | A new bot can pick a strategy only once its walk-forward is stored; the form shows its rating and warns on "Poor" |

## Bad data found
Stored SOL daily prices miss 417 days (2023-06-26 to 2024-08-26) and then jump from $18 to $157 in one day of almost no trading. Backtests can book that as a gain of about 770%. The importer only warns.
- [ ] After a long gap, only the prices after it are used, and a day like that one is dropped.
- [ ] Re-run the backtests in spec 015 that include SOL.

## Acceptance criteria
- [ ] The five strategies run the same code in backtest and paper, explain why they don't buy, and never look ahead (property tests).
- [ ] 4-hour bars are built from stored hourly bars; an incomplete bar is never used. The engine keeps them fresh.
- [ ] Backtests use each coin's own spread, not one figure for all.
- [ ] Each new coin's trading rules come from Alpaca; a coin without them isn't traded.
- [ ] A bot trades only the coins on its list; adding a coin asks for your code.
- [ ] Walk-forwards for all strategies are stored and rated (spec 017).

## Money impact
| What can go wrong | Prevention |
|---|---|
| An existing bot starts trading new coins | D4; test that today's bots keep exactly their coins |
| Wide spreads on small coins eat the profit | Per-coin cost; entry refused above a spread limit |
| Several bots hold coins that fall together | Existing exposure and concentration limits still apply |
| A backtest looks better than reality | Fixed settings, two periods, walk-forward, score with a luck check |

## Test plan
Hand-computed signals, no-lookahead and gap property tests, migration test for coin lists, ≥ 95% coverage and ≥ 85% mutation score on money paths.

## Out of scope
Live money, short selling, leverage, other exchanges.
