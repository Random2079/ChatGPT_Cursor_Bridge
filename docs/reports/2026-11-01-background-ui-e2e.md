# Background TXT UI E2E — PASS, 2026-11-01

Main checkout: C:/Dev/DS/ChatGPT_Cursor_Bridge, codex/bridge-react-r1. Starting commit458c558.
Queue/status canon MAP.md. No push/merge. No user project or old hello rerun.

## Root cause and correction

Backend attachment helper required document visibility=visible, restored the native Chrome
window and called Page.bringToFront. That conflated a usable CDP renderer with Windows native
foreground. The real UI simply propagated the backend failure; no additional user activation
button was necessary. Earlier restore-and-visible changes conflicted with the background goal.

Removed native visibility/resize gate, bringToFront and window restore from upload path.
Added small scoped/reentrant background_page CDP context: Emulation.setFocusEmulationEnabled
for the pinned renderer only, released in finally. Native window/tab activation never occurs.
Readiness/connection, complete send/attachment/ACK and correlated reply reading use it.
Nested page-state reads cannot release an outer send's context. Stop/uncertain still stop;
release failure never causes an automatic resend. Pin/submit latch/digest journal unchanged.
The send context is entered after the original nonblocking adapter send-lock, via a default
nullcontext hook in the base adapter. Concurrent calls are refused immediately rather than
queued behind the background lease. This final lock placement was verified after the live
run by offline regressions; the normal single-send sequence is unchanged, no live repeat.

Fresh pin-tab restoration uses Target.createTarget(background=true), retaining target ID
and exact live conversation validation; no foreground /json/new fallback. Existing UI gains
one plain background-status sentence, no new buttons, architecture or consent changes.

## No-Send background menu proof

work/background-menu-proof-20261101.json: Chrome initially minimized. CDP emulation opened
the exact upload menu; native windowId/bounds/state unchanged, Windows foreground unchanged.
No upload or Send; emulation disabled in finally. This proved renderer activity could be
supplied independently of OS focus before any new live cycle.

## Real full UI run

Owner explicitly requested one disposable E2E if ready. Fresh project, nonce, clean separate
journal, max2 executor/600s, provider cap240s. Real shared production WebView host and compiled
React bundle with real provider factory (not fixture agents). Actual enabled DOM buttons
«Начать работу» and «Подтвердить и запустить» used; no direct backend confirm_start invocation.
The test-owned WebView itself started minimized/focus=false (supported pywebview options),
so its launch did not disturb the user's foreground. No OS input or screenshot capture.

Task b8f0fdf4-8904-4811-81d6-71c7c3629a90, state complete:

1. TXT bridge_context_op_b5e351396c83.txt: READY, inputHits empty after React reset.
   GPT execute and confirmed ACK; operation709f62ba-dd95-4be6-b407-9dd253227a7e outcome ok.
2. Real Cursor CLI default-agent, model auto, **1 execution**, created only txt_ui_result.txt.
3. Real host python check_result.py: exit0, skipped=false, stdout TXT_UI_CHECK_OK.
4. TXT bridge_context_op_39f28209fdbe.txt carries host/diff report: READY, inputHits empty.
   GPT complete; operationf9f69579-0037-4a4b-a9bf-ee566c5c0aa4 outcome ok.
5. Actual React DOM displayed «Работа завершена». scope_valid=true; exact output bytes
   independently read. Output SHA256915bd8883f47bb6e91147437a7f531b6b5124dd58450c882a7c891d401f16dc1.

Runtime audit rejected any Page.bringToFront/Target.activateTarget/Browser.setWindowBounds:
**zero attempts**. Native Chrome remained minimized with exactly the same bounds/windowId.
Foreground sampler contained one HWND throughout: foreground unchanged. No claim about
general game FPS/performance or prolonged reliability, only measured focus/window state.

ARM=false finally. Old hello, seed files, primary task-history and prior sessions unchanged.
Old uncertain journals intact. Test window closed; primary older Bridge window was not
automatically restarted, avoiding any focus change. Ordinary restart loads updated code.
Existing pywebview polling/disposal error may print during test-window teardown after PASS;
it did not affect task/host/response/UI acceptance and was not expanded into another fix.

Evidence (ignored local runtime): work/txt-ui-background-e2e-20261101/result.json, isolated
sandbox/state and project_loop_artifacts/b8f0fdf4-8904-4811-81d6-71c7c3629a90.json.
Never rerun work/txt_ui_background_e2e_once_20261101.py or the completed old hello.

## Verification / boundaries

- 125 offline tests passed,1 skipped,2 CDP fixtures deselected: background scopes, readiness,
  actual JS virtualized ACK, stable reply, provider, runner, upload helper and R2 guards.
- 40 background/connection/restore/binding tests passed separately; sets overlap (do not sum).
- Existing stale fake signatures were corrected to accept the already-existing attachment
  keyword; no production guard weakened to satisfy these tests.
- 18 React tests and TypeScript/Vite production build passed. git diff --check clean.
- Final send-lock/background/actual-JS/reply regressions: 89 passed,1 skipped after the lock
  placement check. Counts overlap prior suites and must not be added as distinct tests.
- One controlled synthetic task demonstrated the full background chain. No blanket
  authorization for future Live Send, no arbitrary user-project or parallel-agent acceptance.
  Default safe launcher remains DISARMED.
