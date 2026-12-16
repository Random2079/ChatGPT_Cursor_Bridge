import io
import json
from pathlib import Path

import pytest

from bridge import host_send_gate
from cli_dispatcher import automatic_send_auth as auth
from cli_dispatcher.multi_agent import CURSOR_CLI_ALIAS, MultiAgentHub, ParsedCommand
from cli_dispatcher.providers import cursor_cli


SESSION = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'


def test_manual_task_uses_same_lane_and_stop_revokes_waiting_permits(tmp_path):
    auth.reset_process_state()
    try:
        hub = MultiAgentHub(tmp_path / 'agents',
                            probe_executor=lambda _: dict(available=True),
                            deliver=lambda task: dict(status='sent', text='answer')
                            if auth.redeem(task.manual_permit) else dict(status='stopped'))
        hub.register(alias=CURSOR_CLI_ALIAS, chat_id=SESSION, repo=str(tmp_path),
                     executor='cursor_cli', bound_at_ms=10,
                     # RELEASE.2: CursorCLI defaults to Agent+ACP since 7177ac4.
                     # This test exercises the plain CLI lane, so pin Ask explicitly.
                     cursor_mode='ask')
        command = ParsedCommand(body='test', target=CURSOR_CLI_ALIAS)
        hub.route(command, source_id='auto', received_at_ms=11)
        permit = auth.authorize_manual()
        hub.route(command, source_id='manual', manual_permit=permit)
        report = hub.process_ready(manual_only=True)[0]
        assert report['answer'] == 'answer'
        assert report['task']['manual']
        assert hub.history(CURSOR_CLI_ALIAS)['items'][0]['text'] == 'answer'
        assert hub.activity_snapshot()['agents'][0]['queue_length'] == 1
        assert not auth.redeem(permit)
        pending = auth.authorize_manual()
        hub.stop_all()
        auth.stop()
        auth.authorize_manual()
        assert not auth.redeem(pending)
        assert auth.status()['mode'] == 'disarmed'
        assert hub.activity_snapshot()['agents'][0]['queue_length'] == 0
    finally:
        auth.reset_process_state()


def test_cursor_cli_lane_persists_binding_and_refuses_old_or_duplicate_commands(tmp_path):
    agents = tmp_path / 'agents'
    MultiAgentHub(agents).register(alias=CURSOR_CLI_ALIAS, chat_id=SESSION, repo=str(tmp_path),
                                   executor='cursor_cli', bound_at_ms=10,
                                   # RELEASE.2: pin the plain CLI lane (default is Agent+ACP).
                                   cursor_mode='ask')
    sent = []
    hub = MultiAgentHub(agents, list_chats=lambda: pytest.fail('CLI does not use IDE CDP'),
                        probe_executor=lambda _: dict(available=True),
                        deliver=lambda task: sent.append(task) or dict(status='sent', text='answer'))
    command = ParsedCommand(body='test', target=CURSOR_CLI_ALIAS)
    assert hub.route(command, source_id='old', received_at_ms=10)['result'] == 'executor_retargeted'
    assert hub.route(command, source_id='new', received_at_ms=11)['result'] == 'queued'
    assert hub.process_ready()[0]['answer'] == 'answer'
    assert sent[0].chat_id == SESSION
    assert hub.route(command, source_id='new', received_at_ms=11)['result'] == 'duplicate'
    hub.stop_all()
    assert hub.route(command, source_id='stopped', received_at_ms=12)['result'] == 'stopped'


def test_cursor_cli_auto_launch_requires_permit_and_exact_destination(tmp_path, monkeypatch):
    calls = []

    class Process:
        stderr = io.StringIO()
        stdout = io.StringIO('\n'.join(map(json.dumps, (
            dict(type='system', subtype='init', session_id=SESSION),
            dict(type='result', session_id=SESSION, result='answer'),
        ))))

        def wait(self, timeout):
            return 0

    def popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return Process()

    monkeypatch.setattr(cursor_cli, 'find_agent_cmd', lambda: ['agent.exe'])
    monkeypatch.setattr(cursor_cli.subprocess, 'Popen', popen)
    monkeypatch.setenv('CURSOR_API_KEY', 'test-key')
    provider = cursor_cli.CursorCliProvider(tmp_path, model='auto')
    auth.reset_process_state()
    try:
        with host_send_gate.bound_automatic_cursor_cli('task', tmp_path, SESSION):
            with pytest.raises(host_send_gate.HostSendDenied):
                provider.send('task', session_id=SESSION, force=False)
        auth.arm_once()
        with host_send_gate.bound_automatic_cursor_cli('task', tmp_path, SESSION):
            with pytest.raises(host_send_gate.HostSendDenied):
                provider.send('other task', session_id=SESSION, force=False)
            assert provider.send('task', session_id=SESSION, force=False).text == 'answer'
            with pytest.raises(host_send_gate.HostSendDenied):
                provider.send('task', session_id=SESSION, force=False)
        assert auth.status()['mode'] == 'disarmed'
        auth.arm_on()
        auth.stop()
        with host_send_gate.bound_automatic_cursor_cli('task', tmp_path, SESSION):
            with pytest.raises(host_send_gate.HostSendDenied):
                provider.send('task', session_id=SESSION, force=False)
        assert len(calls) == 1
        args, kwargs = calls[0]
        assert args[args.index('--resume') + 1] == SESSION
        assert args[args.index('--model') + 1] == 'auto'
        assert args[args.index('--mode') + 1] == 'ask'
        assert args[-2:] == ['--', 'task']
        assert '--trust' not in args and '--force' not in args
        assert 'CURSOR_API_KEY' not in kwargs['env']
        assert Path(kwargs['cwd']) == tmp_path
    finally:
        auth.reset_process_state()
