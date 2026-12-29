"""Bridge-owned request/commit/receipt protocol for GPT returns."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cli_dispatcher import gpt_return_auth
from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.desktop_lock import InstanceLock
from experiments.chrome_handoff.return_wire import (
    AUTH_HEADER, MAX_FRAME, RETURN_PATH, encode_return_frame, endpoint_path)

_SOURCE_FIELDS = frozenset(('kind', 'chat_id', 'document_id', 'lease'))
_OFFER_FIELDS = frozenset(('item_id', 'binding_id', 'grant', 'payload_sha256'))
_BINDING_STAMP = frozenset(('binding_id', 'binding_epoch'))

_ID = re.compile(r'[A-Za-z0-9_-]{1,80}')
_TOKEN = re.compile(r'[0-9a-f]{64}')
_REASON = re.compile(r'[a-z][a-z0-9_]{0,79}')
_VIEW_STAGES = ('insert_view_before', 'insert_view_after', 'preflight_first', 'preflight_last',
                'send_view', 'receipt_view')
_DIFF_STAGES = ('composer_mismatch', 'receipt_mismatch', 'composer_layout_difference')
_COMMIT_TRACE_STAGES = ('permit_request', 'commit_durable', 'commit_http_ready', 'native_http_received',
                        'native_frame_ready', 'worker_native_received', 'worker_reply_ready')
_STAGES = ('payload', 'prepare_reply', 'before_insert', 'after_insert', 'before_send', 'click', 'receipt',
           'before_cleanup', 'after_cleanup', 'trusted_edit',
           'receipt_observation', 'receipt_user_turn', 'receipt_rejection', 'receipt_attachment',
           'permit_reply', 'failure', 'turn_isolation', 'manual_candidate') + _VIEW_STAGES + _DIFF_STAGES + _COMMIT_TRACE_STAGES
_WAIT_STAGES = ('wait_dom', 'wait_poll', 'turn_isolation')
_METRICS = ('scrollTop', 'scrollHeight', 'clientHeight', 'clientWidth', 'composerHeight', 'bottomGap',
            'viewportHeight', 'viewportWidth', 'latestBottom')
_RECEIPT_STAGES = ('receipt_observation', 'receipt_user_turn', 'receipt_rejection')
_EDITOR_STATES = ('detached', 'replaced', 'user_edited', 'empty', 'expected_text', 'other_text',
                  'unreadable', 'unavailable')
_DOM_KINDS = frozenset(('text', 'textarea', 'div', 'p', 'br', 'hr', 'span', 'a', 'pre', 'code',
                       'ol', 'ul', 'li', 'strong', 'b', 'em', 'i', 'blockquote', 'table', 'tbody',
                       'thead', 'tr', 'th', 'td', 'section', 'other'))
_OFFER_SECONDS = 30
_ATTACHMENT_TRANSFER_SECONDS = 300
_SEND_SECONDS = 2
_RECEIPT_SECONDS = 60


def _denied(error):
    return dict(ok=False, error=error)


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _bounded_int(value, limit=10_000_000):
    return type(value) is int and 0 <= value <= limit


def _dom_region(nodes):
    return [{**{key: node[key] for key in ('depth', 'offset', 'length')},
             'kind': node['kind'] if node['kind'] in _DOM_KINDS else 'other'}
            for node in nodes[:16] if isinstance(node, dict)
            and isinstance(node.get('kind'), str)
            and _bounded_int(node.get('depth'), 10)
            and all(_bounded_int(node.get(key)) for key in ('offset', 'length'))]


def _short_text(value):
    """Bounded single-line text from the page (diagnostics only)."""
    if not isinstance(value, str):
        return ''
    text = ' '.join(value.split())
    return text[:96]


def _attachment_region(raw):
    """B-IMG.9.4: facts about the rendered attachment cards.

    Card count plus, for at most 4 cards, the attributes that the readiness check reads.
    Strings are clamped; nothing else from the page is retained.
    """
    if not isinstance(raw, dict):
        return None
    items = []
    source = raw.get('items')
    for node in (source if isinstance(source, list) else [])[:4]:
        if not isinstance(node, dict):
            continue
        tag = node.get('tag')
        items.append(dict(
            tag=tag if isinstance(tag, str) and tag.islower() and len(tag) <= 16 else 'other',
            title=_short_text(node.get('title')),
            alt=_short_text(node.get('alt')),
            label=_short_text(node.get('label')),
            text=_short_text(node.get('text')),
            busy=node.get('busy') is True,
            matched=node.get('matched') if _bounded_int(node.get('matched'), 4) else 0,
            matched_index=node.get('matched_index') if _bounded_int(node.get('matched_index'), 4) else -1,
        ))
    return dict(cards=raw.get('cards') if _bounded_int(raw.get('cards'), 64) else -1,
                names=raw.get('names') if _bounded_int(raw.get('names'), 4) else 0,
                items=items)


def _diagnostics(raw, stages=_STAGES):
    if not isinstance(raw, dict):
        return {}
    build = raw.get('build')
    events = {}
    source = raw.get('events')
    if isinstance(source, dict):
        for stage in stages:
            event = source.get(stage)
            if not isinstance(event, dict):
                continue
            at = event.get('at_ms')
            if type(at) is not int or not 0 < at <= 9_007_199_254_740_991:
                continue
            row = dict(at_ms=at)
            if _bounded_int(event.get('attempt_started_ms'), at):
                row['attempt_started_ms'] = event['attempt_started_ms']
            if _matches(_REASON, event.get('reason')):
                row['reason'] = event['reason']
            if type(event.get('hidden')) is bool:
                row['hidden'] = event['hidden']
            for key in ('document_focused', 'composer_focused'):
                if type(event.get(key)) is bool:
                    row[key] = event[key]
            if stage in _VIEW_STAGES:
                for key in ('composing', 'same_editor', 'same_main', 'at_latest', 'latest_node_changed'):
                    if type(event.get(key)) is bool:
                        row[key] = event[key]
                for key in ('turn_count', 'draft_changes', 'composer_mutations', 'thread_mutations'):
                    if _bounded_int(event.get(key), 10_000):
                        row[key] = event[key]
                for key in ('composer_mutation_at_ms', 'thread_mutation_at_ms'):
                    if _bounded_int(event.get(key), at):
                        row[key] = event[key]
                if event.get('composer_kind') in ('textarea', 'contenteditable', 'unavailable'):
                    row['composer_kind'] = event['composer_kind']
                if isinstance(event.get('attachment_region'), dict):
                    row['attachment_region'] = _attachment_region(event['attachment_region'])
            if stage == 'receipt_attachment' and isinstance(event.get('attachment_region'), dict):
                row['attachment_region'] = _attachment_region(event['attachment_region'])
            if stage == 'payload' or stage in _VIEW_STAGES:
                if _bounded_int(event.get('text_length')):
                    row['text_length'] = event['text_length']
                if _matches(_TOKEN, event.get('text_sha256')):
                    row['text_sha256'] = event['text_sha256']
            metrics = event.get('metrics')
            if isinstance(metrics, dict):
                row['metrics'] = {key: metrics[key] for key in _METRICS if key in metrics
                                  and type(metrics[key]) in (int, float) and abs(metrics[key]) <= 10_000_000}
            if stage in _DIFF_STAGES:
                for key in ('expected_length', 'actual_length', 'first_diff_index', 'removed_length',
                            'added_length', 'source_length'):
                    value = event.get(key)
                    if _bounded_int(value):
                        row[key] = value
                for key in ('removed', 'added'):
                    values = event.get(key)
                    if isinstance(values, list) and all(_bounded_int(value, 0x10ffff) for value in values[:24]):
                        row[key] = values[:24]
                if type(event.get('diff_truncated')) is bool:
                    row['diff_truncated'] = event['diff_truncated']
                if isinstance(event.get('dom_region'), list):
                    row['dom_region'] = _dom_region(event['dom_region'])
                for key in ('expected_code_point', 'actual_code_point'):
                    if key in event and (event[key] is None or type(event[key]) is int and 0 <= event[key] <= 0x10ffff):
                        row[key] = event[key]
                for key in ('expected_sha256', 'actual_sha256', 'source_sha256'):
                    if _matches(_TOKEN, event.get(key)):
                        row[key] = event[key]
            if stage in _RECEIPT_STAGES or stage in _DIFF_STAGES:
                if _matches(_REASON, event.get('snapshot_reason')):
                    row['snapshot_reason'] = event['snapshot_reason']
            if stage in _RECEIPT_STAGES or stage in ('turn_isolation', 'manual_candidate'):
                if _matches(_ID, event.get('turn_id')):
                    row['turn_id'] = event['turn_id']
            if stage == 'turn_isolation' and event.get('role') in ('user', 'assistant'):
                row['role'] = event['role']
            if stage in _RECEIPT_STAGES or stage in _VIEW_STAGES:
                if event.get('editor_state') in _EDITOR_STATES:
                    row['editor_state'] = event['editor_state']
            events[stage] = row
    return dict(build=build if _matches(_TOKEN, build) else '', events=events)


class GptReturnProtocol:
    def __init__(self, queue, config_path, *, clock=time.time, allow_return=None,
                 require_binding_epoch=False):
        self.queue = queue
        self.config_path = Path(config_path)
        self.clock = clock
        self.allow_return = allow_return
        self.require_binding_epoch = require_binding_epoch
        self.owner = secrets.token_hex(16)
        self.lock = threading.Lock()
        self.offer = None
        self._offers = {}
        self.reconcile()

    def _isolated_mode(self):
        try:
            return json.loads(self.config_path.read_text(encoding='utf-8')).get(
                'gpt_channel_registry') == 'isolated'
        except (OSError, ValueError, TypeError, AttributeError):
            return False

    def _current_offer(self, binding, item_id=None):
        if not self._isolated_mode():
            return self.offer
        if item_id is not None:
            return self._offers.get((binding, item_id))
        for key, offer in self._offers.items():
            if key[0] == binding:
                return offer
        return None

    def _store_offer(self, binding, offer):
        if not self._isolated_mode():
            self.offer = offer
            return offer
        item_id = offer['identity']['item_id']
        stale = [key for key in self._offers if key[0] == binding and key[1] != item_id]
        for key in stale:
            del self._offers[key]
        self._offers[(binding, item_id)] = offer
        return offer

    def _clear_offer(self, binding, grant=None, item_id=None):
        if not self._isolated_mode():
            if grant is None or (self.offer is not None and self.offer.get('grant') == grant):
                self.offer = None
            return
        drop = []
        for key, offer in self._offers.items():
            if key[0] != binding:
                continue
            if item_id is not None and key[1] != item_id:
                continue
            if grant is not None and offer.get('grant') != grant:
                continue
            drop.append(key)
        for key in drop:
            del self._offers[key]

    def _iter_offers(self):
        if self._isolated_mode():
            return list(self._offers.values())
        return [self.offer] if self.offer is not None else []

    def reconcile(self):
        with self.lock:
            now = self.clock()
            self.queue.expire_extension_attempts(self.owner, now)
            self._expire_attachment_offer(now)

    def watch(self, message, closing=None):
        closing = closing if closing is not None else threading.Event()
        fields = _SOURCE_FIELDS | {'after'}
        if (set(message) not in (fields, fields | _BINDING_STAMP)
                or not _matches(_ID, message.get('chat_id'))
                or not _matches(_ID, message.get('document_id'))
                or not _matches(_TOKEN, message.get('lease'))
                or (message['after'] != '' and not _matches(_ID, message['after']))):
            return _denied('invalid_return_request')
        try:
            with self._bound_source(message) as binding:
                if not binding:
                    return _denied('return_source_unverified')
            # Never keep the SQLite transaction or the request/commit lock while waiting.
            epoch = message.get('binding_epoch')
            ready = self.queue.wait_for_return(binding, message['after'], closing=closing, timeout=4,
                                               binding_epoch=epoch)
            if closing.is_set():
                return _denied('return_connection_lost')
            with self._bound_source(message) as current:
                if current != binding:
                    return _denied('return_source_unverified')
            result = dict(ok=True, ready=ready, binding_id=binding,
                          notification_at_ms=int(time.time() * 1000))
            if epoch is not None:
                result['binding_epoch'] = epoch
            return result
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            return _denied('return_state_unavailable')

    def _extension_authorization(self, binding):
        if self._isolated_mode():
            from contextlib import nullcontext
            from cli_dispatcher import gpt_channel_auth
            return nullcontext(gpt_channel_auth.return_generation(
                self.config_path.resolve().parent, binding))
        return gpt_return_auth.extension_authorization()

    def handle(self, message, *, release_commit=None):
        if not isinstance(message, dict):
            return _denied('invalid_return_request')
        kind = message.get('kind')
        fields = _SOURCE_FIELDS
        if kind == 'return_poll':
            if message.get('insert_guard') is not True:
                return _denied('return_extension_update_required')
            fields = fields | {'insert_guard'}
        elif kind == 'return_probe':
            fields = fields | {'probe'}
        elif kind in ('return_prepare', 'return_commit', 'return_fail'):
            fields = fields | _OFFER_FIELDS
            if kind == 'return_fail':
                fields = fields | {'reason'}
            if kind in ('return_commit', 'return_fail') and 'insert_at_ms' in message:
                fields = fields | {'insert_at_ms'}
        elif kind == 'return_ack':
            fields = fields | _OFFER_FIELDS | {'outcome', 'turn_id'}
            if 'reason' in message:
                fields = fields | {'reason'}
        elif kind == 'return_trace':
            fields = fields | _OFFER_FIELDS
        elif kind == 'return_chunk':
            # B-IMG.7.1: bytes travel in bounded frames, metadata stays in the offer.
            fields = fields | {'item_id', 'binding_id', 'grant', 'payload_sha256',
                              'attachment', 'index'}
        else:
            return _denied('invalid_return_request')
        if 'diagnostics' in message:
            fields = fields | {'diagnostics'}
        if 'binding_epoch' in message:
            fields = fields | _BINDING_STAMP
        diagnostics = _diagnostics(message.get('diagnostics'), _WAIT_STAGES if kind == 'return_poll' else _STAGES)
        if 'reason' in fields and not _matches(_REASON, message.get('reason')):
            return _denied('invalid_return_reason')
        if (set(message) != fields or not _matches(_ID, message.get('chat_id'))
                or not _matches(_ID, message.get('document_id'))
                or not _matches(_TOKEN, message.get('lease'))):
            return _denied('invalid_return_request')
        if kind not in ('return_poll', 'return_probe') and (
                not _matches(_ID, message.get('item_id'))
                or not _matches(_ID, message.get('binding_id'))
                or not _matches(_TOKEN, message.get('grant'))
                or not _matches(_TOKEN, message.get('payload_sha256'))):
            return _denied('invalid_return_request')
        if kind == 'return_ack':
            outcome, turn_id = message['outcome'], message['turn_id']
            if outcome not in ('sent', 'uncertain', 'not_attempted') or (
                    not _matches(_ID, turn_id) if outcome == 'sent' else turn_id != ''):
                return _denied('invalid_return_receipt')
        try:
            with self.lock, self._bound_source(message) as binding:
                if not binding:
                    return _denied('return_source_unverified')
                if 'binding_id' in message and message['binding_id'] != binding:
                    return _denied('return_grant_invalid')
                now = self.clock()
                if kind == 'return_probe':
                    return self._probe(binding, message['probe'])
                insert_at_ms = message.get('insert_at_ms')
                timings = ({'insert': insert_at_ms} if type(insert_at_ms) is int
                           and 0 < insert_at_ms <= 9_007_199_254_740_991 else {})
                if kind != 'return_trace':
                    self.queue.expire_extension_attempts(self.owner, now)
                source = dict(pin=message['chat_id'], binding_id=binding,
                              document_id=message['document_id'], lease_sha256=_digest(message['lease']))
                if 'binding_epoch' in message:
                    source['binding_epoch'] = message['binding_epoch']
                if kind == 'return_ack':
                    return self._ack(message, source, now, diagnostics)
                if kind in ('return_fail', 'return_trace'):
                    identity = dict(source, grant=message['grant'], payload_sha256=message['payload_sha256'])
                    if kind == 'return_trace':
                        recorded = self.queue.record_extension_trace(
                            message['item_id'], identity=identity, diagnostics=diagnostics)
                    else:
                        timings['return_fail'] = int(now * 1000)
                        with self._extension_authorization(binding) as generation:
                            offer = self._current_offer(binding, message['item_id'])
                            allow_defer = bool(offer and generation is not None
                                               and offer['identity']['generation'] == generation
                                               and now < offer['deadline']
                                               and offer['grant'] == identity['grant'])
                            outcome = self.queue.note_extension_failure(
                                message['item_id'], identity, message['reason'], timings, diagnostics,
                                allow_defer=allow_defer)
                        if outcome and offer and offer['grant'] == identity['grant']:
                            self._clear_offer(binding, grant=identity['grant'], item_id=message['item_id'])
                        if outcome == 'deferred':
                            return dict(ok=True, recorded=True, deferred=True)
                        recorded = bool(outcome)
                    if recorded:
                        return dict(ok=True, recorded=True)
                    return _denied('return_insert_conflict')
                # The auth lock covers the durable commit, so STOP can revoke all
                # uncommitted grants and re-arming cannot revive an old offer.
                with self._extension_authorization(binding) as generation:
                    if generation is None:
                        return _denied('return_disarmed')
                    if self.allow_return is not None and not self.allow_return():
                        return _denied('return_bridge_busy')
                    if kind == 'return_poll':
                        return self._poll(source, generation, now, diagnostics)
                    offer = self._current_offer(binding, message['item_id'])
                    identity = dict(source, item_id=message['item_id'], payload_sha256=message['payload_sha256'],
                                    generation=generation, grant=message['grant'])
                    if (offer is None or offer['identity'] != {k: v for k, v in identity.items() if k != 'grant'}
                            or not hmac.compare_digest(offer['grant'], message['grant'])):
                        return _denied('return_grant_invalid')
                    if now >= offer['deadline']:
                        self._expire_attachment_offer(now, offer=offer)
                        return _denied('return_grant_expired')
                    if kind == 'return_prepare':
                        timings = dict(poll=offer['poll_at_ms'], return_prepare=int(now * 1000))
                        if not self.queue.reserve_extension_insert(message['item_id'], identity, timings, diagnostics):
                            return _denied('return_insert_already_reserved_or_unavailable')
                        offer['prepared'] = True
                        return dict(ok=True, prepared=True, item_id=message['item_id'], record_insert_time=True)
                    if kind == 'return_commit':
                        result = self._commit(message, identity, now, timings, diagnostics)
                        if result.get('committed') and release_commit is not None:
                            # Order the wire reply itself against STOP and rebind.
                            release_commit(result)
                            return None
                        return result
                # Do not make STOP wait for filesystem I/O. _chunk checks auth again before release.
                return self._chunk(message, offer)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            return _denied('return_state_unavailable')

    @contextmanager
    def _bound_source(self, message):
        from cli_dispatcher.native_channel import runtime_epoch, screen_capture
        from experiments.chrome_handoff.native_store import source_epoch_matches

        initial = json.loads(self.config_path.read_text(encoding='utf-8'))
        if initial.get('gpt_channel_registry') == 'isolated':
            yield self._isolated_bound_source(message)
            return
        path = Path(initial['inbox']).resolve()
        if self.require_binding_epoch and path != (
                self.config_path.resolve().parent / 'experimental-inbox.sqlite3'):
            yield None
            return
        conn = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=3)
        try:
            # Same lock as Native Messaging hello, stop and rebind. Read config
            # after acquiring it so an in-progress rebind cannot issue a grant.
            conn.execute('BEGIN IMMEDIATE')
            config = json.loads(self.config_path.read_text(encoding='utf-8'))
            binding_id = config.get('binding_id')
            channel = runtime_epoch(self.config_path, config, required=self.require_binding_epoch)
            lease = conn.execute('SELECT pin, doc, lease FROM source WHERE id=1').fetchone()
            if (initial['inbox'] != config['inbox'] or not _matches(_ID, binding_id)
                    or config.get('pin') != message['chat_id'] or not lease
                    or lease[:2] != (message['chat_id'], message['document_id'])
                    or not isinstance(lease[2], str) or not hmac.compare_digest(lease[2], message['lease'])
                    or (channel.get('strict') and (not screen_capture(message, channel)['allowed']
                                                  or not source_epoch_matches(conn, message)))
                    or (not channel.get('strict') and 'binding_epoch' in message)
                    or ('binding_id' in message and message['binding_id'] != binding_id)):
                yield None
            else:
                yield binding_id
        finally:
            conn.close()

    def _isolated_bound_source(self, message):
        from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry

        if ('binding_id' not in message or 'binding_epoch' not in message
                or type(message.get('binding_epoch')) is not int):
            return None
        root = self.config_path.resolve().parent
        try:
            registry = GptChannelRegistry(root / 'gpt-channels.json', generation_root=root)
            channel = registry.get_by_pin(message['chat_id'])
            if channel.get('binding_id') != message['binding_id']:
                return None
            registry.verify_owner(
                channel['binding_id'], pin=message['chat_id'], document_id=message['document_id'],
                lease=message['lease'], epoch=message['binding_epoch'])
        except (ChannelRegistryError, OSError, ValueError, TypeError, KeyError):
            return None
        return channel['binding_id']

    def _probe(self, binding, raw):
        clocks = ('at_ms', 'started_at_ms', 'notification_at_ms', 'worker_at_ms', 'document_at_ms')
        if (not isinstance(raw, dict) or not _matches(_REASON, raw.get('reason'))
                or raw.get('trigger') not in ('native', 'alarm', 'document_ready', 'editor_ready')
                or type(raw.get('hidden')) is not bool
                or not _bounded_int(raw.get('at_ms'), 9_007_199_254_740_991)
                or ('item_id' in raw and not _matches(_ID, raw['item_id']))):
            return _denied('invalid_return_probe')
        probe = {key: raw[key] for key in ('reason', 'trigger', 'hidden', 'item_id') if key in raw}
        probe.update({key: raw[key] for key in clocks
                      if _bounded_int(raw.get(key), 9_007_199_254_740_991)})
        probe['recorded_at_ms'] = int(time.time() * 1000)
        try:
            self.queue.record_return_probe(binding, probe)
        except OSError:
            pass
        return dict(ok=True)

    def _end_attachment_offer(self, offer, reason, now):
        identity = dict(offer['identity'], grant=offer['grant'])
        self.queue.note_extension_failure(identity['item_id'], identity, reason,
                                          {'return_fail': int(now * 1000)}, allow_defer=False)
        self._clear_offer(identity['binding_id'], grant=offer['grant'], item_id=identity['item_id'])

    def _expire_attachment_offer(self, now, offer=None, *, scoped=False):
        if scoped:
            offers = [offer] if offer is not None else []
        else:
            offers = [offer] if offer is not None else self._iter_offers()
        for current in offers:
            if current and 'transfer_deadline' in current and now >= current['deadline']:
                self._end_attachment_offer(current, 'return_attachment_offer_expired', now)

    def _chunk(self, message, offer):
        from cli_dispatcher.return_attachments import CHUNK_BYTES

        slot, index = message['attachment'], message['index']
        if type(slot) is not int or type(index) is not int or not 0 <= slot < 3 or index < 0:
            return _denied('invalid_return_chunk')
        if 'transfer_deadline' not in offer:
            return _denied('return_chunk_unknown_attachment')
        item = next((row for row in self.queue.snapshot()['items']
                     if row.get('item_id') == message['item_id']), {})
        metas, paths = item.get('attachments', []), item.get('attachment_paths', [])
        if slot >= len(metas) or slot >= len(paths):
            return _denied('return_chunk_unknown_attachment')
        meta = metas[slot]
        if index >= meta['parts']:
            return _denied('return_chunk_out_of_range')
        try:
            path = Path(paths[slot])
            size = meta['bytes']
            if path.stat().st_size != size:
                raise ValueError('attachment size changed')
            offset = index * CHUNK_BYTES
            with path.open('rb') as handle:
                handle.seek(offset)
                raw = handle.read(CHUNK_BYTES)
            if not raw or len(raw) != min(CHUNK_BYTES, size - offset):
                raise ValueError('short attachment read')
        except FileNotFoundError:
            self._end_attachment_offer(offer, 'return_chunk_file_missing', self.clock())
            return _denied('return_chunk_file_missing')
        except (OSError, ValueError, TypeError):
            self._end_attachment_offer(offer, 'return_chunk_unavailable', self.clock())
            return _denied('return_chunk_unavailable')
        reply = dict(ok=True, index=index, total=meta['parts'],
                     data=base64.b64encode(raw).decode('ascii'), final=index == meta['parts'] - 1)
        if len(encode_return_frame(reply)) > MAX_FRAME:
            self._end_attachment_offer(offer, 'return_chunk_too_large', self.clock())
            return _denied('return_chunk_too_large')
        with self._extension_authorization(offer['identity']['binding_id']) as generation:
            if generation is None:
                return _denied('return_disarmed')
            if generation != offer['identity']['generation']:
                return _denied('return_grant_invalid')
            now = self.clock()
            if now >= offer['deadline']:
                self._expire_attachment_offer(now, offer=offer)
                return _denied('return_grant_expired')
            offer['deadline'] = min(now + _OFFER_SECONDS, offer['transfer_deadline'])
            return reply

    def _poll(self, source, generation, now, diagnostics):
        epoch = source.get('binding_epoch')
        isolated = self._isolated_mode()
        if isolated:
            self.queue.archive_stale_returns(dict(
                epoch=epoch if epoch is not None else 0, binding_id=source['binding_id'],
                strict=True, isolated=True))
        elif epoch is not None:
            self.queue.archive_stale_returns(dict(epoch=epoch, binding_id=source['binding_id'], strict=True))
        offer = self._current_offer(source['binding_id'])
        self._expire_attachment_offer(now, offer=offer, scoped=isolated)
        offer = self._current_offer(source['binding_id'])
        if offer and 'transfer_deadline' in offer and offer.get('prepared'):
            identity = offer['identity']
            if identity['generation'] == generation and all(identity[key] == value for key, value in source.items()):
                return dict(ok=True, offer=None)
            self._end_attachment_offer(offer, 'return_attachment_source_changed', now)
        if any(item.get('status') == 'sending' and item.get('gpt_binding') == source['binding_id']
               for item in self.queue.snapshot()['items']):
            return dict(ok=True, offer=None)
        item = None
        result = None
        identity = None
        for candidate in self.queue.ready_items():
            if not candidate.get('gpt_binding') or candidate.get('gpt_binding') != source['binding_id']:
                continue
            if epoch is not None and candidate.get('binding_epoch') != epoch:
                continue
            trial_identity = dict(source, item_id=candidate['item_id'],
                                  payload_sha256=_digest(candidate['payload']),
                                  generation=generation)
            trial = dict(ok=True, offer=dict(item_id=candidate['item_id'], binding_id=source['binding_id'],
                          payload=candidate['payload'], payload_sha256=trial_identity['payload_sha256'],
                          grant='0' * 64))
            if epoch is not None:
                trial['offer']['binding_epoch'] = epoch
            if candidate.get('attachments'):
                trial['offer']['attachments'] = candidate['attachments']
            try:
                frame_bytes = len(encode_return_frame(trial))
            except ValueError:
                self.queue.mark_return_payload_too_large(candidate['item_id'], 0)
                continue
            if frame_bytes > MAX_FRAME:
                # Permanent size refusal: keep the text, leave the ready queue, offer the next fit.
                self.queue.mark_return_payload_too_large(candidate['item_id'], frame_bytes)
                continue
            item = candidate
            identity = trial_identity
            result = trial
            break
        if item is None:
            return dict(ok=True, offer=None)
        current = self._current_offer(source['binding_id'], item['item_id'])
        if (current is None or current['identity'] != identity
                or now >= current['deadline']):
            current = dict(identity=identity, grant=secrets.token_hex(32), deadline=now + _OFFER_SECONDS)
            if item.get('attachments'):
                current['transfer_deadline'] = now + _ATTACHMENT_TRANSFER_SECONDS
            self._store_offer(source['binding_id'], current)
        current = self._current_offer(source['binding_id'], item['item_id'])
        result['offer']['grant'] = current['grant']
        try:
            if len(encode_return_frame(dict(result, diagnostics_v1=True))) <= MAX_FRAME:
                result['diagnostics_v1'] = True
        except ValueError:
            return _denied('return_frame_unserializable')
        current['poll_at_ms'] = int(now * 1000)
        if 'first_poll' not in item.get('extension_timing_ms', {}):
            created = int(item['created_at'] * 1000)
            events = {stage: event for stage, event in diagnostics.get('events', {}).items()
                      if created <= event['at_ms'] <= current['poll_at_ms']}
            try:
                self.queue.record_extension_trace(
                    item['item_id'], timings={'first_poll': current['poll_at_ms']},
                    diagnostics=dict(build=diagnostics.get('build', ''), events=events) if events else None)
            except OSError:
                pass  # Diagnostic disk failure does not change an offer.
        return result

    def _commit(self, message, identity, now, timings, diagnostics):
        deadline = now + _SEND_SECONDS
        receipt_deadline = now + _RECEIPT_SECONDS
        attempt = dict(identity, owner=self.owner, receipt_deadline=receipt_deadline)
        timings = dict(timings, return_commit=int(now * 1000))
        if not self.queue.begin_extension_attempt(
                message['item_id'], attempt, timings, diagnostics, isolated=self._isolated_mode()):
            return _denied('return_attempt_already_committed_or_unavailable')
        self._clear_offer(identity['binding_id'], grant=identity['grant'], item_id=message['item_id'])
        reply = dict(ok=True, committed=True, item_id=message['item_id'],
                     send_before_ms=int(deadline * 1000),
                     receipt_before_ms=int(receipt_deadline * 1000))
        if diagnostics:
            reply['commit_trace_ms'] = dict(commit_durable=int(self.clock() * 1000))
        return reply

    def _ack(self, message, source, now, diagnostics):
        identity = dict(source, grant=message['grant'], payload_sha256=message['payload_sha256'])
        if not self.queue.finish_extension_attempt(message['item_id'], identity,
                                                   message['outcome'], message['turn_id'], message.get('reason', ''),
                                                   {'return_ack': int(now * 1000)}, diagnostics):
            return _denied('return_receipt_conflict')
        return dict(ok=True, recorded=True)


def _read_discovery(discovery):
    value = json.loads(discovery.read_text(encoding='utf-8'))
    if (not isinstance(value, dict) or type(value.get('port')) is not int
            or not 1 <= value['port'] <= 65535 or not _matches(_TOKEN, value.get('key'))):
        raise ValueError('invalid discovery descriptor')
    return value


def _pid_listed(pid):
    """Whether Windows currently lists this PID. OpenProcess can deny a dead PID."""
    if os.name != 'nt' or type(pid) is not int or pid <= 0:
        return None
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ('dwSize', wintypes.DWORD),
            ('cntUsage', wintypes.DWORD),
            ('th32ProcessID', wintypes.DWORD),
            ('th32DefaultHeapID', ctypes.c_size_t),
            ('th32ModuleID', wintypes.DWORD),
            ('cntThreads', wintypes.DWORD),
            ('th32ParentProcessID', wintypes.DWORD),
            ('pcPriClassBase', ctypes.c_long),
            ('dwFlags', wintypes.DWORD),
            ('szExeFile', wintypes.WCHAR * 260),
        ]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot(0x00000002, 0)
    if snapshot == wintypes.HANDLE(-1).value or not snapshot:
        return None
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not kernel.Process32FirstW(snapshot, ctypes.byref(entry)):
            return None
        while True:
            if entry.th32ProcessID == pid:
                return True
            if not kernel.Process32NextW(snapshot, ctypes.byref(entry)):
                return False
    finally:
        kernel.CloseHandle(snapshot)


def _port_listening(port, timeout=0.5):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=timeout):
            return True
    except ConnectionRefusedError:
        return False
    except OSError:
        return None


def _previous_owner_alive(previous):
    """A leftover descriptor must not block restart after reboot or PID reuse."""
    pid = previous.get('pid')
    port = previous.get('port')
    listed = _pid_listed(pid) if type(pid) is int else None
    if listed is False:
        return False
    if type(pid) is int:
        from bridge.send_journal.store import _pid_alive
        alive = _pid_alive(pid)
        if alive and type(port) is int and _port_listening(port) is False:
            return False
        return alive
    try:
        # A closed Windows loopback port can take about two seconds to refuse.
        with socket.create_connection(('127.0.0.1', port), timeout=3):
            return True
    except ConnectionRefusedError:
        return False
    except OSError:
        return True  # If ownership cannot be ruled out, leave it alone.


@contextmanager
def _relay_owner(discovery, report):
    try:
        lock = InstanceLock(discovery.parent / 'return-relay-owner')
    except RuntimeError as exc:
        report('owner_conflict')
        raise OSError('owner_conflict') from exc
    with lock:
        try:
            previous = _read_discovery(discovery)
        except FileNotFoundError:
            previous = None
        except (OSError, ValueError) as exc:
            report('discovery_unreadable')
            raise OSError('discovery_unreadable') from exc
        if previous is not None and _previous_owner_alive(previous):
            report('owner_conflict')
            raise OSError('owner_conflict')
        yield previous is not None


@contextmanager
def extension_return_endpoint(protocol, *, on_event=None):
    """Explicit Bridge-owned lifetime. Native-host requests cannot start it."""
    key = secrets.token_hex(32)
    requests = threading.Lock()
    closing = threading.Event()
    instance = secrets.token_hex(8)

    def report(event, **details):
        if on_event is not None:
            try:
                on_event(event, pid=os.getpid(), instance=instance, **details)
            except OSError:
                pass  # A diagnostic write failure must not change delivery.

    class Server(ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            report('request_failed', error=type(sys.exc_info()[1]).__name__)
            super().handle_error(request, client_address)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(6)
            super().setup()

        def log_message(self, *_):
            pass

        def do_POST(self):
            supplied = self.headers.get(AUTH_HEADER, '')
            if self.path != RETURN_PATH or not supplied.isascii() or not hmac.compare_digest(supplied, key):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= MAX_FRAME:
                    raise ValueError('invalid_length')
                message = json.loads(self.rfile.read(size))
            except (OSError, ValueError):
                self.send_error(400)
                return
            if isinstance(message, dict) and message.get('kind') == 'return_watch':
                self._reply(protocol.watch(message, closing))
                return
            with requests:
                reply = (_denied('return_connection_lost') if closing.is_set()
                         else protocol.handle(message, release_commit=self._reply))
            if reply is not None:
                self._reply(reply)

        def _reply(self, reply):
            trace = reply.get('commit_trace_ms')
            if trace is not None:
                trace['commit_http_ready'] = int(protocol.clock() * 1000)
            try:
                result = encode_return_frame(reply)
            except ValueError:
                result = encode_return_frame(dict(ok=False, error='return_frame_unserializable'))
            if len(result) > MAX_FRAME:
                result = encode_return_frame(dict(ok=False, error='return_payload_too_large'))
            try:
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(result)))
                self.end_headers()
                self.wfile.write(result)
            except OSError:
                pass  # A committed attempt remains durable if the response was lost.

    discovery = endpoint_path(protocol.config_path).resolve()
    with _relay_owner(discovery, report) as stale_descriptor, Server(('127.0.0.1', 0), Handler) as server:
        serving_exited = threading.Event()

        def serve():
            try:
                server.serve_forever()
            except Exception as exc:
                report('thread_failed', error=type(exc).__name__)
            finally:
                expected_exit = closing.is_set()
                serving_exited.set()
                report('thread_stopped', expected=expected_exit)

        thread = threading.Thread(target=serve, name='bridge-return-endpoint', daemon=True)
        published = dict(port=server.server_port, key=key, pid=os.getpid(), instance=instance)
        previous_health = 'ready'

        def check_health():
            nonlocal previous_health
            if not thread.is_alive():
                health = 'thread_missing'
            else:
                try:
                    health = ('ready' if _read_discovery(discovery) == published
                              else 'discovery_replaced')
                except FileNotFoundError:
                    health = 'discovery_missing'
                except (OSError, ValueError):
                    health = 'discovery_unreadable'
            if health != previous_health and not (health == 'discovery_missing' and
                                                   previous_health == 'discovery_restore_failed'):
                report(health)
                previous_health = health
            if health == 'discovery_missing' and thread.is_alive() and not closing.is_set():
                try:
                    write_state(discovery, json.dumps(published), replace=False)
                except FileExistsError:
                    report('discovery_replaced')
                    previous_health = 'discovery_replaced'
                    return previous_health
                except OSError as exc:
                    if previous_health != 'discovery_restore_failed':
                        report('discovery_restore_failed', error=type(exc).__name__)
                    previous_health = 'discovery_restore_failed'
                    return previous_health
                report('discovery_restored')
                previous_health = 'ready'
                return 'ready'
            return health

        try:
            write_state(discovery, json.dumps(published), replace=stale_descriptor)
            thread.start()
        except FileExistsError as exc:
            report('owner_conflict')
            raise OSError('owner_conflict') from exc
        except Exception as exc:
            report('startup_failed', error=type(exc).__name__)
            raise
        else:
            report('started', port=server.server_port)
            yield check_health
        finally:
            report('closing')
            closing.set()
            protocol.queue.wake_return_watchers()
            with requests:
                pass  # Finish the one handler that already entered the owner.
            if thread.is_alive() and not serving_exited.is_set():
                server.shutdown()
            if thread.ident is not None:
                thread.join()
            discovery_state = 'not_owned'
            try:
                owner = _read_discovery(discovery)
                if owner == published:
                    discovery.unlink()
                    discovery_state = 'removed'
            except FileNotFoundError:
                discovery_state = 'missing'
            except (OSError, ValueError):
                discovery_state = 'cleanup_failed'
            report('closed', discovery=discovery_state)
