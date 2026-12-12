# 013 — Delete a bot

Status: approved 2026-12-06 (D1: archive) · Owner: Claude · Date: 2026-12-06 · **Money path: yes** (bot book allocations, the risk gate, the bot's supervisor)

## Goal
Let you remove a bot you no longer want from the dashboard. Deleting must never leave money at risk or orphaned: no open positions, no working orders, no pending approvals. It must also keep the bot's history (orders, fills, proposals, ledger, audit) correct and readable.

## What a bot is tied to (explored 2026-12-06)
- `orders.bot_id`, `proposals.bot_id` and `bot_daily_marks.bot_id` hold the bot's **name** (no foreign key). Fills reach the bot through their order.
- `capital_ledger.bot_id` is a **foreign key** to `bots.id`, so a bot with ledger rows can't be removed from the table.
- The engine holds each bot in the risk gate's `BotBook` (its allocation counts against trading capital) and runs a supervisor per bot.
- Realized P&L, analytics, health and CSV exports group by bot name. **Reusing a name would merge a new bot's numbers with the old one's history.**

## Decision for you
| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D1 | What "delete" does | **Archive:** the bot is removed from the engine, the gate and every list, and its allocation is released. The row stays with status `deleted`, so its history keeps its name and the name stays taken. A bot that **never did anything** (no orders, proposals, marks or ledger rows) is removed outright, and its name can be reused | **Always remove the row:** simpler, but fails for bots with ledger rows (foreign key) and lets a new bot inherit an old bot's fills and P&L through a reused name |

## Acceptance criteria
- [x] `DELETE /bots/{id}` (session + CSRF + `Idempotency-Key`) queues a `delete_bot` command. No re-auth: it only lowers risk. The dashboard asks you to type the bot's name to confirm.
- [x] The engine refuses unless the bot is **paused or halted**, has **no open position**, **no working order** and **no pending proposal**. Each refusal says what to do (pause it, flatten it, wait for or reject the proposal).
- [x] On success the bot leaves the risk gate (its allocation no longer counts) and the scheduler stops running it. The row is archived as `deleted` (D1), or removed if it never did anything. The result is audited and emitted as `bot_deleted`.
- [x] Archived bots don't appear in `/bots`, the bot pages, the analytics filter, health or the create-bot name check's reuse. Their past orders, fills, trades and exports still show their name. `/bots/{id}` answers 404 for them.
- [x] Creating a bot with an archived name is refused ("that name belonged to a deleted bot").
- [x] The bot detail page has a **Delete bot** button (danger zone). It's disabled with the reason while the bot is running or holds positions.

## Design
- **DB:** `BotStatus.DELETED`. No migration: `bot_status` is a non-native enum (`VARCHAR(32)`, no CHECK constraint), so the new value fits as is.
- **Engine:** a `CommandProcessor._delete_bot` command. It checks the preconditions against the OMS (positions, working orders) and the approval queue, removes the bot (`BotBook.remove`, a new method), archives or deletes the row, and reloads the runtime's bots. Loading bots skips `deleted`.
- **Risk:** `BotBook.remove(bot_id)` only ever lowers the allocated total.
- **API:** `DELETE /bots/{id}` → `delete_bot`. Read queries filter out `deleted`.
- **Web:** a danger-zone section on `/bots/[id]` with a confirm dialog (type the name), using the shared command hook.

## Money impact
| What can go wrong | Worst case | Prevention |
|---|---|---|
| Deleting a bot that holds a position | A position nobody manages, with no supervisor to move its stop | The engine refuses while the OMS shows a position or a working order. Stops already at the broker stay there |
| Deleting while a proposal holds a risk reservation | A reservation that's never released | Refused while a proposal is pending |
| A new bot reusing an old name | Wrong P&L, analytics and health | Archived names can't be reused (D1) |
| A double click | Two commands | One idempotency key per click; a second delete of a gone bot fails harmlessly |

Property test: for any sequence of create/delete on the bot book, the allocated total equals the sum of the remaining bots and never exceeds trading capital.

## Test plan
- Engine: refused while running, with a position, with a working order or with a pending proposal. Archived when it has history; removed outright when it has none. Its allocation is released and the scheduler skips it afterwards.
- `BotBook.remove` plus the property test.
- API: queues `delete_bot`, idempotent; archived bots are hidden and 404; archived names can't be reused.
- Web: the danger zone (disabled reasons, type-to-confirm, command status).

## Docs to update
API, engine and web READMEs; CHANGELOG; Day 12 progress note.

## Out of scope
Restoring a deleted bot (create a new one instead); deleting a bot's history.

## As built (2026-12-06)
- **No migration** (see Design): the column already takes any 32-character value; the model's enum validates it.
- **"Never did anything"** = no orders, proposals or ledger rows, and no daily mark with a non-zero allocation or unrealized P&L. `publish_state` marks every bot daily, even an idle one, so $0 marks don't count as history. They are removed with the bot. A bot that ever held an allocation is archived, so past portfolio returns don't change.
- A bot halted in the DB was never loaded into the gate; deleting it skips the gate. A crash-halted bot's supervisor entry is dropped quietly (`BotSupervisor.forget`), not reported as resumed.
- The API's `queries.current_bots()` is the one select that hides archived bots (list, detail, health). Analytics attribution and exports still include their history.
- The web's disabled reasons come from the page's data (status, positions, recent orders, decisions); the engine checks the same rules again against the OMS and the approval queue.
