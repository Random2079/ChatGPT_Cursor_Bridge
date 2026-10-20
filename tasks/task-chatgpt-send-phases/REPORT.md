# ChatGPT phased send — technical report

Base: d053e6b. Branch: ai/task-chatgpt-send-phases. No merge or live sends.

## Confirmed cause versus hypothesis

The old ChatGPTCdpAdapter sent in one synchronous evaluate: insertion, immediate Send
lookup, then a synthetic click event followed by btn.click(). It climbed ancestors and
finally searched all document buttons; it checked only filled length and did not confirm
a new user turn. An offline execution of the old JS reproduced the exact logged
no Отправить/Send button after insert when the input handler schedules readiness later.
The immediately-ready case produced two click events. Actual timing of the failed live
attempt is not recoverable from the log; the delay is a supported hypothesis, not a
claimed observation of that attempt.

Read-only diagnosis on the unique pinned Bridge test target found the current UI uses
an anonymous ProseMirror textbox, ComposerLayoutRoot/data-composer-body controls and
H4.sr-only headers with group/user-message bubbles. There were no article/data-role
user roots. The new baseline reader recognizes five user turns without returning their
content. This count is NOT evidence that the failed test pong 1 was delivered. No input,
Send, Enter, navigation, real journal inspect or resolve was performed.

## Implementation

- bridge/adapters/chatgpt_send_js.py: unique editable composer, explicit composer-body/
  ComposerLayoutRoot/test-id/form scope; never body/global Send. Known test-id, localized
  aria labels or exact Send submit text; unknown submit controls are ignored. Exact text
  verification, pin checks in every phase, actual DOM node/root identity and a token.
- INSERT is attempted once. Readiness uses bounded Python polling (default 8s). The ready
  button must still be the same node at CLICK. A latch is set BEFORE one native click;
  there is no synthetic click chain, Enter fallback or repeat submit evaluate.
- ACK is read-only (default 15s): exactly one appended matching user turn, unchanged
  baseline prefix and a new identity. Native turn IDs are preferred. For the observed
  H4 UI, only an H4.sr-only UI header with a direct group/user-message bubble and one
  whitespace-pre-wrap content node qualifies. Ephemeral WeakMap node identities and
  transcript-root references reject rerendered old bubbles. No DOM attributes are stamped.
  Body text containing fake You said headers and old identical messages do not acknowledge.
- CDP evaluates use awaitPromise=false and at most 2s outer waits (readiness/ack calls
  further clamp to remaining deadline). Stop/PAUSE are checked before and after each
  evaluate, between polls and before submit. An already-dispatched CDP command cannot be
  recalled; a lost result remains unknown. Calls are serialized by a nonblocking adapter
  lock. Poll loops never repeat insertion or submit.
- Engine passes cancellation only to the ChatGPT adapter. durable_submit exposes an
  optional cancel callback without changing Cursor/mock signatures. Existing journal
  reservations and errors remain fail closed. No schema, dedup, pin, FG or relay-limit
  bypass. None is returned only after ChatGPT UI acknowledgement, so unknown results
  cannot turn into engine OK. This is UI acceptance evidence, not server durability proof.

Compatibility: a new send requires a pinned /c/ conversation even if an adapter was
constructed with require_conversation=False. The old run_live_test.py home bootstrap is
therefore refused; it is NOT the recommended next test route (it may seed Cursor first).
Use the reviewed GUI flow with an existing dedicated pinned Bridge test conversation.
No attempt was made to loosen the pin or implement a new bootstrap architecture.

## Verification

Coordinator verification from this worktree:
- Full headless: 250 passed in 50.66s (191 previous + 59 new cases), command:
  python -B -m pytest tests -q -ra --ignore=tests/test_engine_mock.py -p no:cacheprovider --basetemp work/pytest-cg-final-01
- Actual JS/Node DOM integration alone: 47 passed in 7.83s (work/pytest-cg-modern-02).
- GUI controllers separately: 12 passed, 62 deselected in 1.87s (work/pytest-cg-gui-final-01).
- Strict pin-change assertion separately: 1 passed (work/pytest-cg-pin-strict-01).
- Headless mock: 3 relays, STOPPED at max_relays; separate retained mock journal.
- git diff --check passes. Main working tree clean at d053e6b; no journal/FG/Cursor/GUI source changes.
The first full coordinator run found two old DOM fixtures missing window (236 passed,
2 failed). Those fixtures were corrected without weakening assertions; final run is green.
Native test_engine_mock.py is excluded due to the previously observed Windows/Tk crash;
GUI-controller tests use fake widgets/dialogs and adapters. Node fixtures execute actual
JS synchronously in a persistent context, but do not emulate Chrome/React completely.
Real insertion, dynamic Send activation and end-to-end live confirmation remain untested.

One cursor-dispatch run 20261020-171803-ac2192cc timed out at 600.72s with empty stdout/
result/stderr. The coordinator reviewed, corrected and expanded its partial changes;
no automatic retry. No security settings changed. The main branch remains d053e6b.
Real send_journal.sqlite3, -wal and -shm were only byte-hashed with shared read handles;
all three hashes/lengths matched after checks. No SendJournal object was opened on them.

## Next safe manual check — do not perform automatically

1. Do not press Resume/Start/Prep to bypass the outstanding operation. Stop and close ALL
   Bridge instances normally before examining a stable journal copy. Do not clear drafts
   yet: first record the exact /c/ URL, visible draft and the relevant conversation segment.
2. In the pinned Bridge test chat find whether a NEW user bubble test pong 1 exists at
   the 22:15:25 attempt, after the corresponding test ping 1 exchange. An older identical
   bubble, an assistant echo, an empty composer or the log is insufficient proof. If the
   position cannot be established, leave the operation unresolved.
3. Copy the CLOSED journal plus existing WAL/SHM into a fresh evidence directory. Never
   run the ordinary inspect CLI against the original just to read it: opening SendJournal
   performs schema/recovery writes. The commands below inspect only the evidence copy:

```powershell
$projectPath = 'C:\Dev\DS\ChatGPT_Cursor_Bridge'
$sourceJournal = Join-Path $projectPath 'work\send_journal.sqlite3'
$evidencePath = Join-Path $projectPath ('work\journal-review-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $evidencePath -ErrorAction Stop | Out-Null
foreach ($suffix in @('', '-wal', '-shm')) {
    $sourceFile = $sourceJournal + $suffix
    if (Test-Path -LiteralPath $sourceFile) {
        Copy-Item -LiteralPath $sourceFile -Destination (Join-Path $evidencePath ('send_journal.sqlite3' + $suffix)) -ErrorAction Stop
    }
}
python -B -m bridge.send_journal --journal (Join-Path $evidencePath 'send_journal.sqlite3') inspect --json
```

4. Match operation_id, recipient pin, exact preserved source/payload and created_at from the
   COPY (copy recovery may change updated_at, so do not use it as the send time) to the manual UI evidence. Only after an explicit human decision resolve the
   ORIGINAL operation: confirmed-delivered if the new user turn is proven; abandoned
   if non-delivery is established and that operation is deliberately retired. Both
   outcomes keep the original source message forbidden to repeat. If unsure, no resolve.

```powershell
# MUTATES ORIGINAL — choose exactly one outcome only after manual verification.
python -B -m bridge.send_journal --journal 'C:\Dev\DS\ChatGPT_Cursor_Bridge\work\send_journal.sqlite3' resolve OP_ID --outcome confirmed-delivered --note 'Manual evidence: exact chat URL and new user turn at the failed attempt'
# Or, when proven undelivered and deliberately retired:
python -B -m bridge.send_journal --journal 'C:\Dev\DS\ChatGPT_Cursor_Bridge\work\send_journal.sqlite3' resolve OP_ID --outcome abandoned --note 'Manual evidence: no new user turn; retire without retry'
```

Do not force resolution if the owner process is reported live. Do not delete the DB.
These recovery commands were NOT executed by the coordinator.

5. After a separately authorized integration and offline checks, use a fresh explicit
   run-id in BOTH ping and pong, clean composers on both sides, the intended Cursor
   agent and the dedicated ChatGPT /c/ pin, max_relays=2. The old source stays retired;
   new text is not permission to bypass an unresolved operation. No automatic seeds or
   live-runner retries. A further SEND_UNCERTAIN means PAUSE and manual evidence again.
