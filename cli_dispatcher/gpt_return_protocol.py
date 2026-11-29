"""Bridge-owned request/commit/receipt protocol for GPT returns."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cli_dispatcher import gpt_return_auth
from cli_dispatcher.atomic_state import write_state
from experiments.chrome_handoff.return_wire import AUTH_HEADER, MAX_FRAME, RETURN_PATH, endpoint_path

_SOURCE_FIELDS = frozenset(('kind', 'chat_id', 'document_id', 'lease'))
_OFFER_FIELDS = frozenset(('item_id', 'binding_id', 'grant', 'payload_sha256'))
_ID = re.compile(r'[A-Za-z0-9_-]{1,80}')
_TOKEN = re.compile(r'[0-9a-f]{64}')
_REASON = re.compile(r'[a-z][a-z0-9_]{0,79}')
_STAGES = ('prepare_reply', 'before_insert', 'after_insert', 'before_send', 'click', 'receipt',
           'before_cleanup', 'after_cleanup', 'trusted_edit', 'composer_mismatch',
           'receipt_observation', 'receipt_user_turn', 'receipt_rejection')
_METRICS = ('scrollTop', 'scrollHeight', 'clientHeight', 'clientWidth', 'composerHeight', 'bottomGap',
            'viewportHeight', 'viewportWidth')
_RECEIPT_STAGES = ('receipt_observation', 'receipt_user_turn', 'receipt_rejection')
_EDITOR_STATES = ('detached', 'replaced', 'user_edited', 'empty', 'expected_text', 'other_text',
                  'unreadable', 'unavailable')
_OFFER_SECONDS = 30
_SEND_SECONDS = 2
_RECEIPT_SECONDS = 60


def _denied(error):
    return dict(ok=False, error=error)


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _diagnostics(raw):
    if not isinstance(raw, dict):
        return {}
    build = raw.get('build')
    events = {}
    source = raw.get('events')
    if isinstance(source, dict):
        for stage in _STAGES:
            event = source.get(stage)
            if not isinstance(event, dict):
                continue
            at = event.get('at_ms')
            if type(at) is not int or not 0 < at <= 9_007_199_254_740_991:
                continue
            row = dict(at_ms=at)
            if _matches(_REASON, event.get('reason')):
                row['reason'] = event['reason']
            if type(event.get('hidden')) is bool:
                row['hidden'] = event['hidden']
            metrics = event.get('metrics')
            if isinstance(metrics, dict):
                row['metrics'] = {key: metrics[key] for key in _METRICS if key in metrics
                                  and type(metrics[key]) in (int, float) and abs(metrics[key]) <= 10_000_000}
            if stage == 'composer_mismatch':
                for key in ('expected_length', 'actual_length', 'first_diff_index'):
                    value = event.get(key)
                    if type(value) is int and 0 <= value <= 10_000_000:
                        row[key] = value
                for key in ('expected_code_point', 'actual_code_point'):
                    if key in event and (event[key] is None or type(event[key]) is int and 0 <= event[key] <= 0x10ffff):
                        row[key] = event[key]
                for key in ('expected_sha256', 'actual_sha256'):
                    if _matches(_TOKEN, event.get(key)):
                        row[key] = event[key]
            if stage in _RECEIPT_STAGES:
                if _matches(_ID, event.get('turn_id')):
                    row['turn_id'] = event['turn_id']
                if event.get('editor_state') in _EDITOR_STATES:
                    row['editor_state'] = event['editor_state']
                if _matches(_REASON, event.get('snapshot_reason')):
                    row['snapshot_reason'] = event['snapshot_reason']
            events[stage] = row
    return dict(build=build if _matches(_TOKEN, build) else '', events=events)


class GptReturnProtocol:
    def __init__(self, queue, config_path, *, clock=time.time, allow_return=None):
        self.queue = queue
        self.config_path = Path(config_path)
        self.clock = clock
        self.allow_return = allow_return
        self.owner = secrets.token_hex(16)
        self.lock = threading.Lock()
        self.offer = None
        self.reconcile()

    def reconcile(self):
        self.queue.expire_extension_attempts(self.owner, self.clock())

    def handle(self, message, *, release_commit=None):
        if not isinstance(message, dict):
            return _denied('invalid_return_request')
        kind = message.get('kind')
        fields = _SOURCE_FIELDS
        if kind == 'return_poll':
            if message.get('insert_guard') is not True:
                return _denied('return_extension_update_required')
            fields = fields | {'insert_guard'}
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
        else:
            return _denied('invalid_return_request')
        if kind != 'return_poll' and 'diagnostics' in message:
            fields = fields | {'diagnostics'}
        diagnostics = _diagnostics(message.get('diagnostics'))
        if 'reason' in fields and not _matches(_REASON, message.get('reason')):
            return _denied('invalid_return_reason')
        if (set(message) != fields or not _matches(_ID, message.get('chat_id'))
                or not _matches(_ID, message.get('document_id'))
                or not _matches(_TOKEN, message.get('lease'))):
            return _denied('invalid_return_request')
        if kind != 'return_poll' and (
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
                now = self.clock()
                insert_at_ms = message.get('insert_at_ms')
                timings = ({'insert': insert_at_ms} if type(insert_at_ms) is int
                           and 0 < insert_at_ms <= 9_007_199_254_740_991 else {})
                if kind != 'return_trace':
                    self.queue.expire_extension_attempts(self.owner, now)
                source = dict(pin=message['chat_id'], binding_id=binding,
                              document_id=message['document_id'], lease_sha256=_digest(message['lease']))
                if kind == 'return_ack':
                    return self._ack(message, source, now, diagnostics)
                if kind in ('return_fail', 'return_trace'):
                    identity = dict(source, grant=message['grant'], payload_sha256=message['payload_sha256'])
                    if kind == 'return_trace':
                        recorded = self.queue.record_extension_trace(
                            message['item_id'], identity=identity, diagnostics=diagnostics)
                    else:
                        timings['return_fail'] = int(now * 1000)
                        recorded = self.queue.note_extension_failure(message['item_id'], identity, message['reason'],
                                                                     timings, diagnostics)
                    if recorded:
                        return dict(ok=True, recorded=True)
                    return _denied('return_insert_conflict')
                # The auth lock covers the durable commit, so STOP can revoke all
                # uncommitted grants and re-arming cannot revive an old offer.
                with gpt_return_auth.extension_authorization() as generation:
                    if generation is None:
                        return _denied('return_disarmed')
                    if self.allow_return is not None and not self.allow_return():
                        return _denied('return_bridge_busy')
                    if kind == 'return_poll':
                        return self._poll(source, generation, now)
                    offer = self.offer
                    identity = dict(source, item_id=message['item_id'], payload_sha256=message['payload_sha256'],
                                    generation=generation, grant=message['grant'])
                    if (offer is None or offer['identity'] != {k: v for k, v in identity.items() if k != 'grant'}
                            or not hmac.compare_digest(offer['grant'], message['grant'])):
                        return _denied('return_grant_invalid')
                    if now >= offer['deadline']:
                        return _denied('return_grant_expired')
                    if kind == 'return_prepare':
                        timings = dict(poll=offer['poll_at_ms'], return_prepare=int(now * 1000))
                        if not self.queue.reserve_extension_insert(message['item_id'], identity, timings, diagnostics):
                            return _denied('return_insert_already_reserved_or_unavailable')
                        return dict(ok=True, prepared=True, item_id=message['item_id'], record_insert_time=True)
                    result = self._commit(message, identity, now, timings, diagnostics)
                    if result.get('committed') and release_commit is not None:
                        # Order the wire reply itself against STOP and rebind.
                        release_commit(result)
                        return None
                    return result
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            return _denied('return_state_unavailable')

    @contextmanager
    def _bound_source(self, message):
        initial = json.loads(self.config_path.read_text(encoding='utf-8'))
        path = Path(initial['inbox']).resolve()
        conn = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=3)
        try:
            # Same lock as Native Messaging hello, stop and rebind. Read config
            # after acquiring it so an in-progress rebind cannot issue a grant.
            conn.execute('BEGIN IMMEDIATE')
            config = json.loads(self.config_path.read_text(encoding='utf-8'))
            binding_id = config.get('binding_id')
            lease = conn.execute('SELECT pin, doc, lease FROM source WHERE id=1').fetchone()
            if (initial['inbox'] != config['inbox'] or not _matches(_ID, binding_id)
                    or config.get('pin') != message['chat_id'] or not lease
                    or lease[:2] != (message['chat_id'], message['document_id'])
                    or not isinstance(lease[2], str) or not hmac.compare_digest(lease[2], message['lease'])
                    or ('binding_id' in message and message['binding_id'] != binding_id)):
                yield None
            else:
                yield binding_id
        finally:
            conn.close()

    def _poll(self, source, generation, now):
        if any(item.get('status') == 'sending' for item in self.queue.snapshot()['items']):
            return dict(ok=True, offer=None)
        item = next((item for item in self.queue.ready_items()
                     if item.get('gpt_binding') == source['binding_id']), None)
        if item is None:
            return dict(ok=True, offer=None)
        identity = dict(source, item_id=item['item_id'], payload_sha256=_digest(item['payload']),
                        generation=generation)
        if (self.offer is None or self.offer['identity'] != identity
                or now >= self.offer['deadline']):
            self.offer = dict(identity=identity, grant=secrets.token_hex(32), deadline=now + _OFFER_SECONDS)
        result = dict(ok=True, offer=dict(item_id=item['item_id'], binding_id=source['binding_id'],
                      payload=item['payload'], payload_sha256=identity['payload_sha256'],
                      grant=self.offer['grant']))
        if len(json.dumps(result).encode('utf-8')) > MAX_FRAME:
            return _denied('return_payload_too_large')
        if len(json.dumps(dict(result, diagnostics_v1=True)).encode('utf-8')) <= MAX_FRAME:
            result['diagnostics_v1'] = True
        self.offer['poll_at_ms'] = int(now * 1000)
        if 'first_poll' not in item.get('extension_timing_ms', {}):
            try:
                self.queue.record_extension_trace(item['item_id'], timings={'first_poll': self.offer['poll_at_ms']})
            except OSError:
                pass  # Diagnostic disk failure does not change an offer.
        return result

    def _commit(self, message, identity, now, timings, diagnostics):
        deadline = now + _SEND_SECONDS
        receipt_deadline = now + _RECEIPT_SECONDS
        attempt = dict(identity, owner=self.owner, receipt_deadline=receipt_deadline)
        timings = dict(timings, return_commit=int(now * 1000))
        if not self.queue.begin_extension_attempt(message['item_id'], attempt, timings, diagnostics):
            return _denied('return_attempt_already_committed_or_unavailable')
        self.offer = None
        return dict(ok=True, committed=True, item_id=message['item_id'],
                    send_before_ms=int(deadline * 1000),
                    receipt_before_ms=int(receipt_deadline * 1000))

    def _ack(self, message, source, now, diagnostics):
        identity = dict(source, grant=message['grant'], payload_sha256=message['payload_sha256'])
        if not self.queue.finish_extension_attempt(message['item_id'], identity,
                                                   message['outcome'], message['turn_id'], message.get('reason', ''),
                                                   {'return_ack': int(now * 1000)}, diagnostics):
            return _denied('return_receipt_conflict')
        return dict(ok=True, recorded=True)


@contextmanager
def extension_return_endpoint(protocol):
    """Explicit Bridge-owned lifetime. Native-host requests cannot start it."""
    key = secrets.token_hex(32)
    requests = threading.Lock()
    closing = threading.Event()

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
            with requests:
                reply = (_denied('return_connection_lost') if closing.is_set()
                         else protocol.handle(message, release_commit=self._reply))
            if reply is not None:
                self._reply(reply)

        def _reply(self, reply):
            result = json.dumps(reply).encode('utf-8')
            try:
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(result)))
                self.end_headers()
                self.wfile.write(result)
            except OSError:
                pass  # A committed attempt remains durable if the response was lost.

    discovery = endpoint_path(protocol.config_path)
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        write_state(discovery, json.dumps(dict(port=server.server_port, key=key)))
        thread = threading.Thread(target=server.serve_forever, name='bridge-return-endpoint', daemon=True)
        thread.start()
        try:
            yield
        finally:
            closing.set()
            with requests:
                pass  # Finish the one handler that already entered the owner.
            server.shutdown()
            thread.join()
            try:
                if json.loads(discovery.read_text(encoding='utf-8')).get('key') == key:
                    discovery.unlink()
            except (OSError, ValueError):
                pass
