# 08 — Security

Tradex controls real money, so security is part of the design, not a final pass. Principle: **even if one layer is breached, the attacker can't take your money out, and the damage they can do is capped.**

## 1. What we protect against
| Threat | Example | Worst case without controls |
|---|---|---|
| Stolen broker/exchange API keys | Leaked `.env`, compromised server, keys pasted into a chat | Funds withdrawn, or the account traded into the ground |
| Dashboard or API takeover | Weak password, stolen session, exposed endpoint | Attacker raises the risk limits, places trades, turns off the kill switch |
| Telegram hijack | Someone else messages the bot | Approves trades or flattens the portfolio |
| Server compromise | Open SSH, unpatched OS, exposed Postgres/Redis | Everything above |
| Malicious dependency | Typosquatted pip/npm package | Code running with access to your keys |
| Prompt injection | A news article tells the AI to "buy XYZ" | Bad trades |
| Your own accounts | Phished email or SIM swap → broker password reset | Account takeover outside the bot |
| Bugs | Runaway order loop | Large unintended positions |

## 2. Controls

### 2.1 Broker & exchange keys (most important)
- **Withdrawals are disabled on every API key.** Keys can trade and read, nothing else. Even a stolen key can't move money out.
- **Keys are locked to the server's IP address** on every venue that supports it (IBKR, Kraken, Bybit and OKX all do).
- Separate keys for paper and live. Live keys exist **only** on the production server.
- Keys are stored encrypted (a secrets store or SOPS-encrypted file), are never in git, never in logs (redacted automatically) and never sent to the AI.
- Keys are rotated every 90 days and immediately after any suspected leak (documented in the runbook).
- On your broker/exchange accounts: **withdrawals only to whitelisted addresses/bank accounts**, with a waiting period for new addresses where available.

### 2.2 Your personal accounts
- An authenticator app or hardware key for 2FA on the broker, exchanges, email, GitHub and the VPS provider. **No SMS 2FA** (SIM-swap risk).
- A separate email address for trading accounts, plus a password manager.
- Don't log in to brokers through a VPN that puts you in another country (see doc 03 §3).

### 2.3 Dashboard & API
- Single user, **passkey or password + TOTP 2FA**. Sessions expire. Login attempts are rate-limited, and repeated failures lock the account.
- **Sensitive actions need you to re-authenticate:** raising risk limits, switching paper → live, raising the autonomy level, re-arming after a kill switch, changing venue profiles. Each one alerts you on Telegram and email.
- The risk engine's **hard caps live in code**. Not even a hijacked dashboard can push limits past them.
- HTTPS everywhere (TLS via Caddy/Let's Encrypt), secure cookies, CSRF protection, strict CORS, security headers, and input validation on every endpoint (Pydantic).
- Dashboard (spec 011): same-origin `/api` so `SameSite=Strict` session cookies work; per-request CSP (`script-src 'self'` + nonce + one pinned hash, no `'unsafe-inline'` scripts, `frame-ancestors 'none'`); research text rendered as text only; `X-Forwarded-For` trusted only from `TRADEX_TRUSTED_PROXIES`.
- Dashboard II (spec 012): the browser's WebSocket uses the same origin and session cookie (Origin checked). **Public market data:** the API fetches Alpaca's public crypto endpoints with **no keys** (a test asserts no auth header), only for symbols in `instruments`, with a 2 s cache, a 1 MB response cap, a per-session rate limit and `503` on failure; the data is shown, never traded on, and the CSP stays `connect-src 'self'`. **CSV exports** need a session and prefix cells starting with `= + - @` (formula injection). Bot params, research text and audit payloads are rendered as text.
- Optional (recommended): put the dashboard behind **Cloudflare Access or Tailscale**, so it isn't on the public internet at all.

### 2.4 Telegram
- The bot only answers **your** chat ID. Everything else is ignored and logged.
- Approve/flatten buttons carry signed, single-use, short-lived tokens.
- Telegram can **pause** and **flatten**, but can't raise limits or switch to live. Those happen on the dashboard only.

### 2.5 Server
- Hosted in Germany or Singapore (not the US: crypto venues block US IP addresses).
- SSH by key only, no root login, fail2ban, automatic security updates.
- Firewall: only ports 443 (and SSH, restricted) are open. **Postgres and Redis are never exposed publicly.**
- Containers run as non-root with minimal base images. Disks and backups are encrypted, and backups are stored off-server and restore-tested monthly.

### 2.6 Code & supply chain
- Lockfiles (uv, pnpm) with pinned versions. Dependabot, plus `pip-audit` / `pnpm audit` in CI.
- Secret scanning (gitleaks) in pre-commit and CI. Static analysis (bandit, semgrep) in CI.
- GitHub: private repo, 2FA, protected main branch.

### 2.7 AI-specific
- The research agent has **no order tools and no access to keys**. Its output is schema-validated data that the risk engine bounds.
- Web/news content is treated as untrusted. Injection-resistance tests are part of the test suite.
- A daily spend cap on the Claude API key, and a separate API key per environment.

### 2.8 Trading-level damage limits
- Hard caps: max order size, max position, max daily loss, max orders per minute. Duplicate-order protection (idempotent IDs).
- Reconciliation with the broker: any mismatch halts trading.
- Kill switch (pause / flatten / halt) from the dashboard and Telegram.

### 2.9 Monitoring & audit
- Every login, settings change, order and manual action goes into a tamper-evident audit log (append-only, hash-chained).
- Alerts on: a login from a new device or location, changed limits, an unusual order rate, a reconciliation mismatch, a failed key, the server going down.

## 3. Incident runbook (summary; full version in `runbook.md`)
1. Press **Halt** (dashboard or Telegram `/halt`).
2. Revoke the API keys at the broker/exchange (works even if the server is compromised).
3. Change passwords and check 2FA on email, broker, exchange and VPS.
4. Check positions directly on the broker's own app.
5. Rebuild the server from scratch and issue new keys. Review the audit log.

## 4. Where it's built (doc 06)
| Day | Security work |
|---|---|
| 1 | Secrets handling (SOPS/.env never committed), gitleaks, dependency audit + SAST in CI, log redaction |
| 4 | Hard caps + order-rate limits in the risk engine, with property tests |
| 6 | Agent has no order/key access; injection tests |
| 8 | Idempotent orders, reconciliation halts, IP-locked keys with no withdrawal permission |
| 10 | API auth, 2FA, re-authentication for sensitive actions, rate limits, CSRF/CORS/headers, audit log |
| 13 | Security drills: leaked-key revocation, brute-force login, Telegram from a stranger's chat, dependency scan clean |
| 14 | Server hardening, firewall, TLS, encrypted backups, alerting, incident runbook |
| Before live | Security checklist sign-off (below) |

## 5. Pre-live security checklist
- [ ] Every live API key: withdrawals OFF, locked to the server's IP address, trade+read only
- [ ] Withdrawal address/bank whitelist enabled on every account
- [ ] Authenticator-app/hardware 2FA (not SMS) on broker, exchanges, email, GitHub, VPS
- [ ] Dashboard 2FA on; sensitive actions require re-authentication; dashboard behind Access/Tailscale (recommended). *In code since spec 010 (TOTP login, re-auth, lockout, CSRF); still to do at deploy: set the secrets, create the user, Access/Tailscale.*
- [ ] Dashboard CSP checked in the deployed build (no violations in the browser console) and `TRADEX_TRUSTED_PROXIES` set to Caddy's address only. *In code since spec 011.*
- [ ] Telegram locked to your chat ID
- [ ] Server: SSH keys only, firewall, no public DB/Redis, auto-updates
- [ ] Backup restore tested
- [ ] Key-revocation drill done once
- [ ] Capital cap set; cap raises/vault unlocks require re-authentication; balance reconciliation on (doc 09)
- [ ] Option B: internal-transfer permission confirmed separate from withdrawal on each exchange where it's used
