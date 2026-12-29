"""M9.12 acceptance: real DesktopService/RPC/hub/registry with a stand-in ACP process.

Substituted only: the CursorCLI process (a local JSON-RPC script), the isolated
profile (temp dir instead of a junction into the real session store), and the
ChatGPT delivery transport (captured in-process). Everything else — routing,
queue, registry persistence, model assignment, prompt text, rollback — is real.
"""
import json
import sys
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from cli_dispatcher import acp_cursor, automatic_send_auth as auth, gpt_return_auth
from cli_dispatcher.desktop_service import DesktopApi, DesktopService
from cli_dispatcher.multi_agent import MultiAgentHub, ParsedCommand

ORIGINAL = 'a0000000-0000-4000-8000-000000000066'
CREATED = 'a0000000-0000-4000-8000-000000000099'
MODEL = 'deepseek-v41-flash-1017[reasoning_effort=high]'
SECRET = 'TOKEN=must-not-leak-anywhere'

FAKE_ACP = r'''
import json, sys, time
from pathlib import Path

scenario, log_path, created_id = sys.argv[1:4]
log = Path(log_path)
state = {'methods': [], 'prompt': '', 'model_value': None, 'mode': None, 'session': ''}

def save():
    log.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')

def read():
    line = sys.stdin.readline()
    if not line:
        raise SystemExit(0)
    return json.loads(line)

def send(**payload):
    print(json.dumps(dict(jsonrpc='2.0', **payload)), flush=True)

request = read()
assert request['method'] == 'initialize'
state['methods'].append('initialize')
send(id=request['id'], result={'agentCapabilities': {'loadSession': True}})
request = read()
assert request['method'] == 'authenticate'
state['methods'].append('authenticate')
send(id=request['id'], result={})
request = read()
method = request['method']
state['methods'].append(method)
if scenario == 'refuse_new':
    send(id=request['id'], error={'code': -32000, 'message': 'Session limit reached'})
    save()
    raise SystemExit(0)
if method == 'session/new':
    state['session'] = created_id
    result = {'sessionId': created_id}
else:
    state['session'] = request['params']['sessionId']
    result = {'sessionId': state['session']}
result.update({
    'modes': {'currentModeId': 'plan', 'availableModes': [{'id': 'ask'}, {'id': 'agent'}]},
    'models': {'currentModelId': 'default[]'},
    'configOptions': [{'id': 'model', 'category': 'model', 'currentValue': 'default[]',
                       'options': [{'value': 'default[]', 'name': 'Auto'},
                                   {'value': 'deepseek-v41-flash-1017[reasoning_effort=high]',
                                    'name': 'DeepSeek high'}]}],
})
save()
send(id=request['id'], result=result)
request = read()
state['methods'].append(request['method'])
assert request['method'] == 'session/set_mode'
state['mode'] = request['params']['modeId']
save()
send(id=request['id'], result={})
request = read()
state['methods'].append(request['method'])
if scenario == 'refuse_model':
    send(id=request['id'], error={'code': -32602, 'message': 'Invalid model value'})
    save()
    for line in sys.stdin:
        pass
    raise SystemExit(0)
assert request['method'] == 'session/set_config_option', request['method']
state['model_value'] = request['params']['value']
save()
send(id=request['id'], result={'configOptions': [
    {'id': 'model', 'category': 'model', 'currentValue': state['model_value'], 'options': []}]})
request = read()
state['methods'].append(request['method'])
assert request['method'] == 'session/prompt'
state['prompt'] = request['params']['prompt'][0]['text']
save()
if scenario == 'hang':
    time.sleep(60)
    raise SystemExit(0)
if scenario == 'crash':
    raise SystemExit(3)
if scenario == 'empty':
    send(id=request['id'], result={'stopReason': 'end_turn'})
    save()
    raise SystemExit(0)
if scenario == 'wrong_token':
    send(method='session/update', params={'sessionId': state['session'], 'update': {
        'sessionUpdate': 'agent_message_chunk', 'content': {'text': 'Готово, контекст принят.'}}})
    send(id=request['id'], result={'stopReason': 'end_turn'})
    save()
    raise SystemExit(0)
token = state['prompt'].rsplit('без пояснений: ', 1)[-1].strip()
send(method='session/update', params={'sessionId': state['session'], 'update': {
    'sessionUpdate': 'agent_message_chunk', 'content': {'text': token}}})
send(id=request['id'], result={'stopReason': 'end_turn'})
save()
'''

DOCS = {
    'README.md': '# Bridge\n\nПеренос контекста между ACP-сессиями без потери работы.\n',
    'plan.md': '> Сейчас: **M9.12**\n> Ближайший результат: **живая приёмка переноса**\n',
    'MAP.md': '## M9.12\n\nСостояние проверки зафиксировано.\n',
    'DEV_HANDOFF.md': '| HEAD local | `bbbbbbb` |\n',
    'ARCHITECTURE.md': 'Bridge — транспорт и диспетчер. handoff_recovery готовит перенос.\n',
    'AGENTS.md': '- Не перезапускай Production.\n- Без commit и push.\n- Не отправляй реальные сообщения.\n',
}


def make_project(root: Path) -> Path:
    folder = root / 'Work'
    folder.mkdir(parents=True)
    for name, text in DOCS.items():
        (folder / name).write_text(text, encoding='utf-8')
    import subprocess
    run = lambda *args: subprocess.run(['git', *args], cwd=folder, check=True,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run('init', '-b', 'main')
    run('config', 'user.email', 'fixture@example.invalid')
    run('config', 'user.name', 'Fixture')
    run('add', '.')
    run('commit', '-m', 'fixture baseline')
    return folder


@pytest.fixture
def acceptance(tmp_path, monkeypatch):
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    server = tmp_path / 'fake_acp.py'
    server.write_text(FAKE_ACP, encoding='utf-8')
    project = make_project(tmp_path)
    state = tmp_path / 'state'
    state.mkdir()
    returns = state / 'gpt_return'
    returns.mkdir()
    (returns / 'queue.json').write_text(json.dumps({'version': 1, 'items': [], 'expects': [],
                                                    'sent_digests': []}), encoding='utf-8')
    ext = tmp_path / 'ext'
    ext.mkdir()
    inbox = ext / 'inbox.sqlite3'
    import sqlite3
    with sqlite3.connect(inbox) as db:
        db.execute('CREATE TABLE events (state TEXT, result TEXT)')
        db.commit()
    (ext / 'config.json').write_text(json.dumps({'binding_id': 'bind-a', 'pin': 'pin-a',
                                                 'inbox': str(inbox)}), encoding='utf-8')
    log = tmp_path / 'acp.json'
    scenario = {'name': 'ok'}

    service = DesktopService(state, [project], lambda *a, **k: None, 'python -c pass',
                             is_fixture=True, extension_config_dir=ext)
    monkeypatch.setattr(acp_cursor, 'hidden_agent_acp_command',
                        lambda: [sys.executable, '-u', str(server), scenario['name'], str(log), CREATED])
    monkeypatch.setattr(acp_cursor, 'isolated_acp_model', lambda seed: nullcontext(tmp_path / 'profile'))
    monkeypatch.setattr('cli_dispatcher.providers.cursor_cli.find_agent_cmd', lambda: ['cursor-agent'])
    service.register_cursor_cli_agent('BridgeCursor', str(project), MODEL, 'agent')
    hub = service._multi_agent()
    hub.bind_cursor_acp_session('BridgeCursor', hub.registry.get('BridgeCursor').chat_id, ORIGINAL)
    api = DesktopApi(service)
    sent = []
    service._note_gpt_return_expects = lambda reports, **kw: sent.extend(reports)
    yield SimpleNamespace(service=service, api=api, hub=hub, project=project, state=state,
                          ext=ext, log=log, scenario=scenario, sent=sent, tmp=tmp_path)
    auth.reset_process_state()
    gpt_return_auth.reset_process_state()
    service.close()


def acp_log(path: Path) -> dict:
    for _ in range(100):
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            time.sleep(0.05)
    return {}


def agent(env):
    return env.hub.registry.get('BridgeCursor')


def test_transfer_keeps_identity_and_switches_only_the_session(acceptance):
    env = acceptance
    before = agent(env)
    result = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    assert result['ok'] is True, result
    data = result['data']
    assert (data['status'], data['confirmed']) == ('activated', True)
    after = agent(env)
    assert after.alias == before.alias == 'BridgeCursor'
    assert after.project_id == before.project_id
    assert after.chat_id == before.chat_id
    assert after.repo == before.repo
    assert after.cursor_model == MODEL and after.cursor_mode == 'agent'
    assert after.acp_session_id == CREATED
    assert after.previous_acp_session_id == ORIGINAL
    assert data['previous_session_id'] == ORIGINAL and data['new_session_id'] == CREATED
    stored = json.loads((env.state / 'multi_agent' / 'agents.json').read_text(encoding='utf-8'))
    record = stored['agents']['BridgeCursor']
    assert record['acp_session_id'] == CREATED
    assert record['previous_acp_session_id'] == ORIGINAL
    assert record['cursor_model'] == MODEL and record['cursor_mode'] == 'agent'
    assert record['project_id'] == before.project_id


def test_transfer_applies_m906_model_through_set_config_option(acceptance):
    env = acceptance
    env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    log = acp_log(env.log)
    assert log['model_value'] == MODEL
    assert 'reasoning_effort=high' in log['model_value']
    assert log['mode'] == 'ask'
    assert log['methods'] == ['initialize', 'authenticate', 'session/new',
                              'session/set_mode', 'session/set_config_option', 'session/prompt']


def test_transfer_context_carries_restrictions_and_no_secrets(acceptance):
    env = acceptance
    env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, SECRET)
    prompt = acp_log(env.log)['prompt']
    assert '## Решения, ограничения и запреты владельца' in prompt
    assert 'Не перезапускай Production.' in prompt
    assert 'Без commit и push.' in prompt
    assert 'BridgeCursor' in prompt and env.project.name in prompt and ORIGINAL in prompt
    assert 'must-not-leak' not in prompt
    assert 'строка скрыта' in prompt or 'Решения, ограничения' in prompt
    tail = prompt[prompt.index('## Инструкция новой сессии'):]
    assert 'Подтверди получение' in tail
    assert 'не повторяй исторические задания' in tail.lower()
    assert 'BRIDGE_ACP_TRANSFER_OK' in prompt


def test_next_task_is_routed_to_the_new_session(acceptance, monkeypatch):
    env = acceptance
    env.service.is_fixture = False
    env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    reply = env.hub.route(ParsedCommand(target='BridgeCursor', body='проверка маршрута'),
                          source_id='after-transfer', manual_permit=auth.authorize_manual())
    assert reply['ok'] is True, reply
    task = env.hub._lanes['BridgeCursor'].queue.pop(0)
    assert task.acp_session == CREATED
    result = env.service._deliver_cursor_cli_task(task)
    assert result['status'] == 'sent', result
    assert result['session_id'] == CREATED
    assert acp_log(env.log)['session'] == CREATED


def test_restart_reads_previous_session_and_rollback_returns_without_generation(acceptance):
    env = acceptance
    env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    prompts_before = acp_log(env.log)['prompt']
    restored = MultiAgentHub(env.state / 'multi_agent')
    record = restored.registry.get('BridgeCursor')
    assert record.acp_session_id == CREATED and record.previous_acp_session_id == ORIGINAL
    rolled = env.api.rollback_cursor_cli_acp_session('BridgeCursor', CREATED)
    assert rolled['ok'] is True, rolled
    assert rolled['data']['status'] == 'rolled_back'
    assert rolled['data']['active_session_id'] == ORIGINAL
    assert agent(env).acp_session_id == ORIGINAL
    assert agent(env).previous_acp_session_id == ''
    assert acp_log(env.log)['prompt'] == prompts_before
    assert env.hub._lanes['BridgeCursor'].queue == []


def test_routing_after_rollback_uses_the_previous_session(acceptance):
    env = acceptance
    env.service.is_fixture = False
    env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    env.api.rollback_cursor_cli_acp_session('BridgeCursor', CREATED)
    reply = env.hub.route(ParsedCommand(target='BridgeCursor', body='после возврата'),
                          source_id='after-rollback', manual_permit=auth.authorize_manual())
    assert reply['ok'] is True, reply
    task = env.hub._lanes['BridgeCursor'].queue.pop(0)
    assert task.acp_session == ORIGINAL
    assert env.service._deliver_cursor_cli_task(task)['status'] == 'sent'
    assert acp_log(env.log)['session'] == ORIGINAL


@pytest.mark.parametrize('scenario,needle', [
    ('refuse_new', 'Session limit reached'),
    ('refuse_model', 'Invalid model value'),
    ('crash', 'ACP'),
    ('empty', 'не подтвердил'),
    ('wrong_token', 'не подтвердил'),
])
def test_acp_failures_keep_the_previous_binding(acceptance, scenario, needle):
    env = acceptance
    env.scenario['name'] = scenario
    result = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    data = result['data']
    assert data['status'] in ('failed', 'uncertain'), data
    assert data['confirmed'] is False
    assert needle in (data.get('reason') or ''), data
    assert agent(env).acp_session_id == ORIGINAL
    assert env.hub._lanes['BridgeCursor'].queue == []
    retry = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    assert retry['data']['status'] in ('failed', 'uncertain')


def test_stale_card_and_double_click(acceptance):
    env = acceptance
    stale = env.api.transfer_cursor_cli_acp_session(
        'BridgeCursor', 'a0000000-0000-4000-8000-0000000000ff', '')
    assert stale['data']['status'] == 'refused'
    assert 'устарел' in stale['data']['reason'].lower()
    assert env.hub._lanes['BridgeCursor'].queue == []
    env.hub.begin_transfer('BridgeCursor', 'op-running')
    try:
        busy = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
        assert busy['data']['status'] == 'busy'
        rollback = env.api.rollback_cursor_cli_acp_session('BridgeCursor', ORIGINAL)
        assert rollback['data']['status'] in ('refused', 'already')
    finally:
        env.hub.end_transfer('BridgeCursor')
    assert agent(env).acp_session_id == ORIGINAL


def test_incomplete_context_creates_no_session(acceptance):
    env = acceptance
    (env.project / 'AGENTS.md').unlink()
    result = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    assert result['data']['status'] == 'refused'
    assert 'неполн' in result['data']['reason']
    assert not env.log.exists()
    assert agent(env).acp_session_id == ORIGINAL


def test_task_arriving_during_transfer_is_refused_not_lost(acceptance, monkeypatch):
    env = acceptance
    captured = {}

    def hook():
        captured['reply'] = env.hub.route(
            ParsedCommand(target='BridgeCursor', body='во время переноса'),
            source_id='during-transfer', manual_permit=auth.authorize_manual())

    original = acp_cursor.AcpCursorClient.prompt

    def prompt(self, text, **kwargs):
        hook()
        return original(self, text, **kwargs)

    monkeypatch.setattr(acp_cursor.AcpCursorClient, 'prompt', prompt)
    result = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    assert result['data']['status'] == 'activated'
    assert captured['reply']['ok'] is False
    assert captured['reply']['reason'] == 'acp_transfer_in_progress'
    lane = env.hub._lanes['BridgeCursor']
    assert lane.queue == [] and lane.current is None
    again = env.hub.route(ParsedCommand(target='BridgeCursor', body='после переноса'),
                          source_id='after', manual_permit=auth.authorize_manual())
    assert again['ok'] is True
    assert env.hub._lanes['BridgeCursor'].queue.pop(0).acp_session == CREATED


def test_stop_during_transfer_keeps_the_binding(acceptance, monkeypatch):
    env = acceptance
    env.scenario['name'] = 'hang'
    original = acp_cursor.AcpCursorClient.prompt

    def prompt(self, text, **kwargs):
        thread = threading.Thread(target=lambda: (time.sleep(0.6), auth.stop()), daemon=True)
        thread.start()
        return original(self, text, **kwargs)

    monkeypatch.setattr(acp_cursor.AcpCursorClient, 'prompt', prompt)
    started = time.monotonic()
    result = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    assert time.monotonic() - started < 30
    assert result['data']['status'] in ('refused', 'failed')
    assert result['data']['confirmed'] is False
    assert agent(env).acp_session_id == ORIGINAL


def test_notification_is_single_and_never_goes_to_a_changed_chat(acceptance, monkeypatch):
    env = acceptance
    gpt_return_auth.arm_on()
    first = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    assert first['data']['return_delivery'] == 'queued'
    assert len(env.sent) == 1
    text = env.sent[0]['task']['text']
    assert 'BRIDGE_ACP_TRANSFER' in text
    assert f'active_session_id: {CREATED}' in text and f'previous_session_id: {ORIGINAL}' in text
    assert env.sent[0]['task']['gpt_binding'] == 'bind-a'
    assert env.hub.results.get('bridge', env.sent[0]['task']['task_id'])['text'] == text

    env.api.rollback_cursor_cli_acp_session('BridgeCursor', CREATED)
    gpt_return_auth.arm_on()
    sent_before = len(env.sent)

    def rebind():
        config = json.loads((env.ext / 'config.json').read_text(encoding='utf-8'))
        config.update(binding_id='bind-b', pin='pin-b')
        (env.ext / 'config.json').write_text(json.dumps(config), encoding='utf-8')

    original = acp_cursor.AcpCursorClient.prompt

    def prompt(self, text, **kwargs):
        rebind()
        return original(self, text, **kwargs)

    monkeypatch.setattr(acp_cursor.AcpCursorClient, 'prompt', prompt)
    changed = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    assert changed['data']['status'] == 'activated'
    assert changed['data']['return_delivery'] == 'binding_changed'
    assert len(env.sent) == sent_before
    assert agent(env).acp_session_id == CREATED


def test_binding_changed_before_start_targets_the_current_chat(acceptance):
    """A binding replaced before the operation is the new, valid destination."""
    env = acceptance
    config = json.loads((env.ext / 'config.json').read_text(encoding='utf-8'))
    config.update(binding_id='bind-b', pin='pin-b')
    (env.ext / 'config.json').write_text(json.dumps(config), encoding='utf-8')
    gpt_return_auth.arm_on()
    result = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    assert result['data']['status'] == 'activated'
    assert result['data']['return_delivery'] == 'queued'
    assert env.sent[0]['task']['gpt_binding'] == 'bind-b'


def test_notification_skipped_when_auto_return_is_off(acceptance):
    env = acceptance
    gpt_return_auth.stop()
    result = env.api.transfer_cursor_cli_acp_session('BridgeCursor', ORIGINAL, '')
    assert result['data']['status'] == 'activated'
    assert result['data']['return_delivery'] == 'auto_return_off'
    assert env.sent == []


def test_unsupported_agent_and_unknown_alias_are_refused(acceptance):
    env = acceptance
    assert env.api.transfer_cursor_cli_acp_session('missing', '', '')['data']['status'] == 'refused'
    env.hub.register(alias='Plain', repo=str(env.project), executor='codex')
    result = env.api.transfer_cursor_cli_acp_session('Plain', '', '')
    assert result['data']['status'] == 'refused'
    assert 'CursorCLI' in result['data']['reason']
