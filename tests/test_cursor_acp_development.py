import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth
from cli_dispatcher.desktop_service import DesktopService


SESSION = '05291313-a10d-42b5-9cad-05aff6e4c9a2'
NEW_SESSION = 'test-acp-session'
SERVER = r"""
import json, os, subprocess, sys
from pathlib import Path

selected_session, mode, new_session = sys.argv[1:]
def read():
    return json.loads(input())

def send(**payload):
    print(json.dumps(dict(jsonrpc='2.0', **payload)), flush=True)

def respond(result):
    send(id=request['id'], result=result)

request = read()
assert request['method'] == 'initialize'
respond({'agentCapabilities': {'loadSession': True}})
request = read()
assert request['method'] == 'authenticate'
respond({})
request = read()
assert Path(request['params']['cwd']).resolve() == Path.cwd()
assert request['params']['mcpServers'] == []
if mode == 'new':
    assert request['method'] == 'session/new'
    assert 'sessionId' not in request['params']
    session = new_session
else:
    assert request['method'] == 'session/load'
    assert request['params']['sessionId'] == selected_session
    session = selected_session
if mode == 'missing':
    send(id=request['id'], error={'code': -32602, 'message': 'Invalid params',
         'data': {'message': 'Session not found in ACP storage'}})
    for line in sys.stdin:
        Path('unexpected-request.txt').write_text(line)
    sys.exit(0)
setup = {'modes': {'currentModeId': 'ask', 'availableModes': [{'id': 'agent'}]},
         'models': {'currentModelId': 'test-model'}}
if mode == 'new':
    setup['sessionId'] = session
respond(setup)
request = read()
assert request['method'] == 'session/set_mode'
assert request['params'] == {'sessionId': session, 'modeId': 'agent'}
respond({})
request = read()
assert request['method'] == 'session/prompt'
assert request['params']['sessionId'] == session
prompt = request['params']['prompt'][0]['text']
assert 'Get-Location' in prompt and 'Get-Item -LiteralPath .' in prompt
assert '$(...)' in prompt and 'if' in prompt
assert prompt.endswith('\n\nTask:\ntest only')
if mode == 'new':
    send(method='session/update', params={'sessionId': session, 'update': {
        'sessionUpdate': 'agent_message_chunk', 'content': {'text': 'new session'}}})
    respond({'stopReason': 'end_turn'})
    sys.exit(0)
if mode == 'budget':
    send(method='session/update', params={'sessionId': session, 'update': {
        'sessionUpdate': 'agent_message_chunk', 'content': {'text': 'saved partial'}}})
    sys.stdin.readline()
    sys.exit(0)

def permission(number, tool):
    params = {'sessionId': session, 'toolCall': tool, 'options': [
        {'kind': 'allow_once', 'optionId': 'allow'},
        {'kind': 'reject_once', 'optionId': 'reject'},
        {'kind': 'allow_always', 'optionId': 'always'}]}
    send(id=number, method='session/request_permission', params=params)
    if number == 201:
        send(id=number, method='session/request_permission', params=params)
    reply = read()
    if reply.get('method') == 'session/cancel':
        send(id=reply['id'], result={})
        sys.exit(0)
    assert reply['id'] == number
    return reply['result']['outcome']['optionId']

if mode == 'read':
    read_command = "Write-Output 'Location: (workspace)'; Get-Location | Select-Object Path; Get-ChildItem -LiteralPath . -Name"
    assert permission(210, {'kind': 'execute', 'rawInput': {
        'command': read_command,
        'cwd': str(Path.cwd())}}) == 'allow'
    output = subprocess.check_output(['powershell.exe', '-NoProfile', '-NonInteractive',
                                      '-Command', f'& {{ {read_command} }} | Out-String -Width 4096'], text=True)
    assert 'Location: (workspace)' in output
    assert str(Path.cwd()) in output
    send(method='session/update', params={'sessionId': session, 'update': {
        'sessionUpdate': 'agent_message_chunk', 'content': {'text': 'read approved'}}})
    respond({'stopReason': 'end_turn'})
    sys.exit(0)

assert permission(201, {'kind': 'edit', 'rawInput': {'path': 'allowed.txt'}}) == 'allow'
Path('allowed.txt').write_text('approved')
cmd = ['cmd.exe', '/d', '/c', 'echo ACP_SHELL_OK'] if os.name == 'nt' else ['sh', '-c', 'echo ACP_SHELL_OK']
assert permission(202, {'kind': 'execute', 'rawInput': {'command': cmd, 'cwd': str(Path.cwd())}}) == 'allow'
output = subprocess.check_output(cmd, text=True).strip()
assert permission(203, {'kind': 'delete', 'rawInput': {'path': 'denied.txt'}}) == 'reject'
assert permission(204, {'kind': 'edit', 'rawInput': {'path': '../outside.txt'}}) == 'reject'
send(method='session/update', params={'sessionId': session, 'update': {
    'sessionUpdate': 'agent_message_chunk', 'content': {'text': output}}})
respond({'stopReason': 'end_turn'})
"""


@pytest.fixture
def run_acp(monkeypatch, tmp_path):
    auth.reset_process_state()
    host = SimpleNamespace(lock=threading.RLock(), _cursor_permissions=acp_cursor.AcpPermissionRequests(),
                           data_dir=tmp_path)
    host._record_cursor_acp_model_catalog = lambda *args: DesktopService._record_cursor_acp_model_catalog(host, *args)

    def run(mode, active_limit=None):
        if active_limit is not None:
            prompt = acp_cursor.AcpCursorClient.prompt
            monkeypatch.setattr(acp_cursor.AcpCursorClient, 'prompt',
                                lambda self, text, *, timeout, should_stop: prompt(
                                    self, text, timeout=active_limit, should_stop=should_stop))
        monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command',
                            lambda: [sys.executable, '-u', '-c', SERVER, SESSION, mode, NEW_SESSION])
        task = SimpleNamespace(task_id='test-task', chat_id=SESSION, body='test only',
                               manual_permit=auth.authorize_manual(), acp_session=None if mode == 'new' else SESSION,
                               cursor_mode='agent_new' if mode == 'new' else 'agent')
        return DesktopService._develop_with_cursor_acp(
            host, task, tmp_path, auth.automatic_revision(), auth.stopped)

    yield host._cursor_permissions, run
    auth.reset_process_state()


def pending(broker, future):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        assert not future.done(), future.result() if future.done() else None
        requests = broker.view()
        if requests:
            assert len(requests) == 1
            return requests[0]
        time.sleep(0.025)
    pytest.fail('No permission request')


def test_owner_gates_file_shell_rejection_and_workspace(run_acp, tmp_path):
    broker, run = run_acp
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(run, 'prompt', 1)
        try:
            first = pending(broker, result)
            time.sleep(1.1)
            assert not result.done()
            assert 'ACP_SHELL_OK' in first['details']
            assert (tmp_path / 'allowed.txt').read_text() == 'approved'
            broker.answer(first['id'], True)
            with pytest.raises(ValueError, match='закрыт'):
                broker.answer(first['id'], True)
            second = pending(broker, result)
            assert 'denied.txt' in second['details']
            broker.answer(second['id'], False)
            outcome = result.result(10)
            assert (outcome['status'], outcome['text'], outcome['session_id'], outcome['model']) == (
                'sent', 'ACP_SHELL_OK', SESSION, 'test-model')
        finally:
            auth.stop()
    assert not (tmp_path / 'denied.txt').exists()
    assert not (tmp_path.parent / 'outside.txt').exists()
    assert broker.view() == []


def test_stop_closes_pending_shell_permission(run_acp, tmp_path):
    broker, run = run_acp
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(run, 'prompt')
        try:
            request = pending(broker, result)
            auth.stop()
            assert broker.view() == []
            assert result.result(10)['status'] == 'stopped'
            with pytest.raises(ValueError, match='закрыт'):
                broker.answer(request['id'], True)
        finally:
            auth.stop()
    assert not (tmp_path / 'denied.txt').exists()


def test_safe_composite_read_is_allowed_without_owner(run_acp):
    broker, run = run_acp
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(run, 'read')
        try:
            while not result.done():
                assert broker.view() == []
                time.sleep(0.01)
            outcome = result.result()
            assert (outcome['status'], outcome['text']) == ('sent', 'read approved')
            assert outcome['acp_diagnostics']['prompt']['permission_count'] == 1
        finally:
            auth.stop()


@pytest.mark.parametrize(('command', 'allowed'), [
    ('Get-ChildItem . | Select-Object -First 5 -Property Name,Length | Format-Table', True),
    ("Get-Item -LiteralPath 'file with spaces.txt'; Write-Output 'done'", True),
    ('Get-Item .\nGet-ChildItem -File', True),
    ('Get-Item . && Write-Output done', True),
    ('Get-Item .; Remove-Item file.txt', False),
    ('Get-Item . | ForEach-Object { Remove-Item file.txt }', False),
    ('Write-Output "$(Remove-Item file.txt)"', False),
    ('Write-Output "ok" > file.txt', False),
    ('Get-Item ../outside.txt', False),
    ("Get-Item '.. /outside.txt'", False),
    ('Get-Item Env:PATH', False),
    ('Get-Item \\\\server\\share', False),
    ('Get-Item file.txt:alternate', False),
    ('Get-Item -Path . -Stream *', False),
    ('Get-ChildItem -FollowSymlink', False),
    ('Get-Item . | Select-Object -Property @{n="x";e={Get-Process}}', False),
    ('Get-Item . | Format-Table -GroupBy { Get-Process }', False),
    ('Get-Item .; & ([ScriptBlock]::Create("Get-Process"))', False),
    ('Write-Output ok`\nRemove-Item file.txt', False),
    ('powershell -Command "Get-Item ."', False),
])
def test_power_shell_read_policy_is_conservative(tmp_path, command, allowed):
    tool = {'kind': 'execute', 'rawInput': {'command': command, 'cwd': str(tmp_path)}}
    assert acp_cursor.AcpPermissionRequests._automatic_read(tmp_path, tool) is allowed


def test_stopped_read_is_not_authorized(tmp_path):
    broker = acp_cursor.AcpPermissionRequests()
    tool = {'kind': 'execute', 'rawInput': {'command': 'Get-Item .', 'cwd': str(tmp_path)}}
    assert broker.wait('test', tmp_path, tool, lambda: True) is None
    assert broker.view() == []


@pytest.mark.parametrize('extra', [
    {'working_directory': '..'},
    {'cwd': '.', 'workdir': 'other'},
    {'script': 'Remove-Item data.txt'},
    {'shell': 'cmd.exe'},
])
def test_read_requests_with_unverified_execution_context_stay_manual(tmp_path, extra):
    tool = {'kind': 'execute', 'rawInput': {'command': 'Get-Item .', **extra}}
    assert not acp_cursor.AcpPermissionRequests._automatic_read(tmp_path, tool)


@pytest.mark.skipif(os.name != 'nt', reason='Drive-qualified Windows paths')
def test_absolute_read_path_must_stay_inside_project(tmp_path):
    for path, allowed in ((tmp_path / 'file.txt', True), (tmp_path.parent / 'file.txt', False)):
        tool = {'kind': 'execute', 'rawInput': {'command': f"Get-Item -LiteralPath '{path}'"}}
        assert acp_cursor.AcpPermissionRequests._automatic_read(tmp_path, tool) is allowed


def test_resume_failure_does_not_create_replacement(run_acp, tmp_path):
    _, run = run_acp
    result = run('missing')
    assert result['status'] == 'unavailable'
    assert 'Invalid params: Session not found in ACP storage' in result['detail']
    assert not (tmp_path / 'unexpected-request.txt').exists()


def test_explicit_new_session_returns_its_own_id(run_acp):
    _, run = run_acp
    outcome = run('new')
    assert (outcome['status'], outcome['text'], outcome['session_id'], outcome['model']) == (
        'sent', 'new session', NEW_SESSION, 'test-model')


def test_budget_exhaustion_saves_partial_response_and_exit_confirmation(run_acp):
    _, run = run_acp
    outcome = run('budget', 0.5)
    assert (outcome['status'], outcome['text'], outcome['model']) == (
        'budget_exhausted', 'saved partial', 'test-model')
    trace = outcome['acp_diagnostics']
    assert trace['prompt']['last_update'] == 'agent_message_chunk'
    assert trace['prompt']['active_ms'] >= 490
    assert trace['process']['exit_confirmed']
