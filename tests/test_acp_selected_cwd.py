"""Selected disposable project becomes ACP cwd; agent -p delivers there."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from cli_dispatcher.acp_pair import AcpCursorEndpoint, ACP_PIN
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.providers.base import TurnResult


def test_default_factory_uses_selected_disposable_copy(tmp_path):
    sandbox = tmp_path / 'Bridge-React-R2-hello'
    projects = sandbox / 'projects'
    copy = projects / 'copy_demo_abc'
    copy.mkdir(parents=True)
    state = sandbox / 'state'
    state.mkdir()
    service = DesktopService(
        state, [copy], lambda *_: pytest.fail('provider'), '',
        is_fixture=False, sandbox_root=sandbox, chrome_session_id='pin',
    )
    service.catalog.add_extra(str(copy), select=True)
    service.catalog.update_binding(str(copy), kind='disposable_copy', title='demo')
    client = service._default_acp_client_factory()(state / 'auto_transfer_cdp')
    assert Path(client.cwd).resolve() == copy.resolve()
    assert client.prefer_agent_p is True


def test_default_factory_rejects_outside_sandbox(tmp_path):
    sandbox = tmp_path / 'Bridge-React-R2-hello'
    (sandbox / 'projects').mkdir(parents=True)
    (sandbox / 'state').mkdir()
    outside = tmp_path / 'real_project'
    outside.mkdir()
    service = DesktopService(
        sandbox / 'state', [], lambda *_: pytest.fail('provider'), '',
        is_fixture=False, sandbox_root=sandbox, chrome_session_id='pin',
    )
    service.catalog.add_extra(str(outside), select=True)
    service.catalog.update_binding(str(outside), kind='disposable_copy', title='leak')
    client = service._default_acp_client_factory()(sandbox / 'state' / 'auto_transfer_cdp')
    assert Path(client.cwd).name == 'acp_pair_workspace'
    assert client.prefer_agent_p is False


def test_agent_p_deliver_uses_workspace(monkeypatch, tmp_path):
    workspace = tmp_path / 'copy'
    workspace.mkdir()
    calls = {}

    class FakeProvider:
        def __init__(self, ws, **kwargs):
            calls['workspace'] = Path(ws).resolve()
            calls['kwargs'] = kwargs

        def execute(self, text, **kwargs):
            # Real CursorCliProvider would call host_send_gate here; simulate open permit.
            from bridge import host_send_gate
            if host_send_gate.submit_already_open(text):
                host_send_gate.assert_submit_open(text)
            else:
                host_send_gate.assert_granted_submit(text)
            calls['text'] = text
            calls['execute_workspace'] = Path(kwargs.get('workspace') or '').resolve()
            return TurnResult(
                text='created probe', model='auto', outcome='ok',
                raw_events=[dict(type='assistant', message=dict(content=[dict(type='text', text='created probe')])),
                            dict(type='result', subtype='success', is_error=False, result='created probe')],
            )

        def stop(self):
            calls['stopped'] = True

    monkeypatch.setattr(
        'cli_dispatcher.providers.cursor_cli.CursorCliProvider', FakeProvider,
    )

    from bridge import host_send_gate
    from cli_dispatcher.auto_transfer_authorization import AcpPairAuthorization
    import time

    engine = SimpleNamespace(
        grant=dict(
            operation_id='op1', payload='make probe file', gpt_pin='g', cursor_pin=ACP_PIN,
            deadline=time.monotonic() + 60, project=str(workspace.resolve()),
            source_message_id='cmd1', source_chat_pin='g',
        ),
        gpt=SimpleNamespace(target=SimpleNamespace(target_id='gpt-t'), pin='g'),
        cursor=SimpleNamespace(target=SimpleNamespace(target_id='acp-hidden'), pin=ACP_PIN),
        _require=lambda: engine.grant,
    )
    auth = AcpPairAuthorization(engine, dict(
        gpt_pin='g', cursor_pin=ACP_PIN, gpt_target='gpt-t', cursor_target='acp-hidden',
    ))
    # Bypass register_acp_pair_grant caller check for unit test.
    host_send_gate._live_ids.add(id(auth))
    owner = SimpleNamespace(auth=auth, cancel=__import__('threading').Event(), directory=tmp_path,
                            engine=engine)
    endpoint = AcpCursorEndpoint(owner, client_factory=lambda d: SimpleNamespace(
        cwd=workspace, prefer_agent_p=True,
    ))
    endpoint.deliver('make probe file', 'd1')
    assert calls['workspace'] == workspace.resolve()
    assert calls['execute_workspace'] == workspace.resolve()
    assert calls['text'] == 'make probe file'
    assert endpoint.deliveries == ['make probe file']
    assert endpoint.messages[-1].text == 'created probe'
    assert endpoint.messages[-1].pin == ACP_PIN
    assert 'cursor' in auth.consumed
    # Second deliver of same leg must still be blocked (replay protection).
    with pytest.raises(RuntimeError, match='повтор|Не разрешён'):
        endpoint.deliver('make probe file', 'd2')
    host_send_gate.forget_live_grant(auth)


def test_mark_acp_pair_submit_open_rejects_wrong_payload(monkeypatch, tmp_path):
    from bridge import host_send_gate
    from cli_dispatcher.auto_transfer_authorization import AcpPairAuthorization
    import time
    engine = SimpleNamespace(
        grant=dict(operation_id='op2', payload='exact', gpt_pin='g', cursor_pin=ACP_PIN,
                   deadline=time.monotonic() + 60),
        gpt=SimpleNamespace(target=SimpleNamespace(target_id='gpt-t'), pin='g'),
        cursor=SimpleNamespace(target=SimpleNamespace(target_id='acp-hidden'), pin=ACP_PIN),
        _require=lambda: engine.grant,
    )
    auth = AcpPairAuthorization(engine, dict(
        gpt_pin='g', cursor_pin=ACP_PIN, gpt_target='gpt-t', cursor_target='acp-hidden',
    ))
    host_send_gate._live_ids.add(id(auth))
    with host_send_gate.bound_submit(auth, payload='exact'):
        auth.consume('exact', 'acp_pair.py')
        with pytest.raises(host_send_gate.HostSendDenied):
            host_send_gate.mark_acp_pair_submit_open('other')
        host_send_gate.mark_acp_pair_submit_open('exact')
        assert host_send_gate.submit_already_open('exact')
    host_send_gate.forget_live_grant(auth)
