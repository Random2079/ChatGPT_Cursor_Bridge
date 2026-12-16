import json
import threading

import pytest

from cli_dispatcher.acp_cursor import AcpCursorClient, AcpError, isolated_acp_model
from cli_dispatcher.auto_transfer import addressed_command, parse_addressed_command
from cli_dispatcher.multi_agent import MultiAgentHub


BOUND = '05291313-a10d-42b5-9cad-05aff6e4c9a2'
ACP = '96504aa4-82e7-4df1-9385-b10acd01917d'


def block(headers):
    return f'<<<CURSOR_TASK>>>\n{headers}\nCheck the test file.\n<<<END_CURSOR_TASK>>>'


def test_agent_metadata_is_stripped_and_requires_extension():
    message = block(f'target: CursorCLI\nmode: Agent\nmodel: example-model\nsession: {ACP}')
    parsed = parse_addressed_command(message)
    assert (parsed.target, parsed.mode, parsed.model, parsed.session, parsed.body) == (
        'CursorCLI', 'agent', 'example-model', ACP, 'Check the test file.')
    with pytest.raises(ValueError, match='расширение'):
        addressed_command(message)
    assert parse_addressed_command(block('target: CursorCLI')).mode is None


@pytest.mark.parametrize('headers', [
    'mode: Agent',
    'target: CursorCLI\nmode: Plan',
    'target: CursorCLI\nmode: Agent',
    'target: CursorCLI\nmode: Agent\nsession: new',
    f'target: CursorCLI\nmode: Ask\nsession: {ACP}',
    f'target: CursorCLI\nmode: Agent\nsession: {ACP}\nmode: Ask',
])
def test_invalid_metadata_refuses_without_legacy_fallback(headers):
    with pytest.raises(ValueError):
        parse_addressed_command(block(headers))


def test_route_keeps_exact_session_and_dedupe_with_confirmed_gpt_binding(tmp_path):
    hub = MultiAgentHub(tmp_path)
    hub.register(alias='CursorCLI', chat_id=BOUND, repo=str(tmp_path), executor='cursor_cli', bound_at_ms=10)
    parsed = parse_addressed_command(block(f'target: CursorCLI\nmode: Agent\nsession: {ACP}'))
    assert hub.route(parsed, source_id='event', received_at_ms=11)['result'] == 'refused'
    accepted = hub.route(parsed, source_id='event', received_at_ms=11, gpt_binding='pin-binding')
    assert accepted['ok']
    assert not hub.route(parsed, source_id='event', received_at_ms=11, gpt_binding='pin-binding')['ok']
    task, = hub._lanes['CursorCLI'].queue
    assert (task.chat_id, task.acp_session, task.gpt_binding, task.cursor_mode, task.manual_permit) == (
        BOUND, ACP, 'pin-binding', 'agent', None)


def test_history_proves_session_only_for_its_current_target(tmp_path):
    results = MultiAgentHub(tmp_path).results
    results.store(project_id='CursorCLI', chat_id=BOUND, task_id='task', alias='CursorCLI',
                  status='sent', session_id=ACP)
    assert results.knows_acp_session(project_id='CursorCLI', chat_id=BOUND, session_id=ACP)
    assert not results.knows_acp_session(project_id='other', chat_id=BOUND, session_id=ACP)
    assert not results.knows_acp_session(project_id='CursorCLI', chat_id='other', session_id=ACP)


def test_agent_does_not_block_a_synchronous_inbox_poll(tmp_path):
    started, release = threading.Event(), threading.Event()

    def deliver(task):
        started.set()
        release.wait(5)
        return {'status': 'sent', 'text': 'done'}

    hub = MultiAgentHub(tmp_path, deliver=deliver, probe_executor=lambda _: {'available': True})
    hub.register(alias='CursorCLI', chat_id=BOUND, repo=str(tmp_path), executor='cursor_cli', bound_at_ms=10)
    parsed = parse_addressed_command(block(f'target: CursorCLI\nmode: Agent\nsession: {ACP}'))
    hub.route(parsed, source_id='event', received_at_ms=11, gpt_binding='binding')
    try:
        assert hub.process_ready() == []
        assert started.wait(2)
        assert hub._lanes['CursorCLI'].busy
    finally:
        release.set()


def test_select_acp_model_requires_exact_confirmation(tmp_path):
    client = AcpCursorClient(['test'], tmp_path)
    client.session_id = ACP
    available = {'id': 'model', 'category': 'model', 'currentValue': 'default[]',
                 'options': [{'value': 'default[]'}, {'value': 'example[fast=true]'}]}
    session = {'configOptions': [available]}
    assert client.select_model(session, 'auto') == 'default[]'
    with pytest.raises(AcpError, match='не найдена'):
        client.select_model(session, 'missing')
    with pytest.raises(AcpError, match='не подтвердил'):
        client.select_model(session, 'example')
    available['currentValue'] = 'example[fast=true]'
    assert client.select_model(session, 'example') == 'example[fast=true]'
    available['options'].append({'value': 'example[fast=false]'})
    with pytest.raises(AcpError, match='неоднозначна'):
        client.select_model(session, 'example')
    assert client.select_model(session, 'example[fast=true]') == 'example[fast=true]'


def test_acp_budget_is_snapshotted_and_survives_stop_and_restart(tmp_path):
    hub = MultiAgentHub(tmp_path)
    hub.register(alias='CursorCLI', chat_id=BOUND, repo=str(tmp_path), executor='cursor_cli', bound_at_ms=10)
    parsed = parse_addressed_command(block(f'target: CursorCLI\nmode: Agent\nsession: {ACP}'))
    assert hub.route(parsed, source_id='a', received_at_ms=11, gpt_binding='binding')['ok']
    hub.set_cursor_acp_budget(600)
    assert hub.route(parsed, source_id='b', received_at_ms=11, gpt_binding='binding')['ok']
    # RELEASE.2: DEFAULT_ACP_BUDGET_S became 0 ("без ограничения") in fb12e30,
    # documented in ARCHITECTURE.md. The first task snapshots 0, the second 600.
    assert [x.budget_s for x in hub._lanes['CursorCLI'].queue] == [0, 600]
    # RELEASE.2: fb12e30 replaced the fixed option list with "any integer >= 0",
    # so 15 is now valid. The guard that remains is a negative value.
    with pytest.raises(ValueError):
        hub.set_cursor_acp_budget(-1)
    hub.stop_all()
    restarted = MultiAgentHub(tmp_path, deliver=lambda _: pytest.fail('cancelled task relaunched'))
    assert restarted.registry.cursor_acp_budget_s == 600
    assert restarted.process_ready() == []


def test_acp_model_memory_uses_only_a_confirmed_turn_in_this_session(tmp_path):
    results = MultiAgentHub(tmp_path).results
    context = dict(project_id='CursorCLI', chat_id=BOUND, alias='CursorCLI', session_id=ACP)
    results.store(**context, task_id='completed', status='sent', model='first[]')
    results.store(**context, task_id='failed-setup', status='unavailable', model='unexpected[]')
    selector = dict(project_id='CursorCLI', chat_id=BOUND, session_id=ACP)
    assert results.last_acp_model(**selector) == 'first[]'
    results.store(**context, task_id='partial', status='budget_exhausted', model='new[]',
                  acp_diagnostics={'prompt': {'prompt_id': 4}})
    assert results.last_acp_model(**selector) == 'new[]'


def test_profile_override_keeps_permissions_and_shared_session(tmp_path, monkeypatch):
    monkeypatch.setenv('CURSOR_CONFIG_DIR', str(tmp_path))
    sessions = tmp_path / 'acp-sessions'
    sessions.mkdir()
    (sessions / 'marker').write_text('shared', encoding='utf-8')
    config = tmp_path / 'acp-config.json'
    config.write_text('{"selectedModelVariantId":"global[]"}', encoding='utf-8')
    for name in ('cli-config.json', 'permissions.json'):
        (tmp_path / name).write_text('{"fixture":"policy"}', encoding='utf-8')
    with isolated_acp_model('other[]') as private:
        assert json.loads((private / 'acp-config.json').read_text())['selectedModelVariantId'] == 'other[]'
        assert (private / 'acp-sessions').resolve() == sessions.resolve()
        for name in ('cli-config.json', 'permissions.json'):
            assert (private / name).read_bytes() == (tmp_path / name).read_bytes()
    assert not private.exists()
    assert (sessions / 'marker').read_text() == 'shared'
    assert json.loads(config.read_text())['selectedModelVariantId'] == 'global[]'
