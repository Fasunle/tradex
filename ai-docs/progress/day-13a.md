# Opening balance (2026-12-31)

Spec: [014](../specs/014-opening-balance.md) · Branch: `feat/opening-balance` · **Money path: please review this PR.**

## Done
- The first reconciliation of a new install books the broker's cash to the vault, once. It refuses if there are fills or positions it can't explain.
- `/capital`: move money to trading (asks for a code) or to the vault. Overview and bots pages say when bots have no money.

## Found by looking at the running app
The dashboard was empty because trading capital was $0 and nothing could change that from the UI.

## Refactor step
- `make_rig` builds the OMS test rig for fixtures and property tests.
- `isUsdAmount` is shared by both money forms.

## Next
Spec 015, stage 0: stop-loss limits per bot.
