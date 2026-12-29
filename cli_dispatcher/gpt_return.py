"""Automatic GPT return of completed Cursor answers (multi-agent reverse channel).

Independent durable queue + expect FIFO per chat_id. Delivery is gated by
process-local gpt_return_auth (not Project Loop host_send_gate). Restart keeps
queued/expected items; the arm switch itself stays disarmed.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

RESULT_OPEN = '<<<BRIDGE_RESULT>>>'
RESULT_CLOSE = '<<<END_BRIDGE_RESULT>>>'
OWNER_MANUAL_RETURNS = 'owner-manual-returns.json'
_READY_TO_RETURN = ('pending', 'held_draft', 'held_streaming', 'held_pin', 'held_busy')
_MAX_DEFERRED_RETRIES = 2
_DEFER_BEFORE_INSERT = {
    'insert_trusted_edit_changed': 'held_draft',
    'insert_composition_active': 'held_draft',
    'insert_draft_present': 'held_draft',
    'insert_streaming': 'held_streaming',
    'insert_latest_assistant_not_complete': 'held_streaming',
    'insert_composer_blocker': 'held_busy',
    'insert_thread_changed': 'held_busy',
}
# Explicit maps refine held_* for known pre-Send conflicts. New transitional
# composer/UI reasons are classified by held_status_for_uncommitted_failure —
# do not grow this table one reason at a time.
_DEFER_BEFORE_SEND = {
    'preflight_user_edit_or_composition': 'held_draft',
    'preflight_composer_text_mismatch': 'held_draft',
    'preflight_streaming': 'held_streaming',
    'preflight_latest_assistant_not_complete': 'held_streaming',
    'preflight_composer_blocker': 'held_busy',
    'preflight_send_button_disabled': 'held_busy',
    'preflight_send_button_missing': 'held_busy',
    'preflight_send_button_ambiguous': 'held_busy',
    'preflight_editor_model_unavailable': 'held_busy',
    'preflight_composer_replaced': 'held_busy',
}
# Auto-resume is unsafe after an unverified cleanup, possible manual delivery, or identity loss.
_STICKY_UNCOMMITTED = frozenset({
    'manual_delivery_unconfirmed',
    'preflight_draft_cleanup_unverified',
    'insert_document_changed',
    'preflight_document_or_stop_changed',
    'insert_controller_stopped',
    'insert_controller_cancelled',
    'preflight_controller_stopped',
    'preflight_controller_cancelled',
})


def held_status_for_uncommitted_failure(reason: str, *, has_insert_timing: bool = True) -> str | None:
    """Map an uncommitted return failure to held_* for safe resume, else None.

    Policy: before Send is committed, temporary composer/UI unavailability defers.
    Sticky only when auto-retry would be unsafe (manual candidate, stop/rebind).
    A committed Send attempt never reaches this helper.
    """
    text = str(reason or '')
    if not text or text in _STICKY_UNCOMMITTED:
        return None
    if text.startswith('insert_attachment_') and text != 'insert_attachment_present':
        return None
    # B-IMG.9.6: ownership of the card is a hard fact, not a transient UI state.
    # Re-running would re-upload the same file, so never auto-retry these.
    if text in ('preflight_attachment_ownership_unconfirmed', 'insert_attachment_ownership_unconfirmed',
                'insert_attachment_upload_failed', 'preflight_attachment_upload_failed'):
        return None
    if text in _DEFER_BEFORE_SEND:
        return _DEFER_BEFORE_SEND[text]
    if not has_insert_timing and text in _DEFER_BEFORE_INSERT:
        return _DEFER_BEFORE_INSERT[text]
    if text.startswith('preflight_'):
        body = text[len('preflight_'):]
        if body in ('streaming', 'latest_assistant_not_complete'):
            return 'held_streaming'
        if body in (
                'user_edit_or_composition', 'composer_text_mismatch',
                'draft_or_composition'):
            return 'held_draft'
        if body in ('document_or_stop_changed', 'controller_stopped', 'controller_cancelled'):
            return None
        return 'held_busy'
    if text.startswith('insert_'):
        body = text[len('insert_'):]
        if body in ('document_changed', 'controller_stopped', 'controller_cancelled'):
            return None
        if body in ('streaming', 'latest_assistant_not_complete'):
            return 'held_streaming'
        if body in (
                'trusted_edit_changed', 'composition_active', 'draft_present',
                'draft_or_composition'):
            return 'held_draft'
        return 'held_busy'
    if text.startswith('permit_'):
        sticky = ('disarm', 'stop', 'binding', 'pin', 'document', 'cancelled')
        if any(token in text for token in sticky):
            return None
        return 'held_busy'
    return None
_CURSOR_OPEN = '<<<CURSOR_TASK>>>'
_CURSOR_CLOSE = '<<<END_CURSOR_TASK>>>'


def sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def sanitize_answer(text: str) -> str:
    """Neutralize markers that would be re-captured as Bridge commands."""
    body = (text or '').replace('\r\n', '\n').replace('\r', '\n').strip()
    body = body.replace(_CURSOR_OPEN, '‹CURSOR_TASK›').replace(_CURSOR_CLOSE, '‹END_CURSOR_TASK›')
    body = body.replace(RESULT_OPEN, '‹BRIDGE_RESULT›').replace(RESULT_CLOSE, '‹END_BRIDGE_RESULT›')
    return body


def format_return(*, project_id: str, chat_id: str, task_id: str, alias: str, text: str,
                  has_attachments: bool = False, compactions: dict | None = None) -> str:
    body = sanitize_answer(text)
    if not body:
        if not has_attachments:
            raise ValueError('пустой ответ Cursor')
        # An agent may return ONLY an image. Keep the envelope valid without inventing text.
        body = 'Смотри вложение.'
    return (
        f'{RESULT_OPEN}\n'
        f'project_id: {project_id}\n'
        f'chat_id: {chat_id}\n'
        f'task_id: {task_id}\n'
        f'alias: {alias}\n'
        f'---\n'
        + compaction_header(compactions)
        + f'{body}\n'
        f'{RESULT_CLOSE}'
    )


def _metric(value):
    """Known count only. Missing, unproven or negative data stays 'unknown'."""
    if type(value) is not int or value < 0:
        return 'unknown'
    return str(value)


def compaction_header(compactions) -> str:
    """Compaction counters for CursorCLI results. No fields at all when not applicable.

    They follow the ``---`` divider so the receipt envelope stays byte-compatible
    with the installed extension: its header matcher reads exactly the identity
    lines up to ``alias`` and then requires the divider. Moving these lines above
    the divider would break delivery receipts without an extension update.

    Three lines only: how many summaries were detected, how many were detected
    during this task, and why a field is not trustworthy. A detected zero is
    printed as ``0`` — it is an observation, not a proof of no compaction.
    """
    if not isinstance(compactions, dict):
        return ''
    reason = compactions.get('reason')
    reason = reason if isinstance(reason, str) and reason else ''
    return (f'context_compactions: {_metric(compactions.get("total"))}\n'
            f'compactions_during_task: {_metric(compactions.get("during_task"))}\n'
            + (f'compactions_note: {reason}\n' if reason else ''))

def looks_like_bridge_result(text: str) -> bool:
    sample = text or ''
    return RESULT_OPEN in sample or RESULT_CLOSE in sample


class AnswerTracker:
    """Per-pin stability tracker. Startup/rebind seeds; never emits history."""

    def __init__(self):
        self._state: dict[str, dict] = {}

    def reset_pin(self, pin: str):
        self._state.pop(pin, None)

    @staticmethod
    def _still_generating(snap: dict) -> bool:
        """True only while Cursor is actually generating.

        ``streaming`` comes from a composer Stop control. After completion Cursor
        sometimes leaves a Stop-looking control while Send is already back —
        that must not block the return queue. Never cleared by a bare timeout.
        """
        if not snap.get('streaming'):
            return False
        # Send visible in the same composer ⇒ generation finished even if a
        # Stop node still matches the loose DOM filter.
        if snap.get('sendReady') is True:
            return False
        return True

    def observe(self, pin: str, snap: dict) -> str | None:
        if not pin or not isinstance(snap, dict) or snap.get('ok') is not True:
            return None
        text = str(snap.get('last') or '').strip()
        digest = sha(text) if text else ''
        row = self._state.get(pin)
        if row is None:
            self._state[pin] = dict(seeded=digest, pending='', pending_digest='', done=digest)
            return None
        if self._still_generating(snap):
            row['pending'] = ''
            row['pending_digest'] = ''
            return None
        if not text:
            return None
        if digest == row.get('done') or digest == row.get('seeded'):
            return None
        if digest != row.get('pending_digest'):
            row['pending'] = text
            row['pending_digest'] = digest
            return None
        row['done'] = digest
        row['seeded'] = digest
        row['pending'] = ''
        row['pending_digest'] = ''
        return text


class GptReturnQueue:
    """Durable expect list + result queue + sent digests."""

    def __init__(self, root: Path, *, extension=False, on_delivery=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'queue.json'
        self._lock = threading.RLock()
        self._changed = threading.Condition(self._lock)
        self._data = self._load()
        self.extension = extension
        self._on_delivery = None
        if extension:
            self._recover_legacy_attempts()
        self._on_delivery = on_delivery

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault('version', 1)
        data.setdefault('expects', [])
        data.setdefault('items', [])
        data.setdefault('sent_digests', [])
        return data

    def _save(self):
        write_state(self.path, json.dumps(self._data, ensure_ascii=False, indent=2))

    def snapshot(self, *, pending_binding: str | None = None) -> dict:
        with self._lock:
            return dict(
                expects=list(self._data['expects']),
                items=list(self._data['items']),
                pending=sum(1 for item in self._data['items']
                            if item.get('status') in _READY_TO_RETURN
                            and (pending_binding is None or
                                 (pending_binding and item.get('gpt_binding') == pending_binding))),
                sending=sum(1 for item in self._data['items'] if item.get('status') == 'sending'),
                sent=sum(1 for item in self._data['items'] if item.get('status') == 'sent'),
                uncertain=sum(1 for item in self._data['items'] if item.get('status') == 'uncertain'),
            )

    def apply_owner_manual_returns(self):
        """Close owner-confirmed items before exposing this queue to the relay."""
        try:
            batch = json.loads((self.root / OWNER_MANUAL_RETURNS).read_text(encoding='utf-8'))
        except FileNotFoundError:
            return
        if not isinstance(batch, dict) or batch.get('version') != 1 or not isinstance(batch.get('items'), list):
            raise ValueError('invalid owner return confirmations')
        with self._lock:
            items = list(self._data['items'])
            indexes = {item['item_id']: i for i, item in enumerate(items)}
            for entry in batch['items']:
                if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) and entry[k]
                                                         for k in ('item_id', 'task_id', 'digest')):
                    raise ValueError('invalid owner return identity')
                index = indexes.get(entry['item_id'])
                if index is None:
                    raise ValueError('owner-confirmed return missing from queue')
                item = items[index]
                if any(entry[k] != item.get(k) for k in ('task_id', 'digest')):
                    raise ValueError('owner-confirmed return identity changed')
                if item.get('status') == 'sending':
                    raise ValueError('owner-confirmed return still has an active attempt')
                if item.get('status') == 'sent' or (item.get('status'), item.get('detail')) == ('archived', 'manually_delivered'):
                    continue
                items[index] = dict(item, status='archived', detail='manually_delivered',
                                    previous_status=item.get('status'), previous_detail=item.get('detail', ''),
                                    updated_at=time.time())
            if items != self._data['items']:
                self._save_extension_changes(dict(items=items))

    def confirm_owner_manual_return(self, item_id, task_id, digest):
        """Record an owner confirmation and archive that exact queue item."""
        item = next((row for row in self.snapshot()['items'] if row.get('item_id') == item_id), None)
        if item is None or item.get('task_id') != task_id or item.get('digest') != digest:
            raise ValueError('owner-confirmed return identity changed')
        if item.get('status') == 'sending':
            raise ValueError('owner-confirmed return still has an active attempt')
        if item.get('status') not in (*_READY_TO_RETURN, 'not_attempted', 'archived'):
            raise ValueError('owner-confirmed return is not waiting for delivery')
        path = self.root / OWNER_MANUAL_RETURNS
        try:
            batch = json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            batch = dict(version=1, items=[])
        if not isinstance(batch, dict) or batch.get('version') != 1 or not isinstance(batch.get('items'), list):
            raise ValueError('invalid owner return confirmations')
        entry = dict(item_id=item_id, task_id=task_id, digest=digest)
        if not any(row.get('item_id') == item_id for row in batch['items'] if isinstance(row, dict)):
            batch = dict(batch, items=[*batch['items'], entry])
            write_state(path, json.dumps(batch, ensure_ascii=False, indent=2) + '\n')
        self.apply_owner_manual_returns()
        closed = next(row for row in self.snapshot()['items'] if row.get('item_id') == item_id)
        return dict(closed)

    def mark_return_payload_too_large(self, item_id, frame_bytes):
        """Leave a permanently oversized result visible and out of automatic delivery."""
        with self._lock:
            items = list(self._data['items'])
            for index, item in enumerate(items):
                if item.get('item_id') != item_id:
                    continue
                if item.get('status') not in _READY_TO_RETURN or item.get('extension_attempt'):
                    return False
                items[index] = dict(item, status='not_attempted', detail='return_payload_too_large',
                                    previous_status=item.get('status'), previous_detail=item.get('detail', ''),
                                    payload_frame_bytes=int(frame_bytes or 0), updated_at=time.time())
                self._save_extension_changes(dict(items=items))
                return True
            return False

    def expect(self, *, project_id, chat_id, task_id, alias='', gpt_binding='', binding_epoch=None) -> dict:
        with self._lock:
            for item in self._data['expects']:
                if item.get('task_id') == task_id and item.get('chat_id') == chat_id:
                    return dict(item, duplicate=True)
            row = dict(
                expect_id=uuid.uuid4().hex,
                project_id=project_id,
                chat_id=chat_id,
                task_id=task_id,
                alias=alias or '',
                gpt_binding=gpt_binding,
                at=time.time(),
            )
            if binding_epoch is not None:
                row['binding_epoch'] = binding_epoch
            self._data['expects'].append(row)
            self._save()
            return dict(row, duplicate=False)

    def pending_chats(self, *, admit=None) -> list[str]:
        with self._lock:
            seen = []
            for item in self._data['expects']:
                if admit is not None and not admit(item):
                    continue
                chat = item.get('chat_id')
                if chat and chat not in seen:
                    seen.append(chat)
            return seen

    def match_answer(self, chat_id: str, text: str, *, task_id=None, admit=None) -> dict | None:
        """FIFO expect for this chat → durable return item. Concurrent chats independent."""
        body = sanitize_answer(text)
        if not body or looks_like_bridge_result(text):
            return None
        with self._lock:
            idx = next((i for i, item in enumerate(self._data['expects'])
                        if item.get('chat_id') == chat_id
                        and (admit is None or admit(item))
                        and (task_id is None or item.get('task_id') == task_id)), None)
            if idx is None:
                return None
            expects = list(self._data['expects'])
            expect = expects.pop(idx)
            return self._record_answer(expect, body, expects)

    def record_completed_answer(self, *, project_id, chat_id, task_id, alias, gpt_binding, text,
                                attachments=None, binding_epoch=None, return_intent_ns=None,
                                compactions=None):
        """Save a CLI result directly, without a durable intermediate expect."""
        body = sanitize_answer(text)
        if not body and not attachments:
            return None
        if looks_like_bridge_result(text):
            return None
        with self._lock:
            if return_intent_ns is not None and return_intent_ns <= self._data.get('return_stop_cutoff_ns', 0):
                return dict(status='cancelled', detail='stopped', duplicate=True)
            expects = list(self._data['expects'])
            expect = dict(project_id=project_id, chat_id=chat_id, task_id=task_id,
                          alias=alias, gpt_binding=gpt_binding, attachments=list(attachments or ()))
            if binding_epoch is not None:
                expect['binding_epoch'] = binding_epoch
            if isinstance(compactions, dict):
                expect['compactions'] = dict(compactions)
            expects = [row for row in expects if (row.get('task_id'), row.get('chat_id')) != (task_id, chat_id)]
            return self._record_answer(expect, body, expects)

    def _record_answer(self, expect, body, expects):
        digest = sha(expect['task_id'] + '\0' + expect['chat_id'] + '\0' + body)
        if digest in self._data['sent_digests']:
            self._save_extension_changes(dict(expects=expects))
            return dict(status='duplicate_sent', digest=digest, **expect)
        for item in self._data['items']:
            same_task = (item.get('task_id'), item.get('chat_id')) == (expect['task_id'], expect['chat_id'])
            if ((self.extension and same_task) or (
                    item.get('digest') == digest and item.get('status') not in ('error', 'cancelled'))):
                self._save_extension_changes(dict(expects=expects))
                return dict(item, duplicate=True)
        payload = format_return(
            project_id=expect['project_id'], chat_id=expect['chat_id'],
            task_id=expect['task_id'], alias=expect.get('alias') or '', text=body,
            has_attachments=bool(expect.get('attachments')),
            compactions=expect.get('compactions'))
        # B-IMG.7: attachments are stored ON the item, so they can only ever reach the
        # task they were produced for. B-IMG.7.1: metadata only; bytes travel in chunks.
        attachments = []
        for raw in (expect.get('attachments') or ()):
            try:
                attachments.append(raw.meta() if hasattr(raw, 'meta') else dict(raw))
            except Exception:
                continue
        item = dict(
            item_id=uuid.uuid4().hex,
            project_id=expect['project_id'],
            chat_id=expect['chat_id'],
            task_id=expect['task_id'],
            alias=expect.get('alias') or '',
            gpt_binding=expect.get('gpt_binding', ''),
            text=body,
            payload=payload,
            digest=digest,
            status='pending',
            detail='',
            created_at=time.time(),
            updated_at=time.time(),
        )
        if 'binding_epoch' in expect:
            item['binding_epoch'] = expect['binding_epoch']
        if attachments:
            item['attachments'] = attachments
            # Internal only: lets the relay serve chunks. Never sent in the offer.
            paths = []
            for raw in (expect.get('attachments') or ()):
                p = getattr(raw, 'path', None) or (raw.get('path') if isinstance(raw, dict) else None)
                if p:
                    paths.append(str(p))
            if paths:
                item['attachment_paths'] = paths
        if self.extension:
            item['return_transport'] = 'extension'
        self._save_extension_changes(dict(expects=expects, items=[*self._data['items'], item]))
        return dict(item)

    def _recover_legacy_attempts(self):
        """Older CDP could put an attempted delivery back in pending."""
        items = list(self._data['items'])
        for index, item in enumerate(items):
            if item.get('return_transport') == 'extension' or item.get('extension_attempt'):
                continue
            status = item.get('status')
            if status in ('pending', 'sending', 'held_pin'):
                # Legacy entries lack an attempt latch. Only the other held
                # states prove that Send had not been reached.
                items[index] = dict(item, status='uncertain', detail='legacy_send_unproven',
                                    previous_detail=item.get('detail', ''), updated_at=time.time())
            elif status in _READY_TO_RETURN:
                items[index] = dict(item, return_transport='extension')
        if items != self._data['items']:
            self._save_extension_changes(dict(items=items))

    def ready_items(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._data['items']
                    if item.get('status') in _READY_TO_RETURN]

    def _save_extension_changes(self, updates):
        with self._changed:
            previous = self._data
            self._data = dict(previous, **updates)
            try:
                self._save()
            except Exception:
                self._data = previous
                raise
            self._changed.notify_all()
            if self._on_delivery and 'items' in updates:
                # All relay updates replace rows in place and preserve their order.
                for before, after in zip(previous['items'], updates['items']):
                    if before is not after:
                        self._delivery_transition(before, after)

    def _delivery_transition(self, before, after):
        if not self._on_delivery:
            return

        def terminal(item):
            status = item.get('status')
            if status == 'not_attempted' and item.get('detail') in (
                    'insert_outcome_unreported', 'stopped', 'insert_controller_cancelled',
                    'insert_controller_stopped'):
                return None
            return status if status in ('sent', 'uncertain', 'not_attempted', 'failed', 'refused') else None

        outcome = terminal(after)
        if outcome and outcome != terminal(before):
            try:
                self._on_delivery(outcome, after)
            except Exception:
                pass  # The outcome is already durable. Notification must not invalidate an ACK.

    def archive_stale_returns(self, channel):
        from cli_dispatcher.native_channel import screen_return

        with self._lock:
            items = list(self._data['items'])
            changed = False
            isolated = channel.get('isolated') is True
            poll_binding = str(channel.get('binding_id') or '')
            for index, item in enumerate(items):
                if item.get('status') not in _READY_TO_RETURN:
                    continue
                item_binding = str(item.get('gpt_binding') or '')
                if isolated:
                    # Other channels keep their waiting results. Unknown origin is
                    # not auto-delivered and is not archived by a foreign poll.
                    if not item_binding or (poll_binding and item_binding != poll_binding):
                        continue
                verdict = screen_return(item, channel)
                if not verdict['allowed']:
                    items[index] = dict(item, status='archived', detail=verdict['reason'],
                                        updated_at=time.time())
                    changed = True
            if changed:
                self._save_extension_changes(dict(items=items))

    def wait_for_return(self, binding, after, *, closing, timeout, binding_epoch=None):
        def ready():
            if closing.is_set():
                return True
            items = [item for item in self._data['items'] if item.get('gpt_binding') == binding
                     and (binding_epoch is None or item.get('binding_epoch') == binding_epoch)]
            if any(item.get('status') == 'sending' for item in items):
                return False
            first = next((item for item in items if item.get('status') in _READY_TO_RETURN), None)
            if first and first['item_id'] != after:
                return dict(item_id=first['item_id'], queued_at_ms=int(first['created_at'] * 1000))
            return False

        with self._changed:
            result = self._changed.wait_for(ready, timeout)
            return result if isinstance(result, dict) else None

    def wake_return_watchers(self):
        with self._changed:
            self._changed.notify_all()

    def record_return_probe(self, binding, probe):
        with self._lock:
            items = list(self._data['items'])
            item_id = probe.get('item_id')
            for index, item in enumerate(items):
                if item.get('gpt_binding') != binding:
                    continue
                if item_id and item['item_id'] != item_id:
                    continue
                if not item_id and item.get('status') not in _READY_TO_RETURN:
                    continue
                if probe['at_ms'] < int(item['created_at'] * 1000):
                    return
                diagnostics = dict(item.get('extension_diagnostics') or {})
                diagnostics['probes'] = [*diagnostics.get('probes', []), probe][-32:]
                items[index] = dict(item, extension_diagnostics=diagnostics)
                self._save_extension_changes(dict(items=items))
                return

    @staticmethod
    def _trace_fields(item, timings=None, diagnostics=None):
        trace = item.get('extension_diagnostics') or {}
        diagnostics = diagnostics or {}
        events = dict(trace.get('events', {}))
        for stage, event in diagnostics.get('events', {}).items():
            previous = events.get(stage)
            if previous is None or event.get('at_ms', 0) >= previous.get('at_ms', 0):
                events[stage] = event
        return dict(
            extension_timing_ms={**item.get('extension_timing_ms', {}), **(timings or {})},
            extension_diagnostics=dict(
                **{key: trace[key] for key in ('probes',) if key in trace},
                build=trace.get('build') or diagnostics.get('build', ''),
                events=events,
            ),
        )

    def record_extension_trace(self, item_id, *, identity=None, timings=None, diagnostics=None) -> bool:
        with self._lock:
            items = list(self._data['items'])
            for index, item in enumerate(items):
                if item.get('item_id') != item_id:
                    continue
                if identity is not None:
                    insert = item.get('extension_insert') or {}
                    if not all(insert.get(key) == value for key, value in identity.items()):
                        return False
                elif 'first_poll' in item.get('extension_timing_ms', {}):
                    return True
                items[index] = dict(item, **self._trace_fields(item, timings, diagnostics))
                self._save_extension_changes(dict(items=items))
                return True
            return False

    def reserve_extension_insert(self, item_id, identity, timings, diagnostics=None) -> bool:
        """Remove the result from polling before the document can touch its composer."""
        with self._lock:
            items = list(self._data['items'])
            for index, item in enumerate(items):
                if (item.get('item_id') == item_id and item.get('gpt_binding') == identity['binding_id']
                        and item.get('status') in _READY_TO_RETURN and not item.get('extension_attempt')
                        and item.get('digest') not in self._data['sent_digests']):
                    items[index] = dict(item, status='not_attempted', detail='insert_outcome_unreported',
                                        extension_insert=identity, updated_at=time.time(),
                                        **self._trace_fields(item, timings, diagnostics))
                    self._save_extension_changes(dict(items=items))
                    return True
            return False

    def note_extension_failure(self, item_id, identity, reason, timings, diagnostics=None, *, allow_defer=True) -> str:
        with self._lock:
            items = list(self._data['items'])
            for index, item in enumerate(items):
                insert = item.get('extension_insert') or {}
                if item.get('item_id') != item_id or not all(insert.get(k) == v for k, v in identity.items()):
                    continue
                if item.get('status') in ('not_attempted', 'sending', 'uncertain') and not (
                        item.get('extension_attempt') or {}).get('receipt'):
                    uncommitted = item.get('status') == 'not_attempted' and not item.get('extension_attempt')
                    if uncommitted and item.get('detail') != 'insert_outcome_unreported':
                        return 'recorded'  # A late generic failure must not hide the first terminal reason.
                    items[index] = dict(item, detail=reason, updated_at=time.time(),
                                        **self._trace_fields(item, timings, diagnostics))
                    held = held_status_for_uncommitted_failure(
                        reason, has_insert_timing='insert' in timings)
                    retries = item.get('extension_deferred_retries', 0)
                    can_defer = allow_defer and held and uncommitted and retries < _MAX_DEFERRED_RETRIES
                    if can_defer:
                        items[index]['status'] = held
                        items[index]['extension_deferred_retries'] = retries + 1
                        items[index].pop('extension_insert')
                    self._save_extension_changes(dict(items=items))
                    return 'deferred' if can_defer else 'recorded'
            return ''

    def begin_extension_attempt(self, item_id, attempt, timings, diagnostics=None, *, isolated=False) -> bool:
        """Persist the sole possible submit for this result before granting Send."""
        with self._lock:
            items = list(self._data['items'])
            binding = attempt.get('binding_id')
            if isolated:
                if any(item.get('status') == 'sending' and item.get('gpt_binding') == binding
                       for item in items):
                    return False
            elif any(item.get('status') == 'sending' for item in items):
                return False
            for index, item in enumerate(items):
                insert = item.get('extension_insert')
                if (item.get('item_id') == item_id and insert
                        and all(attempt.get(k) == v for k, v in insert.items())
                        and item.get('status') == 'not_attempted' and item.get('detail') == 'insert_outcome_unreported'
                        and item.get('digest') not in self._data['sent_digests']):
                    items[index] = dict(item, status='sending', detail='extension_attempt_committed',
                                        extension_attempt=attempt, updated_at=time.time(),
                                        **self._trace_fields(item, timings, diagnostics))
                    self._save_extension_changes(dict(items=items))
                    return True
            return False

    def finish_extension_attempt(self, item_id, identity, outcome, turn_id='', reason='',
                                 timings=None, diagnostics=None) -> bool:
        with self._lock:
            items = list(self._data['items'])
            for index, item in enumerate(items):
                attempt = item.get('extension_attempt') or {}
                if item.get('item_id') != item_id or not all(attempt.get(k) == v for k, v in identity.items()):
                    continue
                receipt = attempt.get('receipt')
                if receipt is not None:
                    return receipt == [outcome, turn_id]
                if item.get('status') not in ('sending', 'uncertain'):
                    return False
                items[index] = dict(item, status=outcome, detail=reason or 'extension_receipt', updated_at=time.time(),
                                    extension_attempt=dict(attempt, receipt=[outcome, turn_id]),
                                    **self._trace_fields(item, timings, diagnostics))
                digests = self._data['sent_digests']
                if outcome == 'sent' and item.get('digest') and item['digest'] not in digests:
                    digests = ([item['digest']] + digests)[:500]
                self._save_extension_changes(dict(items=items, sent_digests=digests))
                return True
            return False

    def expire_extension_attempts(self, owner, now):
        with self._lock:
            items = list(self._data['items'])
            changed = False
            for index, item in enumerate(items):
                attempt = item.get('extension_attempt')
                if (item.get('status') == 'sending' and attempt
                        and (attempt['owner'] != owner or now >= attempt['receipt_deadline'])):
                    detail = item.get('detail')
                    items[index] = dict(item, status='uncertain',
                                        detail=detail if detail != 'extension_attempt_committed' else 'extension_receipt_missing',
                                        updated_at=now)
                    changed = True
            if changed:
                self._save_extension_changes(dict(items=items))

    def mark(self, item_id: str, status: str, detail: str = '') -> dict | None:
        with self._lock:
            for item in self._data['items']:
                if item.get('item_id') != item_id:
                    continue
                before = dict(item) if self._on_delivery else item
                item['status'] = status
                item['detail'] = detail[:240]
                item['updated_at'] = time.time()
                if status == 'sent':
                    digest = item.get('digest')
                    if digest and digest not in self._data['sent_digests']:
                        self._data['sent_digests'] = ([digest] + list(self._data['sent_digests']))[:500]
                self._save()
                self._changed.notify_all()
                self._delivery_transition(before, item)
                return dict(item)
            return None

    def cancel_all(self, detail='stopped'):
        with self._lock:
            self._data['expects'] = []
            for item in self._data['items']:
                if item.get('status') in (
                        'pending', 'held_draft', 'held_streaming', 'held_pin', 'held_busy', 'sending'):
                    item['status'] = 'uncertain' if item.get('extension_attempt') else 'cancelled'
                    item['detail'] = detail
                    item['updated_at'] = time.time()
            self._data['return_stop_cutoff_ns'] = max(self._data.get('return_stop_cutoff_ns', 0), time.time_ns())
            self._save()


class GptReturnService:
    """Observe Cursor answers for expected chats and deliver to pinned GPT."""

    def __init__(
        self,
        root: Path,
        *,
        read_answer=None,
        inspect_gpt=None,
        deliver=None,
        on_answered=None,
        extension_config=None,
        require_binding_epoch=False,
        allow_extension_return=None,
        on_relay_event=None,
        on_delivery=None,
    ):
        self.root = Path(root)
        self.extension_config = Path(extension_config) if extension_config is not None else None
        self._require_binding_epoch = require_binding_epoch
        self.queue = GptReturnQueue(self.root, extension=self.extension_config is not None,
                                    on_delivery=on_delivery)
        self.tracker = AnswerTracker()
        self._tracker_binding = None
        self.read_answer = read_answer
        self.inspect_gpt = inspect_gpt
        self.deliver = deliver
        self.on_answered = on_answered
        self._lock = threading.RLock()
        self._extension_protocol = None
        self._extension_endpoint = None
        self._check_extension_endpoint = None
        self._manual_returns_loaded = False
        self.relay_health = ''
        self._on_relay_event = on_relay_event
        self._closed = False
        self._allow_extension_return = allow_extension_return
        self.detail = 'Автовозврат в GPT выключен'
        self.last_error = ''

    def view(self) -> dict:
        from cli_dispatcher import gpt_return_auth
        from cli_dispatcher.extension_gpt_bind import read_config
        auth = gpt_return_auth.status()
        binding = None
        if self.extension_config is not None:
            binding = read_config(self.extension_config).get('binding_id')
            if not isinstance(binding, str):
                binding = ''
        snap = self.queue.snapshot(pending_binding=binding)
        return dict(
            gpt_return=dict(
                armed=bool(auth.get('armed')),
                mode=auth.get('mode') or 'disarmed',
                detail=auth.get('detail') or self.detail,
                pending=snap['pending'],
                sending=snap['sending'],
                expects=len(snap['expects']),
                sent=snap['sent'],
                uncertain=snap['uncertain'],
                last_error=self.last_error,
                relay_health=self.relay_health,
            )
        )

    def arm(self) -> dict:
        from cli_dispatcher import gpt_return_auth
        with self._lock:
            gpt_return_auth.arm_on()
            self.detail = 'Автовозврат в GPT включён'
        return self.view()

    def stop(self) -> dict:
        from cli_dispatcher import gpt_return_auth
        with self._lock:
            gpt_return_auth.stop()
            self.queue.cancel_all('stopped')
            self.detail = 'Автовозврат в GPT выключен'
        return self.view()

    def expect(self, *, project_id, chat_id, task_id, alias='', gpt_binding='', binding_epoch=None) -> dict:
        return self.queue.expect(
            project_id=project_id, chat_id=chat_id, task_id=task_id, alias=alias,
            gpt_binding=gpt_binding, binding_epoch=binding_epoch)

    def note_answer(self, chat_id: str, text: str, *, task_id=None, admit=None) -> dict | None:
        return self._answer_saved(self.queue.match_answer(chat_id, text, task_id=task_id, admit=admit))

    def note_completed_answer(self, **answer):
        with self._lock:
            if self._closed:
                return None
            item = self.queue.record_completed_answer(**answer)
        return self._answer_saved(item)

    def _answer_saved(self, item):
        if item and item.get('status') not in ('duplicate_sent',) and not item.get('duplicate'):
            callback = self.on_answered
            if callable(callback):
                try:
                    callback(item)
                except Exception:
                    pass
        return item

    def poll_answers(self) -> list[dict]:
        """Read each expected chat once. Concurrent expects on different chats are safe."""
        out = []
        if not callable(self.read_answer):
            return out
        admit = None
        if self._require_binding_epoch:
            from cli_dispatcher.native_channel import read_config, runtime_epoch, screen_return

            try:
                channel = runtime_epoch(self.extension_config, read_config(self.extension_config), required=True)
            except (OSError, ValueError, TypeError):
                return out
            stamp = (channel['binding_id'], channel['epoch'])
            if self._tracker_binding != stamp:
                self.tracker = AnswerTracker()
                self._tracker_binding = stamp

            def admit(item):
                return screen_return(item, channel)['allowed']

        for chat_id in self.queue.pending_chats(admit=admit):
            try:
                snap = self.read_answer(chat_id)
            except Exception as exc:
                self.last_error = str(exc)[:200]
                continue
            text = self.tracker.observe(chat_id, snap if isinstance(snap, dict) else {})
            if not text:
                continue
            item = self.note_answer(chat_id, text, admit=admit)
            if item:
                out.append(item)
        return out

    def process_ready(self, *, max_items=4) -> list[dict]:
        """Deliver pending returns when GPT is idle, pinned, and draft-free."""
        from cli_dispatcher import gpt_return_auth
        if self.extension_config is not None:
            self._ensure_extension_endpoint()
            return []
        reports = []
        if gpt_return_auth.stopped() or not gpt_return_auth.status().get('armed'):
            self.detail = gpt_return_auth.status().get('detail') or self.detail
            return reports
        for item in self.queue.ready_items()[:max_items]:
            report = self._deliver_one(item)
            reports.append(report)
            if report.get('held'):
                # Keep later items; GPT is not ready — do not burn the queue.
                break
        return reports

    def poll(self) -> dict:
        if self.extension_config is not None:
            self._ensure_extension_endpoint()
            self.poll_answers()
            return self.view()
        self.poll_answers()
        self.process_ready()
        return self.view()

    def _ensure_extension_endpoint(self):
        from cli_dispatcher.gpt_return_protocol import GptReturnProtocol, extension_return_endpoint

        with self._lock:
            if self._closed:
                return
            if self._extension_protocol is None:
                self._extension_protocol = GptReturnProtocol(
                    self.queue, self.extension_config, allow_return=self._allow_extension_return,
                    require_binding_epoch=self._require_binding_epoch)
            self._extension_protocol.reconcile()
            if not self._manual_returns_loaded:
                try:
                    self.queue.apply_owner_manual_returns()
                except (OSError, ValueError):
                    if self.relay_health != 'manual_returns_unverified' and self._on_relay_event:
                        self._on_relay_event('manual_returns_unverified')
                    self.relay_health = 'manual_returns_unverified'
                    return
                self._manual_returns_loaded = True
            if self._extension_endpoint is None and self.extension_config.is_file():
                previous = self.relay_health
                def report(event, **details):
                    if self._on_relay_event and event != previous:
                        self._on_relay_event(event, **details)

                endpoint = extension_return_endpoint(self._extension_protocol, on_event=report)
                try:
                    self._check_extension_endpoint = endpoint.__enter__()
                except OSError as exc:
                    self.last_error = 'extension_return_endpoint_unavailable'
                    self.relay_health = str(exc) if str(exc) in ('owner_conflict', 'discovery_unreadable') else 'startup_failed'
                else:
                    self._extension_endpoint = endpoint
                    self.last_error = ''
                    self.relay_health = 'ready'
            elif self._check_extension_endpoint is not None:
                self.relay_health = self._check_extension_endpoint()
            else:
                self.relay_health = 'config_missing'

    def close(self):
        with self._lock:
            self._closed = True
            if self._extension_endpoint is not None:
                self._extension_endpoint.__exit__(None, None, None)
                self._extension_endpoint = None
                self._check_extension_endpoint = None

    def _deliver_one(self, item: dict) -> dict:
        from cli_dispatcher import gpt_return_auth
        item_id = item['item_id']
        if not gpt_return_auth.status().get('armed') or gpt_return_auth.stopped():
            return dict(ok=False, held=True, reason='disarmed', item_id=item_id)
        gate = self._gpt_gate()
        if gate.get('ok') is not True:
            status = {
                'composer_draft': 'held_draft',
                'busy': 'held_streaming',
                'streaming': 'held_streaming',
                'pin_mismatch': 'held_pin',
                'pin_missing': 'held_pin',
                'not_ready': 'held_busy',
            }.get(gate.get('reason'), 'held_busy')
            self.queue.mark(item_id, status, gate.get('reason') or status)
            self.detail = 'Автовозврат: ждёт GPT (' + str(gate.get('reason') or status) + ')'
            return dict(ok=False, held=True, reason=gate.get('reason'), item_id=item_id)
        if not callable(self.deliver):
            self.queue.mark(item_id, 'held_busy', 'deliver_unconfigured')
            return dict(ok=False, held=True, reason='deliver_unconfigured', item_id=item_id)
        ticket = gpt_return_auth.claim()
        if ticket is None:
            return dict(ok=False, held=True, reason='disarmed', item_id=item_id)
        self.queue.mark(item_id, 'sending', '')
        try:
            result = self.deliver(item['payload'], item=item, ticket=ticket)
        except Exception as exc:
            if not gpt_return_auth.redeem(ticket):
                pass
            self.queue.mark(item_id, 'pending', str(exc)[:160])
            self.last_error = str(exc)[:200]
            return dict(ok=False, held=False, reason='error', item_id=item_id, error=str(exc)[:160])
        if not gpt_return_auth.redeem(ticket):
            self.queue.mark(item_id, 'pending', 'ticket_revoked')
            return dict(ok=False, held=False, reason='ticket_revoked', item_id=item_id)
        status = result if isinstance(result, str) else 'sent'
        if status == 'sent':
            self.queue.mark(item_id, 'sent', '')
            self.detail = 'Автовозврат: ответ передан в GPT'
            self.last_error = ''
            return dict(ok=True, result='sent', item_id=item_id)
        hold = {
            'composer_draft': 'held_draft',
            'busy': 'held_streaming',
            'streaming': 'held_streaming',
            'pin_mismatch': 'held_pin',
        }.get(status)
        if hold:
            self.queue.mark(item_id, hold, status)
            return dict(ok=False, held=True, reason=status, item_id=item_id)
        self.queue.mark(item_id, 'pending', status)
        return dict(ok=False, held=False, reason=status, item_id=item_id)

    def _gpt_gate(self) -> dict:
        if not callable(self.inspect_gpt):
            return dict(ok=True, reason='inject_skip')
        try:
            snap = self.inspect_gpt()
        except Exception as exc:
            return dict(ok=False, reason='inspect_error', detail=str(exc)[:160])
        if not isinstance(snap, dict):
            return dict(ok=False, reason='not_ready')
        if snap.get('ok') is True:
            return dict(ok=True, reason=snap.get('reason') or 'ready')
        reason = str(snap.get('reason') or 'not_ready')
        return dict(ok=False, reason=reason)


_READ_ANSWER_JS = None


def read_cursor_answer_js(pin: str) -> str:
    global _READ_ANSWER_JS
    if _READ_ANSWER_JS is None:
        from cli_dispatcher.cursor_answer_copy import _READ_ANSWER_JS as script
        _READ_ANSWER_JS = script
    return _READ_ANSWER_JS.replace('PIN', json.dumps(pin), 1)
