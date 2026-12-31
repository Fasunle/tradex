# 017 — Bot and strategy scores

Status: implemented 2026-12-31 · Requested 2026-12-31 (in chat) · Owner: Claude · Date: 2026-12-31 · **Money path: advice only** (reads P&L and suggests funding; it can't move money, place orders or change a bot)

## Goal
Answer "which bots make the most money for the least risk, which can be trusted with more, and which should be closed?" (doc 04 §7), and rate each strategy the same way. The score rewards profit **relative to risk**, not raw profit: a lucky, reckless bot must not rank first.

## Acceptance criteria
- [x] `GET /analytics/scores` returns every current bot, best first, with a score from 0 to 100, its four parts, a suggestion, a reason and, where it applies, a suggested funding amount.
- [x] No score before 20 days **and** 10 closed trades. The answer then says how much is missing.
- [x] "Can take more" needs all of: score ≥ 70, a profit, ≥ 28 days, ≥ 30 closed trades (doc 04 §5), 🟢 health against the backtest, and 28 days since its funding was last raised.
- [x] Every strategy is rated from its walk-forward and from the live results of all bots that used it, **deleted bots included**, so closing a bad bot doesn't hide its losses.
- [x] Shown on the analytics page (bots and strategies), the bot cards and the bot page.
- [x] Test trades are excluded.
- [x] Nothing is applied automatically.

## Design
### Score
| Part | Points | None | Full |
|---|---|---|---|
| Profit for the risk taken (yearly Sharpe ratio) | 40 | 0 or less | 2 or more |
| Largest fall from the peak | 20 | 15% or more | 0% |
| Money won per $1 lost (profit factor) | 20 | 1 or less | 2 or more |
| Chance that the profit isn't luck (from the daily returns) | 20 | 50% or less | 95% or more |

Points are linear between the two ends. Fees are included in all of it. The weights are a judgement, not a fitted model.

### Suggestion for a bot (first match wins)
| Suggestion | When | Funding shown |
|---|---|---|
| Close | 🔴 health and losing, or losing after 28 days and 30 trades | 0 |
| Reduce | 🔴 health without a loss | half |
| Too early | no score yet | — |
| Reduce | losing, or score below 40 | half |
| Can take more | all the conditions above | half more |
| Keep | anything else, with what is missing for more | — |

Raising funds still goes through the bot's settings with your code, and the engine still refuses more than the trading capital. Closing is still Pause, Flatten, Delete.

### Rating for a strategy
The same score from (a) the walk-forward's out-of-sample returns and (b) the pooled live results. The rating uses the **lower** of the scores that exist: good ≥ 70, fair ≥ 40, poor below 40, unrated without either.

### Code
- `tradex_api/scoring.py`: pure functions. `tradex_api/score_report.py`: loads the data.
- Computed on each read from fills, daily marks and the walk-forward snapshots. No migration.

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| A lucky bot is recommended for more money | You raise it and lose more | Days, trades, health and the luck part must all pass; steps of at most half; 28 days between raises; the raise needs your code |
| A good bot is recommended for closing | You close it too early | Needs a loss plus either 🔴 health or 28 days and 30 trades; you decide |
| Losses hidden by deleting bots | A bad strategy looks good | Strategy ratings include deleted bots |

Property tests: the score stays within 0–100; more money is never suggested for a losing bot or without the evidence; a suggested raise is never above 1.5 times the current funding.

## Risks & security
Session required; read-only. A backtest is not a promise: its rating is labelled as backtest.

## Test plan
Unit tests per part and per suggestion, the property tests above, endpoint tests (order, deleted bots, empty state), web tests for each state.

## Docs to update
API and web READMEs, CHANGELOG, progress note.

## Out of scope
Automatic funding, reducing or closing (doc 04 §5 plans automatic demotion): needs its own approved spec.
