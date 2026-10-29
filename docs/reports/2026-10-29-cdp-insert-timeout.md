# CDP insert timeout investigation — 2026-10-29

Task: `341aa899-19f1-49d3-9930-e0f3051b4afd`, baseline `6dd5bbf`.

## Established facts

The call chain is `insert_js(text,pin,token,baseline)` → DispatcherChatGPTAdapter._evaluate_send_phase → parent adapter → SyncCdp.evaluate → SyncCdp._submit → _AsyncCdp.evaluate → _AsyncCdp.call → WebSocket Runtime.evaluate. The 1921-character outbound prompt receives a 2-second insert budget. Async response wait receives the same 2 seconds; the synchronous thread wait receives 3 seconds including its margin. awaitPromise=False is used for the mutating expression; no asynchronous browser Promise is intentionally awaited.

Python 3.12 aliases asyncio.TimeoutError, concurrent.futures.TimeoutError and built-in TimeoutError. At 6dd5bbf, _submit caught the completed inner response timeout as if its outer wait expired and rewrote it to `CDP call timed out after 3.00s`. Offline reproduction against the exact baseline revision with an already-failed Future returned `CDP call timed out after 1.00s` after 0.0 seconds. This proves a diagnostic defect, not why the renderer took longer than its deadline. The recorded task lasted about 2.05 seconds, consistent with the inner 2-second response deadline rather than an actual 3-second outer wait.

## Read-only evidence from the selected test target

One WebSocket connection with Runtime.enable disabled; no focus, navigation, clicks, insert, Send or replay of either task. At this later observation:

- HTTP target metadata: 235 ms; connection: 125 ms.
- Runtime.evaluate noop: 31 ms round trip, measured JS 0 ms.
- Read-only state: 125 ms round trip, measured JS ~0.1 ms; page complete and hidden.
- Existing window.__bridgeChatGptSendOp was present, submitted=false, referenced a connected composer, and had text length 1921. This proves the original insert reached JavaScript and began modifying the page; it does not establish when it finished or when its reply was available.
- A second read-only check hashed the existing operation text in the browser. Digest matched the saved task digest `4b6e4ff78a1754030ecd60f0dbed2946a05745157339610886fe3beacd37d753`. No text was returned. It reported 15 ms round trip, JS ~5.6 ms.
- Composer textContent length was 1872; exact innerText reader length was 1970 against expected 1921, exact comparison false. Different contenteditable newline representations are a candidate follow-up; no text normalization or guard relaxation was applied. This postmortem mismatch is NOT proof of the original timeout cause.
- Uncertain fingerprint before/after both probes stayed `4e2c3b9f7553d657d5a8b094d797443bba87b6c3292c3f85001e50b5403c5cca`; blocked_count=2. No reset/retry/new project loop occurred.

The historical 2-second delay cannot be assigned uniquely to synchronous JS, renderer scheduling/layout/input handlers, reply delivery or waiter scheduling from the old logs. Current fast read-only RTT is not evidence that the old call was fast. Browser execution already started is not rolled back by cancelling a Python Future.

## Minimal correction and instrumentation

Only bridge/cdp/client.py behavior is changed: preserve the exception of a completed inner Future; cancel only a genuinely pending outer wait; never accept a racing late success after an outer timeout. Inner response timeouts now name method and measured elapsed time. Budgets, mutation expressions, ACK floor, no-resend and uncertain guards are unchanged.

Opt-in stdlib DEBUG logger `bridge.cdp.client` reports thread submit, async call start, JSON encoding elapsed, WebSocket send start/end, reader response received, response wait timeout/cancellation and outer wait completion/expiration. Fields contain method, request id, sizes and timings only. It adds no CDP commands and logs no JS, message body, URL, key or token. Keep websockets logger WARNING to avoid third-party protocol payload dumps when debugging.

Cursor Auto run `20261029-173401-5f777619` timed out after 302 seconds with partial client/test changes. Coordinator reproduced the baseline independently, reviewed the patch, fixed unconditional timeout logging after wait_for already cancelled its Future, and retained no-success-on-race behavior.

## Verification

`python -m pytest tests/test_cdp_timeout_cancel.py tests/test_cli_dispatcher_chrome_virtualized.py tests/test_chatgpt_send_phases.py tests/test_chatgpt_send_dom_integration.py tests/test_cdp_promise_collected.py -q -p no:cacheprovider --tb=short`

Result: **95 passed, 1 skipped**. Offline network stand-ins/DOM fixtures only. Tests cover timeout identity/propagation, cancellation, late success race, privacy of DEBUG logs, response timeout logging, existing send-phase pin/ACK/no-retry behavior. The live readonly probes are separate from these tests.

An initial coordinator probe using a real asyncio loop stalled in the restricted environment and only that probe process was stopped. The successful baseline reproduction used a completed Future and no network. One command was not launched because automatic permission review timed out; its allowed single retry was split into smaller commands and succeeded. Neither issue was a Chrome send attempt.

Local diagnostic artifacts (not committed):
- C:/Dev/DS/ChatGPT_Cursor_Bridge/work/cdp-timeout-label-baseline.json
- C:/Dev/DS/ChatGPT_Cursor_Bridge/work/cdp-readonly-20261029/result.json
- C:/Dev/DS/ChatGPT_Cursor_Bridge/work/cdp-readonly-20261029/exact_draft.json
- C:/Dev/DS/ChatGPT_Cursor_Bridge/work/cdp-readonly-20261029/timings.log

## Conclusion

Historical insert timeout root cause: **not proven**. Misleading 2s/3s classification: proven and fixed. Read-only evidence confirms a draft for the exact blocked task, not a completed live cycle. No new live attempt is authorized by this investigation. Next: offline regression for contenteditable multiline serialization against the existing exact-reader contract; preserve uncertain and do not replay either payload.
