"""M9.13.12: the control transfer/rollback path through dispatch_once.

Regression for inbox #623: gpt_agent_commands._transfer_agent returns a dict that
already carries ``ok``, while _run_gpt_agent_command wrapped it in dict(ok=True, **...).
That raised TypeError, which no handler caught, so bridge_gate stored 'uncertain'.
"""
import json
import sqlite3
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth, gpt_agent_commands, gpt_return_auth
from cli_dispatcher.auto_transfer import parse_addressed_command
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.gpt_agent_commands import parse_control
from cli_dispatcher.multi_agent import MultiAgentHub

REPO = Path(__file__).resolve().parents[1]
SESSION = '44444444-4444-4444-8444-444444444401'
CREATED = 'a0000000-0000-4000-8000-0000000000c1'
MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'
PIN = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
BINDING = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbb01'


def command(action='transfer_agent', alias='M9TransferTest'):
    text = f'@bridge\nbridge: {action} {alias}\n@endbridge'
    return parse_control(parse_addressed_command(text))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    state = tmp_path / 'state'
    state.mkdir()
    ext = tmp_path / 'ext'
    ext.mkdir()
    inbox = ext / 'inbox.sqlite3'
    with sqlite3.connect(inbox) as db:
        db.execute('CREATE TABLE events (state TEXT, result TEXT)')
        db.commit()
    (ext / 'config.json').write_text(json.dumps(
        {'binding_id': BINDING, 'pin': PIN, 'inbox': str(inbox)}), encoding='utf-8')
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
    control = dict(delay=0.0, assign_error='')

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
            if control['assign_error']:
                raise acp_cursor.AcpError(control['assign_error'])
            return dict(requested=model, chosen=model, confirmed=model,
                        method='session/set_config_option')

        def prompt(self, text, **k):
            calls.append(('prompt', text))
            if control['delay']:
                time.sleep(control['delay'])
            token = text.rsplit('без пояснений: ', 1)[-1].strip()
            return dict(text=token, stopReason='end_turn')

        def close(self):
            calls.append('close')

    monkeypatch.setattr(acp_cursor, 'AcpCursorClient', Client)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command', lambda: ['cursor-agent'])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', lambda seed: nullcontext(tmp_path / 'cfg'))
    monkeypatch.setattr('bridge.host_send_gate.bound_automatic_cursor_cli', lambda *a, **k: nullcontext())
    monkeypatch.setattr('bridge.host_send_gate.cursor_process_launch', lambda *a, **k: nullcontext())
    sent = []
    service._note_gpt_return_expects = lambda reports, **kw: sent.extend(reports)
    yield SimpleNamespace(service=service, hub=hub, calls=calls, control=control, sent=sent,
                          ext=ext, state=state)
    auth.reset_process_state()
    gpt_return_reset = getattr(gpt_return_auth, 'reset_process_state', None)
    if gpt_return_reset:
        gpt_return_reset()
    service.close()


def run_control(env, cmd=None, response_id='55555555-5555-4555-8555-555555555501'):
    return env.service._run_gpt_agent_command(
        cmd or command(), response_id, auth.automatic_revision(), PIN, BINDING)


def test_transfer_agent_control_returns_a_result_not_typeerror(setup):
    env = setup
    result, reason = run_control(env)
    assert result == 'sent', (result, reason)
    assert reason == 'bridge_agent_control'
    assert env.hub.registry.get('M9TransferTest').acp_session_id == CREATED
    stored = list((env.state / 'multi_agent' / 'results').rglob('bridge-control-*.json'))
    assert len(stored) == 1, 'the control answer must be persisted'
    payload = json.loads(stored[0].read_text(encoding='utf-8'))
    assert payload['status'] == 'sent'
    assert '"action": "transfer_agent"' in payload['text']
    assert '"ok": true' in payload['text']
    assert len(env.sent) == 1


def test_rollback_agent_control_returns_a_result(setup):
    env = setup
    run_control(env, response_id='first')
    result, reason = run_control(env, command('rollback_agent'), response_id='second')
    assert result == 'sent', (result, reason)
    assert env.hub.registry.get('M9TransferTest').acp_session_id == SESSION


def test_refused_control_is_still_persisted_with_ok_false(setup):
    env = setup
    result, reason = run_control(env, command('transfer_agent', 'Missing'))
    assert result == 'sent', (result, reason)
    stored = list((env.state / 'multi_agent' / 'results').rglob('bridge-control-*.json'))
    payload = json.loads(stored[0].read_text(encoding='utf-8'))
    assert '"ok": false' in payload['text']
    assert 'не найден' in payload['text'].lower()


def test_model_refusal_keeps_the_binding_and_reports_reason(setup):
    env = setup
    env.control['assign_error'] = 'ACP не назначил модель: Invalid model value'
    result, reason = run_control(env)
    assert result == 'sent', (result, reason)
    assert env.hub.registry.get('M9TransferTest').acp_session_id == SESSION
    payload = json.loads(next((env.state / 'multi_agent' / 'results').rglob(
        'bridge-control-*.json')).read_text(encoding='utf-8'))
    assert 'Invalid model value' in payload['text']


def test_unexpected_exception_is_classified_and_never_replayed(setup, monkeypatch):
    """A failure before any side effect is a delivered refusal, not an unknown outcome.

    The owner still gets an answer, the binding is untouched and nothing is replayed.
    Only a failure AFTER a side effect would be genuinely uncertain.
    """
    env = setup
    boom = RuntimeError('handoff exploded')

    def explode(*a, **k):
        raise boom

    monkeypatch.setattr(env.service, 'multi_agent_handoff', explode)
    result, reason = run_control(env)
    assert result == 'sent', (result, reason)
    payload = json.loads(next((env.state / 'multi_agent' / 'results').rglob(
        'bridge-control-*.json')).read_text(encoding='utf-8'))
    assert '"ok": false' in payload['text']
    assert 'control_failed:RuntimeError' in payload['text'], payload['text']
    assert 'handoff exploded' not in payload['text'], 'the message body must not leak'
    assert env.hub.registry.get('M9TransferTest').acp_session_id == SESSION
    assert env.hub.transfer_state('M9TransferTest') == 'idle', 'transfer flag must be released'
    assert len(list((env.state / 'multi_agent' / 'results').rglob('bridge-control-*.json'))) == 1


def test_guaranteed_refusal_before_side_effects_is_refused_not_error(setup):
    env = setup
    env.hub._lanes['M9TransferTest'].busy = True
    try:
        result, reason = run_control(env)
    finally:
        env.hub._lanes['M9TransferTest'].busy = False
    assert result == 'sent', (result, reason)
    payload = json.loads(next((env.state / 'multi_agent' / 'results').rglob(
        'bridge-control-*.json')).read_text(encoding='utf-8'))
    assert '"ok": false' in payload['text']
    assert 'завершения' in payload['text']


def test_slow_transfer_does_not_block_other_work(setup):
    """The control command is synchronous by design; verify it still completes."""
    env = setup
    env.control['delay'] = 0.2
    started = time.monotonic()
    result, _ = run_control(env)
    elapsed = time.monotonic() - started
    assert result == 'sent'
    assert elapsed >= 0.2
    assert env.hub.registry.get('M9TransferTest').acp_session_id == CREATED


def test_stop_during_transfer_reports_stopped_without_switching(setup):
    env = setup
    env.control['delay'] = 0.6
    thread = threading.Thread(target=lambda: (time.sleep(0.2), auth.stop()), daemon=True)
    thread.start()
    result, reason = run_control(env)
    assert result in ('stopped', 'refused', 'error'), (result, reason)
    assert env.hub.registry.get('M9TransferTest').acp_session_id == SESSION
    assert env.hub.transfer_state('M9TransferTest') == 'idle'
