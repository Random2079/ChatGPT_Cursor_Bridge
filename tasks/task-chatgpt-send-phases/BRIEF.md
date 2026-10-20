# Task chatgpt-send-phases

Base d053e6b; isolated branch ai/task-chatgpt-send-phases.

Goal: replace ChatGPT immediate insert/click with exact insert, bounded scoped readiness,
one submit attempt and confirmation of one new user turn. Preserve pin, draft, journal,
foreground, relay limits and Stop/PAUSE; no automatic retries.

Coverage: actual production JS in a persistent offline Node DOM, Python adapter/Engine,
loss of response/ack, delayed controls, DOM replacements, ambiguous composers/buttons,
modern H4 user bubbles, cancellation, process restart and durable source recovery.

Forbidden: live sends, real SQLite content access/modification, merge/push/reset,
journal deletion/resolution, design/launcher changes and changes in other projects.
Read-only CDP structure diagnosis is allowed; no insert/click is executed live.

Allowed next tasks: none. Stop after report and commit; integration/live need user approval.
