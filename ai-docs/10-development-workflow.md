# 10 — Development Workflow (SDLC) & Quality Gates

Decided 2026-12-05. Every feature, fix and refactor follows this workflow. The project rules are summarized in [`/CLAUDE.md`](../CLAUDE.md), which Claude Code loads in every session.

## 1. Non-negotiable quality gates
| Gate | Rule | Enforced by |
|---|---|---|
| **Test coverage** | **≥ 80% line and branch coverage for every package, always** (Python: pytest-cov; web: Vitest + v8) | CI fails below the threshold (`--cov-fail-under=80`, Vitest `thresholds`) |
| **All tests pass, always** | 100% of tests green on every commit to a PR branch and on `main`. No skipped, `xfail` or commented-out tests without a linked issue and your approval. A flaky test counts as a failing test: fix it, never retry until it passes | CI required check; Claude Code hook blocks "done" while any test fails |
| Money paths | **≥ 95% line + branch coverage and ≥ 85% mutation score**, plus every rule in §2a | CI, per-package thresholds, mutation testing (mutmut) |
| Coverage on new code | **≥ 80% coverage of changed lines in every PR** (diff-cover), so new code can never lower coverage | CI |
| Static checks | ruff + mypy (strict on risk/execution/capital), ESLint + `tsc --noEmit` | pre-commit + CI |
| Security | gitleaks, pip-audit / pnpm audit, bandit/semgrep (doc 08) | pre-commit + CI |
| Review | Every PR gets an automated review (`/code-review`); money/security paths also get `/security-review` | PR checklist |
| Docs | A PR that changes behavior updates its docs in the same PR | PR checklist + review |

Coverage is a floor, not a goal. Tests must check behavior (inputs → outputs, invariants, failure modes), not just run lines. Excluding code from coverage (`# pragma: no cover`) needs a written reason in the code.

## 2. The feature workflow
Each step has an output, so work is traceable from idea to production.

| # | Step | What happens | Output |
|---|---|---|---|
| 1 | **Explore** | Read the relevant code and docs. No code changes yet | Notes in the plan |
| 2 | **Spec & plan** | Write a short feature spec: goal, acceptance criteria, design, risks, test plan. Big or irreversible choices get an ADR | `ai-docs/specs/NNN-<feature>.md`, `ai-docs/adr/NNNN-<decision>.md` |
| 3 | **Approve** | You review the spec for anything that touches money, risk, security or scope. Small internal changes can skip this | Approved spec |
| 4 | **Branch** | `feat/<short-name>`, `fix/<short-name>`, `chore/…` from `main` | Branch |
| 5 | **Test first (TDD)** | Write failing tests from the acceptance criteria: unit, property-based (hypothesis) for invariants, integration for adapters | Red tests |
| 6 | **Implement** | Smallest change that makes the tests pass | Green tests |
| 6b | **Refactor (mandatory)** | After every implementation **and every bug fix**: remove duplication, improve names and structure, simplify, delete dead code, keep functions small, align with existing patterns (`/simplify` helps). Behavior doesn't change, and **all tests stay green after every refactor step**. If nothing needs refactoring, say so in the PR ("Refactor: reviewed, no changes needed") | Cleaner code, still green |
| 7 | **Verify** | Full local check: lint, types, tests, coverage ≥ 80%, security scans. Run the app and exercise the feature (`/run`), not just the tests | All gates pass locally |
| 8 | **Review** | `/code-review` for correctness, `/security-review` for money/security paths, `/simplify` for cleanup. Fix the findings | Review notes in the PR |
| 9 | **Document** | Update docs (see §4). Add a changelog entry | Docs + `CHANGELOG.md` |
| 10 | **PR & merge** | Conventional-commit PR with a description: what, why, how tested, coverage, risks. CI must be green. You merge (Claude never merges) | Merged PR |
| 11 | **Release & monitor** | Deploy to paper first. Watch the analytics/health panel. Roll back if anything is red | Release note, `ai-docs/progress/day-NN.md` |

**Bug fixes:** write a test that reproduces the bug (red) → fix it (green) → **refactor** (still green). The reproducing test stays forever as a regression test. Ask "where else could this bug exist?" and test those places too.

**The loop is always red → green → refactor, and the full test suite passes at the end of every step.** Work is never "done" with a failing test.

## 2a. Money-critical code: extra rules
A bug in these paths can lose real money, so they get the strictest treatment.

**What counts as a money path:** the `risk`, `execution` and `capital` packages, the risk gate and capital reservations, bot allocations, broker/exchange adapters, the order manager, reconciliation, position sizing, sweep rules, the capital ledger, fee/slippage models, P&L and performance calculations, anything that switches paper ↔ live, and any config that changes limits.

**Process**
1. **Spec + your approval is mandatory**, even for small changes. The spec has a "money impact" section: what can go wrong, worst-case loss, and how it's prevented.
2. **Tests first, always.** Unit + property-based + integration tests are required. Property tests must cover the invariants below.
3. **Two reviews:** `/code-review` at a high level + `/security-review`, then **your review**. You approve every PR that touches a money path.
4. **Mutation testing** (mutmut) ≥ 85%. It proves the tests actually catch bugs, not just run the lines.
5. **Paper rehearsal:** money-path changes run in paper mode (and through the failure drills) before they can reach a live deployment.
6. **Feature flag + rollback:** new money logic ships behind a flag that's off in live trading until you turn it on. Rollback is one step.
7. ADR for any change to how money is calculated, sized, swept or moved.

**Coding rules**
- **Never use floats for money, prices or quantities.** Use `Decimal` (Python) and integer minor units or a decimal library (TypeScript). A `Money` type always carries its currency. Arithmetic between different currencies is a type error.
- Explicit, tested rounding per venue: tick size, lot size, minimum order size, minimum notional. Always round **toward less risk** (smaller size, a stop closer to entry).
- Every order has an idempotent client ID. Retries can never create duplicate orders.
- The capital ledger is append-only and double-entry. Balances are derived from it, never edited directly.
- Fail closed: any unexpected state (unknown order status, balance mismatch, stale price, missing fee data) stops new trades and alerts you. Never guess.
- Hard caps live in code as constants checked on every order, after all other logic, as the last gate before the broker.
- No AI-generated values reach an order without passing the risk engine. The LLM never computes sizes.
- Every money-moving or limit-changing action is written to the hash-chained audit log.

**Invariants that must have property-based tests**
- Exposure ≤ trading capital, always.
- No order exceeds max size, max position, max risk per trade or the order-rate limit.
- After the daily-loss breaker trips, no new entry orders can be sent.
- The ledger always balances: deposits − withdrawals + realized P&L − fees = trading capital + vault (+ open position value).
- Sweeps only use settled, realized cash and never sweep below the high-water mark when that rule is on.
- Rounding never increases risk.
- Replaying the same events gives the same orders (determinism).
- Bot allocations sum to ≤ trading capital. Concurrent orders from many bots can never together exceed any per-bot or portfolio limit (concurrency tests with parallel submissions).
- Capital reservations are always released or converted: none are leaked after a reject, cancel or crash.

## 3. Testing strategy
| Layer | Tooling | What it covers |
|---|---|---|
| Unit | pytest, Vitest | Pure logic: indicators, sizing, sweep rules, formatting |
| Property-based | hypothesis | Invariants: "no input sequence can produce an order beyond the caps", "exposure ≤ trading capital", "ledger always balances" |
| Integration | pytest + Testcontainers (Postgres/Redis), recorded API responses (VCR) for brokers/exchanges | Adapters, DB, scheduler, API endpoints |
| Contract | OpenAPI schema check; generated TS client compiles | Backend ↔ frontend stay in sync |
| End-to-end | Playwright | Key user flows: goal wizard, approve a proposal, kill switch, capital & payouts |
| Backtest regression | Golden-file results for fixed data | Strategy changes can't silently change results |
| AI | Schema-validation tests, injection test set, recorded Claude responses | Research agent output stays valid and safe; no live API calls in unit tests |
| Failure drills | Scripted scenarios (doc 06 Day 13) | Fail-safe behavior |

Tests are fast and deterministic: no live network in unit tests, fixed seeds, and frozen time (`time-machine`).

## 4. Documentation standards
| What | Where | When |
|---|---|---|
| Project rules for Claude | `/CLAUDE.md` (short; links to docs) | When a rule changes |
| Architecture & design | `ai-docs/01–10` | When the design changes |
| Feature specs | `ai-docs/specs/NNN-<feature>.md` (template below) | Before building each feature |
| Decisions | `ai-docs/adr/NNNN-<title>.md` (context, decision, consequences) | Each significant or irreversible choice |
| Progress | `ai-docs/progress/day-NN.md` | End of each working day |
| Runbook | `ai-docs/runbook.md` | Operational changes |
| Changelog | `CHANGELOG.md` (Keep a Changelog format) | Every PR that users would notice |
| API | OpenAPI generated from FastAPI; endpoint docstrings | Automatically |
| Code | Docstrings (Google style) on public functions/classes; types everywhere; comments explain *why*, not *what* | With the code |
| Package READMEs | `apps/*/README.md`, `packages/*/README.md`: purpose, how to run and test | When the package changes |

Writing rules: plain, short sentences; one term per concept; examples over abstractions; keep docs next to what they describe; delete outdated docs instead of leaving them.

**Feature spec template** (`ai-docs/specs/_template.md`):
```
# NNN — <Feature name>
Status: draft | approved | done · Owner · Date
## Goal            (one paragraph: what and why)
## Acceptance criteria   (testable bullets)
## Design          (components, data, API, UI; diagrams if useful)
## Risks & security      (money paths, permissions, failure modes)
## Test plan       (unit / property / integration / e2e cases)
## Docs to update
## Out of scope
```

## 5. Git & PR conventions
- Trunk-based: short-lived branches off `main`; `main` is protected (CI green + your approval).
- Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`). Small, focused PRs.
- PR template: summary, linked spec/ADR, how it was tested, coverage numbers, screenshots for UI, risks, docs updated ☐.
- Semantic versioning for releases; tags trigger deploys.

## 6. Enforcement in Claude Code
- **`/CLAUDE.md`**: the rules above, loaded every session.
- **Hooks** (`.claude/settings.json`, set up on Day 1): after file edits, run the formatter and linter. Before Claude finishes a task, run the **full** test suite + coverage check and block if anything fails. Edits to money-path files trigger a reminder of the §2a rules.
- **Pre-commit hooks**: format, lint, type-check, secret scan.
- **CI (GitHub Actions)**: all gates in §1 on every PR. A required status check blocks merging.
- **Review commands**: `/code-review`, `/security-review`, `/simplify` as part of step 8.
