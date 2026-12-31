# 014 — Opening balance: fund the bots from the dashboard

Status: implemented 2026-12-31 (approved; D1 and D2 as recommended) · Owner: Claude · Date: 2026-12-31 · **Money path: yes** · **Security: yes** (raising trading capital needs re-authentication)

## Goal
On a new install no bot can trade. Alpaca paper has $100,000, but the first reconciliation only takes that cash as its baseline and never books it. The ledger stays empty, trading capital stays $0, and every allocation above $0 is refused. The API can move vault money into trading (`cap-raise`, `vault-unlock`), but the vault is empty too and the dashboard has no button for it.

## Decisions for you
| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D1 | Where the opening cash goes | **The vault**, like any other deposit (doc 09 §5). You then choose how much the bots may use | Straight into trading capital: fewer clicks, but the bots could use all of it without your approval |
| D2 | When it is booked | **Once**, on the first reconciliation with an empty ledger, no fills and no open positions | A button you press |

## Acceptance criteria
- [x] First start with an empty ledger books the broker's cash as one deposit to the vault ("opening balance"). A restart never books it again.
- [x] If the ledger is empty but there are fills or positions, nothing is booked and an event says why (fail closed).
- [x] `/capital` has "Move to trading" (asks for a code) and "Move to vault" (no code).
- [x] With $0 trading capital, `/bots` and the overview say so and link to `/capital`.
- [x] Overview, bots, backtests and research each say what to do when empty (the last two already did).

## Money impact
| What can go wrong | Prevention |
|---|---|
| Booked twice, so capital looks doubled | Only with an empty ledger; property test over any number of restarts |
| More trading capital than real money | Opening deposit equals broker cash exactly; trading + vault never exceeds it |
| Capital raised without you | Existing re-authentication in the API and again in the engine |

## As built
- The opening balance is a ledger deposit and an `opening_balance` event, not an external transfer. The equity history already starts at that cash, so a transfer would be counted twice and show a large false loss.
- The engine stores it during start-up, not at the next 5-minute reconciliation.
- "Move to trading" uses `POST /capital/cap-raise`; "Move to vault" uses `POST /capital/lock`. No API change.

## Test plan
Failing regression test first (new database + $100,000 broker → vault is $100,000). Property tests for the two invariants above. API and web tests for both buttons. Integration test on Postgres.

## Docs to update
Engine and web READMEs, doc 09 §5, CHANGELOG, progress note.

## Out of scope
Live accounts, several venues.
