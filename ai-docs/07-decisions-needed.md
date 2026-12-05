# 07 — Decisions Needed Before Coding

**Plan approved 2026-12-05.** All decisions without an explicit answer use the recommended default.

| # | Decision | Recommended default | Why it matters |
|---|---|---|---|
| D1 | ✅ **Markets:** US stocks, crypto, forex | v1 = stocks + crypto; forex in weeks 3–4 | Decided 2026-12-05 |
| D2 | ✅ **Country:** Nigeria (no VPN residency spoofing for brokers) | — | Decided 2026-12-05 |
| D3 | ✅ **Broker:** Alpaca paper for v1 → IBKR live (stocks + forex); crypto exchange chosen at promotion from venues licensed for Nigeria | See doc 03 §3 | Decided 2026-12-05 |
| D3b | ✅ **UI:** web first (responsive), mobile later; performance analytics + advanced crypto screen in v1 | See doc 04 §7, doc 06 Day 12 | Decided 2026-12-05 |
| D3c | ✅ **Funding & payouts:** capital cap + profit vault; payouts you confirm (A); profits moved to a separate exchange sub-account where supported (B); app guides deposits but never moves money | See doc 09 | Decided 2026-12-05 |
| D14 | ✅ **Multiple bots:** bot = strategy × market × allocation; concurrent positions; per-bot + portfolio limits through one serialized risk gate; real-time monitoring per bot | See doc 02 §3.9 | Decided 2026-12-05 |
| D13 | ✅ **Quality:** ≥ 80% coverage always (95% + mutation testing on money paths), all tests always pass, mandatory refactor step, extra money-path rules, SDLC workflow, docs with every change | See doc 10, `/CLAUDE.md` | Decided 2026-12-05 |
| D12 | **Fully automatic crypto withdrawals (Option C)?** | **No** for now. Revisit after several months of live trading | Needs a withdrawal-permission key, which is the main security trade-off (doc 09 §4) |
| D4 | ✅ (default) **Starting capital range & risk level** (for defaults and feasibility checks) | Moderate profile | Sets the initial limits in doc 04 §2 |
| D5 | ✅ (default) **Hosting the research agent** | **Claude Managed Agents** (beta): Anthropic hosts the agent loop and a sandbox, supports scheduled nightly runs, and keeps credentials in a vault. Billed for session runtime on top of tokens; session history is kept until deleted. **Alternative:** we host the loop ourselves on the Messages API (tool runner) inside the engine. That's simpler to debug locally and keeps everything in one deployment | Both work. Managed Agents means less infrastructure for us; self-hosted means everything lives in our repo and runs offline-first. Tell me if you prefer self-hosted |
| D6 | ✅ (default) **Model for bulk news tagging** | Claude Opus 5.5 for everything (best quality). Option: Claude Haiku 5.5 for the overnight bulk tagging only (much cheaper) | Cost vs quality on high-volume, simple work |
| D7 | ✅ (default) **Monthly Claude budget cap** | $150/month (enforced by a daily cap) | Prevents surprise bills; we can tune the deep-dive count to fit |
| D8 | ✅ (default) **Notifications channel** | Telegram (+ email backup) | One-tap trade approvals from your phone |
| D9 | ✅ (default) **Paid data?** | Start with free sources (Alpaca IEX, EDGAR, FRED); add a fundamentals vendor (~$30–80/mo) if the quality/value factors prove useful | |
| D10 | ✅ (default) **Hosting** | Small VPS with Docker Compose (Hetzner/DigitalOcean) | Cheap, enough for a daily-timeframe bot |
| D11 | ✅ (default) **Git hosting** | GitHub private repo + GitHub Actions | CI and backups |

## Things I'm recommending *instead of* what you asked for
1. **Graduated autonomy (L0→L3) instead of full takeover on day one.** Same end state, much lower chance of an expensive early mistake.
2. **Paper trading first with objective promotion gates.** Real money only after the system has proven itself on live data.
3. **AI as analyst + deterministic risk engine** instead of AI as decision maker. Supported by 2025–2026 research showing LLM-only traders don't beat simple baselines.
4. **Daily/swing timeframe** instead of intraday. Better risk/reward for an individual trader and a 2-week build.
5. **A scorecard on every AI research call**, so "the assets that will do better" is measured, not assumed.
