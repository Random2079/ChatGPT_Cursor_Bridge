# Draft guards: reviewed result

Base: 312498d. Branch: ai/task-draft-guards. No integration or live CDP.

## Cause

Prep diagnosis consumed composerDraft while the actual ChatGPT page snapshot returns draft. A nonempty draft was not a readiness blocker. Seed preparation also returned already=True on an existing SEND marker before checking the composer. Cursor snapshots did not expose the existing Prompt text; insertion could replace it.

## Fix

- Canonical/legacy ChatGPT draft extraction; check draft before seed/already paths.
- Typed composer blockers stop GUI Prep (PREP_BLOCK) and direct run_prep before any switch/seed. Missing/unreadable composers block readiness.
- Cursor snapshot exposes promptDraft; check current composer before agent selection and intended composer after a confirmed switch. Failed checks stop all subsequent Prep actions.
- GUI Start validates the actual selected pair in both directions. Direct Engine Start/Resume also checks both CDP composers before consuming the source response. Drafts are preserved; manual clearing and explicit Resume restore normal processing.
- Both in-page insert guards reject any existing draft, even one equal to outbound text. Cursor checks that the inserted payload is still present immediately before click; a changed composer is not submitted.
- Existing pin checks, SQLite journal gates, foreground guard, PAUSE/STOP, relay limits and dedup remain. No journal schema/path changes, database clearing or bypass. Existing test assertions retained; old fake states now expose composer metadata.

## Independent verification

Full suite from this worktree:
python -B -m pytest tests -q -ra --ignore=tests/test_engine_mock.py -p no:cacheprovider --basetemp work/pytest-draft-final-02
Result: 191 passed in 40.85s (146 previous + 45 new regression cases).

GUI controllers separately (fake adapters/dialogs, no real Tk): 12 passed, 62 deselected in 1.98s, basetemp work/pytest-draft-gui-final-01.
Mock smoke: python -B tools/run_mock_bridge.py; 3 relays, STOPPED at max_relays, separate retained mock journal. No live journal created in this worktree.

Coverage includes empty/nonempty composers on both sides, existing SEND marker, missing seed, equal payload/draft, saved Cursor draft after switching agents, unreadable/missing composers, actual GUI Prep/Start methods, both starting directions, direct Engine Start/Resume/recreation, source preservation and max-relay termination. Existing process-restart SEND_UNCERTAIN and journal tests pass.

## Executor and limits

One cursor-dispatch attempt: 20261020-164224-93cb4dba timed out after 600.58s with empty result/stdout/stderr. Partial changes were independently reviewed, corrected and expanded by the coordinator. Executor test claims were not used as verification. The ASR notification shown by the user is not sufficient to establish the timeout cause. No security settings changed or executable launcher used.

Native Tk test_engine_mock.py remains excluded due to the previously observed Windows/Tk crash. No real GUI window or live browser/CDP sends were run by the coordinator. Manual GUI checks and live CDP remain unverified; integration and any live test require separate user authorization. Main working branch remains 312498d.
