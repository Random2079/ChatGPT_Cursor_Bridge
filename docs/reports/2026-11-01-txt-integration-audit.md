# TXT integration audit — 2026-11-01

Main checkout: `C:/Dev/DS/ChatGPT_Cursor_Bridge`, `codex/bridge-react-r1`.

## Implementation

Existing Auto commit `a5fade3` already wires large prompts through
`ChromeGptProvider → materialize_prompt_attachment → DispatcherChatGPTAdapter → CdpFileAttach`.
`ProjectLoopRunner` uses this provider without another transport or architecture.
The original prompt digest and pending operation are persisted before provider side effects.

Review changes:

- ACK no longer accepts arbitrary text containing the expected instruction as a substring.
  Exact normalized instruction, optionally prefixed by a filename named in the instruction
  and a known Document label, is required. Pin, new turn identity, transcript overlap,
  operation token and one-submit latch remain mandatory.
- Chooser receives a production baseline/Stop guard, checked before interaction, while
  polling the menu and before setting files. Always disable chooser interception on exit.
- Tests execute actual JS helpers and use the real runner/provider/packer with an offline
  adapter to verify host checks, completion, persisted pending before upload and no retry
  after uncertain. Fake adapter/executor tests do not constitute live GPT/Cursor acceptance.

## New live acceptance: FAIL before delivery

One owner-authorized, isolated attempt only. Production DesktopService and ProjectLoopRunner;
not a native UI click. Max 2 executor rounds, 600 seconds, provider cap 240 seconds.
Task `242ec5d4-ba0c-4b4a-8c71-7fe2f1d03256`.

Prompt: 8638 characters, materialized TXT; composer instruction: 297 characters.
Stopped because upload-from-computer menu did not appear. Chooser/upload/insert/Send were
not reached. Cursor executions: 0. Target file absent. Protected seed files and completed
old hello bytes unchanged. ARM disabled in finally. Session/task diagnostics preserved;
no retry and no clearing of guards.

During review, Page.bringToFront had been removed. It was absent during this attempt.
Read-only postflight reports visibility=hidden, draft=0, fileCount=0, authenticated exact
test pin, legacy state manually_checked with 3 blocked digests unchanged, Cursor CLI found.
The page's submitted DOM flag belongs to an older operation, not evidence of this attempt.
Original bringToFront behaviour has been restored. Its role in the failure is plausible,
but not proven by a second live attempt; no second attempt was authorized/run here.

Evidence (local, ignored): `work/txt-runner-acceptance-20261101/` contains preview,
exclusive attempt marker, result, postflight and isolated sandbox/state/events/artifacts.
Never rerun `work/txt_runner_acceptance_once.py` or the old completed hello.

## Shortcuts and actual application

- `Bridge.lnk`: Python312/pythonw → main `launch_react_r2.py`, cwd main checkout.
- `Bridge R2 — DISARMED.lnk`: same Python → old detached
  `C:/Dev/DS/_ai_sandboxes/ChatGPT_Cursor_Bridge/bridge-react-r2-fix/launch_react_r2.py`.
- Closed only the idle old launcher PID4348, launched main shortcut. Main PID21756 and
  real React→Python ui-startup acknowledgement seq105 confirm main window initialization.
  No native UI automation tool available: no screenshot or real Stop-button acceptance.
- Both .lnk files SHA256-backed-up under `work/shortcut-backup-20261101/`.
  Automatic approval review rejected deletion of the old .lnk because earlier user-window
  acceptance was required. The subsequent direct request was approved after additional evidence of actual main-root restart (PID23792, startup seq106, unchanged task-history SHA) and clarification of the latest explicit permission to delete only the stale .lnk. Only that old .lnk was removed. No folder/data deletion or indirect workaround. Main shortcut is Bridge.

No push/merge. Original projects, profiles, existing runtime histories and guards retained.

## Verification evidence

- Initial selected series: 128 passed, including two real-CDP tests on a local HTML fixture
  (no ChatGPT/Cursor messages); those are transport fixture checks, not live GPT E2E.
- Two new runner→production Chrome provider→TXT tests passed independently.
- Final broad offline series (fixture-CDP cases excluded): 210 passed, one pre-existing
  stale preview-drift test failed. R3 now stores the effective command per project;
  that old test mutated an unused service fallback. Updated it to change the actual
  catalog binding, retaining the same no-provider-call assertion. Rechecked service +
  attachment suites: **36 passed, 2 fixture-CDP cases deselected**. The broad suite was
  not rerun after this test-only correction.
- React Vitest: **18 passed**. TypeScript/Vite production build passed. `git diff --check` passed.
- Sandbox-limited initial pytest invocation failed on temporary-directory permissions;
  successful checks above ran with access to actual Windows TEMP. No test failure hidden.
