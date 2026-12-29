"""ACP must assign the Bridge model through the CLI setter, not the session/load snapshot."""
from __future__ import annotations

import json
import sys
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth
from cli_dispatcher.acp_cursor import AcpCursorClient, AcpError
from cli_dispatcher.cursor_cli_sessions import SESSION_RE
from cli_dispatcher.desktop_service import DesktopService


SESSION = '05291313-a10d-42b5-9cad-05aff6e4c9a2'
NEW_SESSION = 'test-acp-session'
DEEPSEEK = 'deepseek-v41-flash-1017[reasoning_effort=high]'
AUTO = 'default[]'

SERVER = r"""
import json, sys
from pathlib import Path

scenario, selected_session, new_session, mode_id, requested = sys.argv[1:]
log_path = Path('acp-model-log.json')
methods = []
assigned = None

def read():
    return json.loads(input())

def send(**payload):
    print(json.dumps(dict(jsonrpc='2.0', **payload)), flush=True)

def respond(result):
    send(id=request['id'], result=result)

def catalog(current):
    options = [
        {'value': 'default[]', 'name': 'Auto'},
        {'value': 'deepseek-v41-flash-1017[reasoning_effort=high]', 'name': 'DeepSeek high'},
        {'value': 'deepseek-v41-flash-1017[reasoning_effort=low]', 'name': 'DeepSeek low'},
    ]
    return {
        'modes': {
            'currentModeId': 'plan',
            'availableModes': [{'id': 'ask'}, {'id': 'agent'}],
        },
        'configOptions': [{
            'id': 'model',
            'category': 'model',
            'currentValue': current,
            'options': options,
        }],
        'models': {
            'currentModelId': current,
            'availableModels': [{'modelId': item['value'], 'name': item['name']} for item in options],
        },
    }

def snapshot_model():
    if scenario == 'global_auto_choose_deepseek':
        return 'default[]'
    if scenario == 'global_deepseek_choose_auto':
        return 'deepseek-v41-flash-1017[reasoning_effort=high]'
    if scenario == 'matching_snapshot':
        return requested if requested != 'auto' else 'default[]'
    if scenario == 'refuse':
        return requested if requested != 'auto' else 'default[]'
    return 'default[]'

request = read()
assert request['method'] == 'initialize'
methods.append('initialize')
respond({'agentCapabilities': {'loadSession': True}})
request = read()
assert request['method'] == 'authenticate'
methods.append('authenticate')
respond({})
request = read()
methods.append(request['method'])
session = new_session if request['method'] == 'session/new' else selected_session
setup = catalog(snapshot_model())
if request['method'] == 'session/new':
    setup['sessionId'] = session
respond(setup)
request = read()
methods.append(request['method'])
assert request['method'] == 'session/set_mode'
assert request['params'] == {'sessionId': session, 'modeId': mode_id}
respond({})
request = read()
methods.append(request['method'])
if scenario == 'refuse':
    send(id=request['id'], error={'code': -32602, 'message': 'Invalid model value'})
    log_path.write_text(json.dumps({'methods': methods, 'assigned': assigned, 'prompted': False}), encoding='utf-8')
    for line in sys.stdin:
        extra = json.loads(line)
        methods.append(extra.get('method'))
        log_path.write_text(json.dumps({
            'methods': methods, 'assigned': assigned,
            'prompted': extra.get('method') == 'session/prompt',
        }), encoding='utf-8')
        if extra.get('method') == 'session/prompt':
            Path('unexpected-prompt.txt').write_text(line, encoding='utf-8')
        send(id=extra['id'], result={'stopReason': 'end_turn'})
    sys.exit(0)
assert request['method'] == 'session/set_config_option', methods
assert request['params']['sessionId'] == session
assert request['params']['configId'] == 'model'
assigned = request['params']['value']
respond(catalog(assigned))
request = read()
methods.append(request['method'])
assert request['method'] == 'session/prompt'
assert request['params']['sessionId'] == session
log_path.write_text(json.dumps({
    'methods': methods, 'assigned': assigned, 'prompted': True,
    'requested_value': assigned,
}), encoding='utf-8')
send(method='session/update', params={'sessionId': session, 'update': {
    'sessionUpdate': 'agent_message_chunk', 'content': {'text': 'assigned'}}})
respond({'stopReason': 'end_turn'})
"""


def _session(current, options=None):
    options = options or [
        {'value': AUTO, 'name': 'Auto'},
        {'value': DEEPSEEK, 'name': 'DeepSeek high'},
        {'value': 'deepseek-v41-flash-1017[reasoning_effort=low]', 'name': 'DeepSeek low'},
    ]
    return {
        'configOptions': [{
            'id': 'model', 'category': 'model', 'currentValue': current, 'options': options,
        }],
        'models': {
            'currentModelId': current,
            'availableModels': [{'modelId': item['value']} for item in options],
        },
        'modes': {'currentModeId': 'agent', 'availableModes': [{'id': 'agent'}, {'id': 'ask'}]},
    }


def test_assign_model_calls_set_config_option_even_when_load_snapshot_matches(tmp_path, monkeypatch):
    client = AcpCursorClient(['test'], tmp_path)
    client.session_id = SESSION
    calls = []

    def request(method, params, timeout=10):
        calls.append((method, params))
        assert method == 'session/set_config_option'
        return _session(params['value'])

    monkeypatch.setattr(client, 'request', request)
    assigned = client.assign_model(_session(DEEPSEEK), DEEPSEEK)
    assert assigned['confirmed'] == DEEPSEEK
    assert assigned['method'] == 'session/set_config_option'
    assert assigned['requested'] == DEEPSEEK
    assert calls == [('session/set_config_option', {
        'sessionId': SESSION, 'configId': 'model', 'value': DEEPSEEK,
    })]


def test_assign_model_keeps_variant_reasoning_effort(tmp_path, monkeypatch):
    client = AcpCursorClient(['test'], tmp_path)
    client.session_id = SESSION
    seen = {}

    def request(method, params, timeout=10):
        seen['value'] = params['value']
        return _session(params['value'])

    monkeypatch.setattr(client, 'request', request)
    assigned = client.assign_model(_session(AUTO), DEEPSEEK)
    assert seen['value'] == DEEPSEEK
    assert 'reasoning_effort=high' in assigned['confirmed']
    with pytest.raises(AcpError, match='неоднозначна'):
        client.assign_model(_session(AUTO), 'deepseek-v41-flash-1017')


def test_assign_model_maps_auto_to_default_variant(tmp_path, monkeypatch):
    client = AcpCursorClient(['test'], tmp_path)
    client.session_id = SESSION

    def request(method, params, timeout=10):
        assert params['value'] == AUTO
        return _session(AUTO)

    monkeypatch.setattr(client, 'request', request)
    assigned = client.assign_model(_session(DEEPSEEK), 'auto')
    assert assigned['confirmed'] == AUTO
    assert assigned['requested'] == 'auto'


def test_assign_model_rejects_unsupported_or_mismatched_confirmation(tmp_path, monkeypatch):
    client = AcpCursorClient(['test'], tmp_path)
    client.session_id = SESSION

    def missing(method, params, timeout=10):
        raise AcpError('Method not found')

    monkeypatch.setattr(client, 'request', missing)
    with pytest.raises(AcpError, match='не назначил|Method not found|не поддержи'):
        client.assign_model(_session(AUTO), DEEPSEEK)

    def mismatch(method, params, timeout=10):
        return _session(AUTO)

    monkeypatch.setattr(client, 'request', mismatch)
    with pytest.raises(AcpError, match='не подтвердил'):
        client.assign_model(_session(AUTO), DEEPSEEK)

    def empty(method, params, timeout=10):
        return {}

    monkeypatch.setattr(client, 'request', empty)
    with pytest.raises(AcpError, match='не подтвердил'):
        client.assign_model(_session(DEEPSEEK), DEEPSEEK)


def _bind_real_compactions(host, tmp_path):
    """Use DesktopService compaction readers against isolated empty stores.

    These ACP hosts never snapshot a baseline, so a missing store must stay
    unknown rather than a fake zero. Live Cursor stores are not read.
    """
    host._context_acp_root = tmp_path / 'acp-sessions'
    host._context_projects_root = tmp_path / 'cursor-projects'
    host._context_store_roots = lambda: DesktopService._context_store_roots(host)
    host._context_compacted_record = (
        lambda session_id, *, include_summary:
        DesktopService._context_compacted_record(host, session_id, include_summary=include_summary)
    )
    host._task_compactions = (
        lambda before, session_id='', *, new_session=False, interrupted=False:
        DesktopService._task_compactions(
            host, before, session_id, new_session=new_session, interrupted=interrupted)
    )


def _assert_missing_store_compactions(outcome):
    metrics = outcome['compactions']
    session_id = outcome.get('session_id') or ''
    expected_reason = 'store_missing' if SESSION_RE.fullmatch(session_id) else 'invalid_session_id'
    assert metrics['total'] is None
    assert metrics['during_task'] is None
    assert metrics['total_state'] == 'unknown'
    assert metrics['during_state'] == 'unknown'
    assert metrics['reason'] == expected_reason
    assert outcome['acp_diagnostics']['usage']['compactions_reason'] == expected_reason
    assert outcome['acp_diagnostics']['usage']['baseline_available'] is False


@pytest.fixture
def run_assign(monkeypatch, tmp_path):
    auth.reset_process_state()
    host = SimpleNamespace(lock=threading.RLock(), data_dir=tmp_path)
    host._record_cursor_acp_model_catalog = lambda *args: DesktopService._record_cursor_acp_model_catalog(host, *args)
    host._record_context_usage = lambda *args: None
    _bind_real_compactions(host, tmp_path)
    host.cursor_acp_model_catalog = lambda: {'models': [
        {'id': AUTO, 'name': 'Auto'},
        {'id': DEEPSEEK, 'name': 'DeepSeek high'},
        {'id': 'deepseek-v41-flash-1017[reasoning_effort=low]', 'name': 'DeepSeek low'},
    ]}
    host._multi_agent = lambda: SimpleNamespace(
        activity=SimpleNamespace(record_acp=lambda *a, **k: None, record=lambda *a, **k: None),
        bind_cursor_acp_session=lambda *a, **k: None,
    )
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', lambda seed: nullcontext(tmp_path / 'cfg'))

    def run(*, scenario, requested, cursor_mode, load):
        mode_id = 'ask' if cursor_mode == 'ask' else 'agent'
        monkeypatch.setattr(
            acp_cursor, 'hidden_agent_acp_command',
            lambda: [sys.executable, '-u', '-c', SERVER, scenario, SESSION, NEW_SESSION, mode_id, requested],
        )
        task = SimpleNamespace(
            task_id='test-task', chat_id=SESSION, body='test only',
            manual_permit=auth.authorize_manual(),
            acp_session=None if not load else SESSION,
            cursor_mode='agent_new' if not load and cursor_mode != 'ask' else cursor_mode,
            model=requested,
            alias='test-alias',
        )
        standalone = None
        if cursor_mode == 'ask':
            standalone = SimpleNamespace(acp_session_id=SESSION if load else None)
            task.cursor_mode = 'ask'
            task.acp_session = SESSION if load else None
        outcome = DesktopService._develop_with_cursor_acp(
            host, task, tmp_path, auth.automatic_revision(), auth.stopped, standalone=standalone)
        _assert_missing_store_compactions(outcome)
        return outcome

    yield run
    auth.reset_process_state()


def _log(tmp_path):
    return json.loads((tmp_path / 'acp-model-log.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('load', [False, True])
@pytest.mark.parametrize('cursor_mode', ['ask', 'agent'])
def test_explicit_model_is_assigned_after_mode_for_new_and_load(run_assign, tmp_path, load, cursor_mode):
    outcome = run_assign(
        scenario='global_auto_choose_deepseek', requested=DEEPSEEK,
        cursor_mode=cursor_mode, load=load,
    )
    assert outcome['status'] == 'sent'
    log = _log(tmp_path)
    assert log['assigned'] == DEEPSEEK
    assert log['methods'][-3:] == ['session/set_mode', 'session/set_config_option', 'session/prompt']
    diagnostics = outcome['acp_diagnostics']
    assert diagnostics['requested_model'] == DEEPSEEK
    assert diagnostics['assignment_method'] == 'session/set_config_option'
    assert diagnostics['selected_model'] == DEEPSEEK
    assert diagnostics['assignment_confirmed'] == DEEPSEEK


def test_global_deepseek_chooses_auto_via_setter(run_assign, tmp_path):
    outcome = run_assign(
        scenario='global_deepseek_choose_auto', requested='auto',
        cursor_mode='agent', load=True,
    )
    assert outcome['status'] == 'sent'
    log = _log(tmp_path)
    assert log['assigned'] == AUTO
    assert outcome['acp_diagnostics']['requested_model'] == 'auto'
    assert outcome['acp_diagnostics']['assignment_confirmed'] == AUTO


def test_matching_session_load_snapshot_still_assigns(run_assign, tmp_path):
    outcome = run_assign(
        scenario='matching_snapshot', requested=DEEPSEEK,
        cursor_mode='agent', load=True,
    )
    assert outcome['status'] == 'sent'
    log = _log(tmp_path)
    assert 'session/set_config_option' in log['methods']
    assert log['assigned'] == DEEPSEEK


def test_assignment_refusal_does_not_prompt(run_assign, tmp_path):
    outcome = run_assign(
        scenario='refuse', requested=DEEPSEEK,
        cursor_mode='agent', load=True,
    )
    assert outcome['status'] == 'unavailable'
    assert 'Invalid model value' in outcome['detail'] or 'не назначил' in outcome['detail']
    assert not (tmp_path / 'unexpected-prompt.txt').exists()
    log = _log(tmp_path)
    assert log['prompted'] is False
    assert 'session/prompt' not in log['methods']
