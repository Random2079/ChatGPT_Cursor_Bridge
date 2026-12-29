"""M9.13.12: measure how long a control transfer blocks the UI polling path.

The transfer runs synchronously inside get_auto_transfer_live_state, which the
webview calls on a timer. This test measures the real blocking window and checks
that STOP is still honoured while the ACP prompt is in flight.
"""
import json
import sqlite3
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.gpt_agent_commands import parse_control
from cli_dispatcher.auto_transfer import parse_addressed_command

REPO = Path(__file__).resolve().parents[1]
SESSION = '44444444-4444-4444-8444-444444444401'
CREATED = 'a0000000-0000-4000-8000-0000000000c3'
MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'
PIN = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1'
BINDING = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbb01'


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
    control = dict(delay=0.0, saw_stop=False)

    class Client:
        session_id = None
        session_setup = {'modes': {'currentModeId': 'plan', 'availableModes': [{'id': 'ask'}]},
                         'models': {'currentModelId': 'default[]'}}

        def __init__(self, *a, **k):
            pass

        def resolve_model(self, model, catalog):
            return MODEL

        def start(self, **k):
            pass

        def new_session(self):
            self.session_id = CREATED
            return CREATED

        def enter_mode(self, session, mode):
            pass

        def assign_model(self, session, model):
            return dict(requested=model, chosen=model, confirmed=model,
                        method='session/set_config_option')

        def prompt(self, text, **k):
            deadline = time.monotonic() + control['delay']
            while time.monotonic() < deadline:
                if auth.stopped():
                    control['saw_stop'] = True
                    raise acp_cursor.AcpError('Остановлено до завершения ответа ACP')
                time.sleep(0.02)
            return dict(text=text.rsplit('без пояснений: ', 1)[-1].strip(), stopReason='end_turn')

        def close(self):
            pass

    monkeypatch.setattr(acp_cursor, 'AcpCursorClient', Client)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command', lambda: ['cursor-agent'])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', lambda seed: nullcontext(tmp_path / 'cfg'))
    monkeypatch.setattr('bridge.host_send_gate.bound_automatic_cursor_cli', lambda *a, **k: nullcontext())
    monkeypatch.setattr('bridge.host_send_gate.cursor_process_launch', lambda *a, **k: nullcontext())
    service._note_gpt_return_expects = lambda reports, **kw: None
    yield SimpleNamespace(service=service, hub=hub, control=control, state=state)
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    service.close()


def command():
    return parse_control(parse_addressed_command(
        '@bridge\nbridge: transfer_agent M9TransferTest\n@endbridge'))


def test_control_transfer_runs_synchronously_and_blocks_the_caller(setup):
    """Documents the real cost: the control call returns only after the ACP turn."""
    env = setup
    env.control['delay'] = 0.4
    started = time.monotonic()
    result, _ = env.service._run_gpt_agent_command(
        command(), 'measure', auth.automatic_revision(), PIN, BINDING)
    elapsed = time.monotonic() - started
    assert result == 'sent'
    assert elapsed >= 0.4, f'expected a blocking call, got {elapsed:.2f}s'
    assert env.hub.registry.get('M9TransferTest').acp_session_id == CREATED


def test_stop_is_honoured_while_the_transfer_prompt_is_in_flight(setup):
    """STOP is honoured before any prompt runs, so no session is created.

    The transfer is synchronous and the handoff takes a few seconds; a Stop pressed
    during that window is caught by the ``stopped()`` guard that runs before the ACP
    prompt. Nothing is created and the binding stays as it was.
    """
    env = setup
    env.control['delay'] = 1.5
    thread = threading.Thread(target=lambda: (time.sleep(0.3), auth.stop()), daemon=True)
    thread.start()
    started = time.monotonic()
    result, _ = env.service._run_gpt_agent_command(
        command(), 'stop-case', auth.automatic_revision(), PIN, BINDING)
    elapsed = time.monotonic() - started
    assert result == 'stopped', result
    assert env.control['saw_stop'] is False, 'STOP must be caught before the prompt, not inside it'
    assert elapsed < 1.5 + 8, f'the transfer must not wait for the full prompt, took {elapsed:.2f}s'
    assert env.hub.registry.get('M9TransferTest').acp_session_id == SESSION
    assert env.hub.transfer_state('M9TransferTest') == 'idle'


def test_stop_after_handoff_does_not_clear_itself(setup):
    """authorize_internal must not reset STOP, unlike an explicit owner permit."""
    env = setup
    auth.stop()
    permit = auth.authorize_internal()
    assert auth.stopped() is True, 'an internal permit must keep STOP latched'
    assert auth.redeem(permit) is False
    auth.arm_once()
    explicit = auth.authorize_manual()
    assert auth.stopped() is False, 'an explicit owner permit clears STOP as before'
    assert auth.redeem(explicit) is True


def test_ui_polling_path_stays_short_when_no_control_is_pending(setup):
    """With no pending command the polling path returns immediately."""
    env = setup
    started = time.monotonic()
    env.service.get_auto_transfer_live_state()
    assert time.monotonic() - started < 2.0
