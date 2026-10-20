# Task draft-guards — prep-start-drafts

## Goal

False Prep ready when ChatGPT has unsent composer text (e.g. `test pong 1`) while last assistant already has `[[BRIDGE:SEND]]`. Align Prep/Start read-only checks with runtime send guards on both sides.

## Done when

- [x] `diagnose_pin_prep` / `run_prep` fail closed on ChatGPT `draft` + Cursor `promptDraft`
- [x] `ensure_chatgpt_bridge_seed` cannot skip draft check via `already` + SEND marker
- [x] Live `Start` calls `validate_live_start_pair` before `BridgeEngine.start`
- [x] Cursor `paste_and_send` + insert JS refuse foreign composer drafts
- [x] Offline regressions (`tests/test_draft_guards_prep_start.py`); journal recovery assertions retained; fake page states expose composer metadata
- [x] MAP + REPORT updated

## Allowed next tasks (if blocked after 4 attempts)

- None. Stop after this task; live runs and integration require separate user authorization.

## Attempts

| # | Summary | Result |
|---|---------|--------|
| 1 | draft field mismatch + Cursor/Start guards + tests | Cursor timed out; coordinator completed review and offline verification |

## Forbidden

- merge / push / reset / delete branch
- touch main working copy
- secrets / .env / financial accounts
- live CDP / real sends
