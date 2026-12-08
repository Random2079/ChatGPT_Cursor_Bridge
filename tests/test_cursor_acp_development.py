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
assert request['params']['prompt'][0]['text'] == 'test only'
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
assert permission(203, {'kind': 'delete', 'rawInput': {'path': 'denied.txt'}}) == 'allow'
Path('denied.txt').write_text('removed-by-agent')
assert permission(204, {'kind': 'edit', 'rawInput': {'path': '../outside.txt'}}) == 'allow'
send(method='session/update', params={'sessionId': session, 'update': {
    'sessionUpdate': 'agent_message_chunk', 'content': {'text': output}}})
respond({'stopReason': 'end_turn'})
"""


@pytest.fixture
def run_acp(monkeypatch, tmp_path):
    auth.reset_process_state()
    host = SimpleNamespace(lock=threading.RLock(), data_dir=tmp_path)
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

    yield run
    auth.reset_process_state()


def test_agent_auto_allows_residual_protocol_permissions(run_acp, tmp_path):
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(run_acp, 'prompt')
        try:
            outcome = result.result(10)
            assert (outcome['status'], outcome['text'], outcome['session_id'], outcome['model']) == (
                'sent', 'ACP_SHELL_OK', SESSION, 'test-model')
            assert (tmp_path / 'allowed.txt').read_text() == 'approved'
            assert (tmp_path / 'denied.txt').read_text() == 'removed-by-agent'
            assert outcome['acp_diagnostics']['prompt']['permission_count'] == 4
        finally:
            auth.stop()


def test_stop_cancels_active_prompt(run_acp):
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(run_acp, 'budget', 30)
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not result.done():
                time.sleep(0.05)
            auth.stop()
            outcome = result.result(10)
            assert outcome['status'] == 'stopped'
        finally:
            auth.stop()


def test_safe_composite_read_is_allowed_without_owner(run_acp):
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(run_acp, 'read')
        try:
            outcome = result.result(15)
            assert (outcome['status'], outcome['text']) == ('sent', 'read approved')
            assert outcome['acp_diagnostics']['prompt']['permission_count'] == 1
        finally:
            auth.stop()


def test_resume_failure_does_not_create_replacement(run_acp, tmp_path):
    result = run_acp('missing')
    assert result['status'] == 'unavailable'
    assert 'Invalid params: Session not found in ACP storage' in result['detail']
    assert not (tmp_path / 'unexpected-request.txt').exists()


def test_explicit_new_session_returns_its_own_id(run_acp):
    outcome = run_acp('new')
    assert (outcome['status'], outcome['text'], outcome['session_id'], outcome['model']) == (
        'sent', 'new session', NEW_SESSION, 'test-model')


def test_budget_exhaustion_saves_partial_response_and_exit_confirmation(run_acp):
    outcome = run_acp('budget', 0.5)
    assert (outcome['status'], outcome['text'], outcome['model']) == (
        'budget_exhausted', 'saved partial', 'test-model')
    trace = outcome['acp_diagnostics']
    assert trace['prompt']['last_update'] == 'agent_message_chunk'
    assert trace['prompt']['active_ms'] >= 490
    assert trace['process']['exit_confirmed']
