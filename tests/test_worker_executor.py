"""Full Direct Worker cycle through MultiAgentHub in an isolated folder."""
from pathlib import Path

from cli_dispatcher.auto_transfer import parse_addressed_command
from cli_dispatcher.automatic_send_auth import arm_on, reset_process_state, stop
from cli_dispatcher.multi_agent import MultiAgentHub
from cli_dispatcher.worker_executor import WorkerAutomaticExecutor


def task(alias: str, body: str) -> str:
    return f'<<<CURSOR_TASK>>>\ntarget: {alias}\n{body}\n<<<END_CURSOR_TASK>>>'


def test_direct_worker_full_cycle_isolated_project(tmp_path):
    reset_process_state()
    arm_on()
    project = tmp_path / 'worker_sandbox'
    project.mkdir()
    journal_root = tmp_path / 'journals'
    executor = WorkerAutomaticExecutor(journal_root)
    delivered = []

    def deliver(item):
        delivered.append(item)
        return executor.run(item, should_stop=lambda: False)

    hub = MultiAgentHub(
        tmp_path / 'multi',
        list_chats=lambda: (_ for _ in ()).throw(AssertionError('Worker must not probe Cursor')),
        probe_executor=executor.probe,
        deliver=deliver,
    )
    hub.register(alias='Worker', repo=str(project), executor='worker', project_id='sandbox')
    snap = hub.snapshot()
    assert snap['agents'][0]['availability'] == 'available'
    assert snap['agents'][0]['source'] == 'worker'

    create_body = (
        'WORKER_DIRECT\n'
        '{"tool":"write_file","args":{"path":"hello.txt","content":"HELLO"}}'
    )
    routed = hub.route(parse_addressed_command(task('Worker', create_body)), source_id='w1')
    assert routed['ok'] is True
    report = hub.process_ready()[0]
    assert report['result'] == 'sent'
    assert (project / 'hello.txt').read_bytes() == b'HELLO'
    assert 'BRIDGE_RESULT' in report['answer']
    assert delivered[0].executor == 'worker'

    edit_body = (
        'WORKER_DIRECT\n'
        '{"tool":"edit_file","args":{"path":"hello.txt","old":"HELLO","new":"BRIDGE_WORKER_OK"}}'
    )
    hub.route(parse_addressed_command(task('Worker', edit_body)), source_id='w2')
    report = hub.process_ready()[0]
    assert report['result'] == 'sent'
    assert (project / 'hello.txt').read_bytes() == b'BRIDGE_WORKER_OK'

    # Same mutating command must not re-apply.
    hub.route(parse_addressed_command(task('Worker', edit_body)), source_id='w3')
    report = hub.process_ready()[0]
    assert report['result'] == 'error'
    assert (project / 'hello.txt').read_bytes() == b'BRIDGE_WORKER_OK'

    stop()
    reset_process_state()


def test_worker_stop_prevents_delivery(tmp_path):
    reset_process_state()
    arm_on()
    project = tmp_path / 'proj'
    project.mkdir()
    executor = WorkerAutomaticExecutor(tmp_path / 'journals')
    hub = MultiAgentHub(
        tmp_path / 'multi',
        probe_executor=executor.probe,
        deliver=lambda item: executor.run(item, should_stop=lambda: True),
    )
    hub.register(alias='Worker', repo=str(project), executor='worker')
    hub.route(parse_addressed_command(task(
        'Worker',
        'WORKER_DIRECT\n{"tool":"write_file","args":{"path":"x.txt","content":"NO"}}',
    )), source_id='stop-1')
    report = hub.process_ready()[0]
    assert report['result'] == 'stopped'
    assert not (project / 'x.txt').exists()
    stop()
    reset_process_state()


def test_worker_and_codex_probes_stay_independent(tmp_path):
    project = tmp_path / 'proj'
    project.mkdir()
    worker = WorkerAutomaticExecutor(tmp_path / 'journals')

    def probe(agent):
        if agent.executor == 'codex':
            return dict(available=False, detail='codex_login_required')
        return worker.probe(agent)

    hub = MultiAgentHub(tmp_path / 'multi', list_chats=lambda: [], probe_executor=probe)
    hub.register(alias='Worker', repo=str(project), executor='worker')
    hub.register(alias='Codex', repo=str(project), executor='codex')
    by_alias = {agent['alias']: agent for agent in hub.snapshot()['agents']}
    assert by_alias['Worker']['availability'] == 'available'
    assert by_alias['Worker']['source'] == 'worker'
    assert by_alias['Codex']['availability'] == 'unavailable'
    assert by_alias['Codex']['source'] == 'codex'


def test_worker_ai_probe_without_ollama_is_unavailable(tmp_path, monkeypatch):
    project = tmp_path / 'proj'
    project.mkdir()
    executor = WorkerAutomaticExecutor(tmp_path / 'journals')
    monkeypatch.setattr('cli_dispatcher.worker_executor.probe_ollama',
                        lambda: dict(available=False, detail='ollama_unavailable'))
    hub = MultiAgentHub(tmp_path / 'multi', probe_executor=executor.probe)
    hub.register(alias='Qwen', repo=str(project), executor='worker_ai')
    assert hub.snapshot()['agents'][0]['availability'] == 'unavailable'


def test_worker_ai_uses_ollama_tool_then_same_file_tools(tmp_path, monkeypatch):
    reset_process_state()
    arm_on()
    project = tmp_path / 'ai_sandbox'
    project.mkdir()
    executor = WorkerAutomaticExecutor(tmp_path / 'journals')
    monkeypatch.setattr(
        'cli_dispatcher.worker_executor.probe_ollama',
        lambda: dict(available=True, detail='ollama_ready'))
    monkeypatch.setattr(
        'cli_dispatcher.bridge_worker.ollama_call',
        lambda prompt, model='qwen3:4b-instruct': (
            'write_file', {'path': 'hello.txt', 'content': 'HELLO'}))
    hub = MultiAgentHub(
        tmp_path / 'multi',
        probe_executor=executor.probe,
        deliver=lambda item: executor.run(item, should_stop=lambda: False),
    )
    hub.register(alias='Qwen', repo=str(project), executor='worker_ai', project_id='ai')
    hub.route(parse_addressed_command(task(
        'Qwen', 'WORKER_AI\nCreate hello.txt with exactly HELLO')), source_id='ai-1')
    report = hub.process_ready()[0]
    assert report['result'] == 'sent'
    assert (project / 'hello.txt').read_bytes() == b'HELLO'
    stop()
    reset_process_state()
