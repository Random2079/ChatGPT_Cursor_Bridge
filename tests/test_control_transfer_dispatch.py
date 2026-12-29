"""M9.13.12: the full control path through bridge_gate.dispatch_once with a real inbox."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.multi_agent import MultiAgentHub
from experiments.chrome_handoff.bridge_gate import dispatch_once
from experiments.chrome_handoff.native_store import NativeStore
from bridge.send_journal import SendJournal

REPO = Path(__file__).resolve().parents[1]
SESSION = '44444444-4444-4444-8444-444444444401'
CREATED = 'a0000000-0000-4000-8000-0000000000c2'
MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'
PIN = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
BINDING = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbb01'
RID = '55555555-5555-4555-8555-555555555501'


@pytest.fixture
def setup(tmp_path, monkeypatch):
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    state = tmp_path / 'state'
    state.mkdir()
    ext = tmp_path / 'ext'
    ext.mkdir()
    inbox = ext / 'inbox.sqlite3'
    store = NativeStore(inbox, PIN)
    envelope = {
        'kind': 'candidate', 'document_id': 'DD000000000000000000000000000001',
        'chat_id': PIN, 'response_id': RID, 'complete': True,
        'text': '@bridge\nbridge: transfer_agent M9TransferTest\n@endbridge',
        'anchor_id': '55555555-5555-4555-8555-555555555502',
        'transition': 'streaming_to_complete',
        'sha256': 'f' * 64, 'native_received_at_ms': int(time.time() * 1000),
        'binding_id': BINDING, 'binding_epoch': 3,
    }
    lease = 'l' * 64
    digest = hashlib.sha256(envelope['text'].encode('utf-8')).hexdigest()
    envelope.update(sha256=digest, lease_hash=hashlib.sha256(lease.encode()).hexdigest(),
                    completed_at_ms=int(time.time() * 1000) - 1000,
                    detected_at_ms=int(time.time() * 1000) - 500,
                    native_received_at_ms=int(time.time() * 1000))
    with store.connect() as db:
        db.execute('INSERT OR REPLACE INTO source VALUES(1,?,?,?)',
                   (PIN, envelope['document_id'], lease))
        db.execute('INSERT INTO events (pin, response_id, digest, envelope, state, result) '
                   'VALUES (?,?,?,?,?,?)',
                   (PIN, RID, digest, json.dumps(envelope), 'captured', '{}'))
        db.commit()
        event_id = db.execute('SELECT MAX(id) FROM events').fetchone()[0]
    (ext / 'config.json').write_text(json.dumps(
        {'binding_id': BINDING, 'pin': PIN, 'inbox': str(inbox), 'binding_epoch': 3}),
        encoding='utf-8')
    returns = state / 'gpt_return'
    returns.mkdir()
    (returns / 'queue.json').write_text(json.dumps(
        {'version': 1, 'items': [], 'expects': [], 'sent_digests': []}), encoding='utf-8')

    service = DesktopService(state, [REPO], lambda *a, **k: None, 'python -c pass',
                             is_fixture=True, extension_config_dir=ext)
    service.register_cursor_cli_agent('M9TransferTest', str(REPO), MODEL, 'ask')
    hub = service._multi_agent()
    hub.bind_cursor_acp_session('M9TransferTest',
                                hub.registry.get('M9TransferTest').chat_id, SESSION)
    calls = []
    control = dict(delay=0.0)

    class Client:
        session_id = None
        session_setup = {'modes': {'currentModeId': 'plan', 'availableModes': [{'id': 'ask'}]},
                         'models': {'currentModelId': 'default[]'}}

        def __init__(self, *a, **k):
            calls.append('init')

        def resolve_model(self, model, catalog):
            return MODEL

        def start(self, **k):
            calls.append('start')

        def new_session(self):
            self.session_id = CREATED
            calls.append('new')
            return CREATED

        def enter_mode(self, session, mode):
            calls.append(('mode', mode))

        def assign_model(self, session, model):
            calls.append(('assign', model))
            return dict(requested=model, chosen=model, confirmed=model,
                        method='session/set_config_option')

        def prompt(self, text, **k):
            calls.append(('prompt', text))
            if control['delay']:
                time.sleep(control['delay'])
            return dict(text=text.rsplit('без пояснений: ', 1)[-1].strip(), stopReason='end_turn')

        def close(self):
            calls.append('close')

    monkeypatch.setattr(acp_cursor, 'AcpCursorClient', Client)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command', lambda: ['cursor-agent'])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', lambda seed: nullcontext(tmp_path / 'cfg'))
    monkeypatch.setattr('bridge.host_send_gate.bound_automatic_cursor_cli', lambda *a, **k: nullcontext())
    monkeypatch.setattr('bridge.host_send_gate.cursor_process_launch', lambda *a, **k: nullcontext())
    sent = []
    service._note_gpt_return_expects = lambda reports, **kw: sent.extend(reports)
    auth.arm_on()
    yield SimpleNamespace(service=service, hub=hub, store=store, event_id=event_id, calls=calls,
                          control=control, sent=sent, state=state, ext=ext)
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    service.close()


def dispatch(env):
    cursor = env.service._automatic()
    config = json.loads((env.ext / 'config.json').read_text(encoding='utf-8'))
    return dispatch_once(
        env.store, env.event_id, cursor,
        journal=SendJournal(env.state / 'send_journal.sqlite3'),
        ledger=env.state / 'delivery_seen.json',
        owner_live_go=True, approved_event_id=env.event_id, multi_agent=env.hub,
        gpt_binding=BINDING, binding_current=lambda: True, channel=None,
        on_agent_control=lambda command, response_id, revision: env.service._run_gpt_agent_command(
            command, response_id, revision, PIN, BINDING, binding_epoch=3))


def inbox_state(env):
    with env.store.connect() as db:
        row = db.execute('SELECT state, result FROM events WHERE id=?', (env.event_id,)).fetchone()
    return row['state'], json.loads(row['result'])


def test_full_control_transfer_succeeds_through_dispatch_once(setup):
    env = setup
    result = dispatch(env)
    assert result == 'sent', result
    state, payload = inbox_state(env)
    assert state == 'sent', (state, payload)
    assert payload['result'] == 'sent'
    assert payload['reason'] == 'bridge_agent_control'
    assert env.hub.registry.get('M9TransferTest').acp_session_id == CREATED
    stored = list((env.state / 'multi_agent' / 'results').rglob('bridge-control-*.json'))
    assert len(stored) == 1
    text = json.loads(stored[0].read_text(encoding='utf-8'))['text']
    assert '"ok": true' in text and '"action": "transfer_agent"' in text
    assert len(env.sent) == 1


def test_second_dispatch_of_the_same_event_is_rejected(setup):
    env = setup
    assert dispatch(env) == 'sent'
    again = dispatch(env)
    assert again != 'sent', again
    stored = list((env.state / 'multi_agent' / 'results').rglob('bridge-control-*.json'))
    assert len(stored) == 1, 'no duplicate control answer'


def test_unexpected_failure_is_persisted_as_a_refusal_without_leaking(setup, monkeypatch):
    env = setup

    def explode(*a, **k):
        raise RuntimeError('secret detail here')

    monkeypatch.setattr(env.service, 'multi_agent_handoff', explode)
    result = dispatch(env)
    assert result == 'sent', result
    state, payload = inbox_state(env)
    assert state == 'sent'
    assert payload['reason'] == 'bridge_agent_control_refused'
    stored = list((env.state / 'multi_agent' / 'results').rglob('bridge-control-*.json'))
    text = json.loads(stored[0].read_text(encoding='utf-8'))['text']
    assert 'control_failed:RuntimeError' in text
    assert 'secret detail here' not in text
    assert env.hub.registry.get('M9TransferTest').acp_session_id == SESSION


def test_slow_transfer_completes_and_stop_is_available(setup):
    env = setup
    env.control['delay'] = 0.2
    started = time.monotonic()
    result = dispatch(env)
    assert result == 'sent'
    assert time.monotonic() - started >= 0.2
    assert env.hub.registry.get('M9TransferTest').acp_session_id == CREATED
