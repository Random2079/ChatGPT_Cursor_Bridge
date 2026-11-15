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
            calls['text'] = text
            calls['execute_workspace'] = Path(kwargs.get('workspace') or '').resolve()
            return TurnResult(text='created probe', model='auto', outcome='ok')

        def stop(self):
            calls['stopped'] = True

    monkeypatch.setattr(
        'cli_dispatcher.providers.cursor_cli.CursorCliProvider', FakeProvider,
    )
    owner = SimpleNamespace(
        auth=SimpleNamespace(leg=None, consume=lambda *a, **k: None, revoke=lambda: None),
        cancel=__import__('threading').Event(),
        directory=tmp_path,
    )
    class Ctx:
        def __enter__(self):
            return None
        def __exit__(self, *args):
            return False

    monkeypatch.setattr('cli_dispatcher.acp_pair.bound_submit', lambda *a, **k: Ctx())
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
