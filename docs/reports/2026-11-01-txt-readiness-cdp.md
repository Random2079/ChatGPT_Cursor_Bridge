# TXT readiness CDP — 2026-11-01

Starting commit f64efd3, main checkout/branch unchanged. No push/merge.

## What was wrong

Actual composer is a ProseMirror DIV with contenteditable=true/role=textbox but NO id/testid.
The upload probe queried only id/testid, unlike the existing send adapter's semantic fallback.
Actual ancestry metadata is in work/txt-readiness-dom-20261101.json. This explains the proven
composer_scope_missing/no-ready result. Independent CDP response timeouts were also observed;
their underlying cause is not claimed solved by a selector fix.

React had cleared FileList after handing off files. It was incorrect to infer missing upload
from input.files=0; real uploaded composer cards remained. Initial broad filename-label probe
also allowed READY when two attachments were present, a false-positive risk closed here.

## Fix

- Unique semantic composer selector (including idless role=textbox), supported modern roots.
- Only genuine composer cards count: group/composer-attachment or explicit fixture chip testid.
  No filename mention or transcript entry can act as a card.
- Exactly one card with the expected filename, no progress/spinner/error; two settled reads.
  Empty FileList is allowed when the actual finished card exists. Input size still validated
  when available. Unexpected additional cards or failed upload stop immediately, no retry.
- Added mouseMoved to the existing CDP press/release path; actual removal controls are
  hover-only. No OS input, native file dialog, architecture/UI rewrite or journal change.

## Real read-only proof and draft cleanup

Known own synthetic files were identified from v2/v3 persisted event logs:
bridge_context_op_b916129b9c4d.txt and bridge_context_op_e1be90f5bb62.txt.
No other file/card was touched. Two-card probe: READY=false/unexpected_attachments.
After CDP removal of only the v2 card, existing v3 TXT: READY=true, cardCount1, uploading=false,
failed=false, inputHits=[], fileOk=false. Two stable samples completed. This proves actual
uploaded TXT readiness with a React-cleared FileList; it is not proof of Send or GPT reading.

Proof: work/txt-single-card-proof-20261101.json. Earlier metadata/probes: work/txt-readiness-*.json.
The remaining own v3 card was then removed only from unsent draft for a clean new UI test.
Files, messages, and v2/v3 uncertain journals were preserved; journal hashes unchanged.
Composer draft0/cards0 checked: work/txt-readiness-clean-composer-20261101.json.
Temporary CDP focus-emulation was used for read-only diagnostics and restored in finally;
it was not added to production or used to bypass any guard.

## One new conditional UI E2E: FAIL before upload/Send

Current owner request explicitly allowed one E2E if attachment readiness was confirmed and
journal clean. That condition was met using a new disposable v4 project and empty separate
sessions. Old blocked operations were never retried/cleared. Real production React/WebView
DOM start→preview→confirm buttons ran, with real provider factory and runner, max2/600s.

Task 28cda3cf-8136-40c8-84f8-ac2968ad306c; operation 5e713ce4-d91c-40d5-a03b-24b16f3f74dc.
Outcome error/needs_user: attachment target remains hidden after Page.bringToFront.
This is activation BEFORE chooser/upload/insert/Send. Cursor0, no output or host check, no
GPT completion. ARM=false finally; original hello/protected seeds/main history/sessions
unchanged. No new submission attempt after this outcome.

Evidence: work/txt-ui-e2e-20261101-v4/result.json and sandbox/state. Full E2E NOT passed.
The remaining blocker is native Chrome activation from real UI, separate from readiness.

## Verification

43 offline tests passed; 2 CDP-fixture cases deselected. Suites cover actual production JS
in jsdom, idless composer, cleared FileList, duplicate editors/cards, filename lookalikes,
error/progress, plain filename mention, no retry for failed/foreign cards, ACK and provider
guards. Real existing TXT stable-ready evidence is separate above, not a mock result.
git diff --check passed. No React source or architecture changes, no push/merge.
