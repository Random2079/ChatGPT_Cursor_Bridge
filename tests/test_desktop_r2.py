"""R2 wiring: disposable sandbox + same ProjectLoopRunner. No live CDP/send."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from cli_dispatcher.desktop_fixture import FixtureProvider
from cli_dispatcher.desktop_r2 import (
    DEFAULT_GOAL,
    HELLO_ALLOWED_PATHS,
    SANDBOX_MARKER,
    LiveSendGuardProvider,
    assert_in_sandbox,
    clear_readiness_cache,
    create_hello_project,
    default_r2_data_dir,
    ensure_sandbox_root,
    hello_command,
    inspect_legacy_chrome_guard,
    live_provider_factory,
    load_or_create_hello,
    make_r2_service,
    probe_r2_readiness,
)
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.live_send_auth import (
    CONFIRM_PHRASE,
    arm_live_send,
    disarm_live_send,
    is_live_send_armed,
)
from cli_dispatcher.project_loop import ProjectLoopRunner


def until(predicate, timeout=20):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError('timeout')


@pytest.fixture(autouse=True)
def _disarm_after():
    disarm_live_send()
    clear_readiness_cache()
    yield
    disarm_live_send()
    clear_readiness_cache()


@pytest.fixture
def sandbox(tmp_path):
    root = ensure_sandbox_root(tmp_path / 'r2')
    project = load_or_create_hello(root)
    yield root, project


def ready_probe():
    return {
        'status': 'ready',
        'ready': True,
        'live_send_armed': True,
        'blockers': [],
        'backend_ok': True,
    }


def arm_for_test():
    arm_live_send(confirm_phrase=CONFIRM_PHRASE, reason='offline-test')


def test_sandbox_marker_and_path_guard(tmp_path):
    foreign = tmp_path / 'real-project'
    foreign.mkdir()
    (foreign / 'x.txt').write_text('nope', encoding='utf-8')
    with pytest.raises(RuntimeError, match='BRIDGE_R2_SANDBOX'):
        ensure_sandbox_root(foreign)
    named = tmp_path / 'Bridge-React-R2-hello'
    named.mkdir()
    (named / 'README.md').write_text('user', encoding='utf-8')
    with pytest.raises(RuntimeError, match='BRIDGE_R2_SANDBOX'):
        ensure_sandbox_root(named)
    residue = tmp_path / 'nested' / 'Bridge-React-R2-hello'
    (residue / 'state').mkdir(parents=True)
    (residue / 'state' / 'desktop.lock').write_bytes(b'0')
    restored = ensure_sandbox_root(residue)
    assert (restored / SANDBOX_MARKER).is_file()
    assert (restored / 'state' / 'desktop.lock').read_bytes() == b'0'
    root = ensure_sandbox_root(tmp_path / 'ok')
    assert (root / SANDBOX_MARKER).is_file()
    hello = create_hello_project(root)
    assert_in_sandbox(hello, root)
    with pytest.raises(ValueError, match='вне disposable sandbox'):
        assert_in_sandbox(foreign, root)


def test_service_rejects_project_outside_sandbox(sandbox, tmp_path):
    root, project = sandbox
    outside = tmp_path / 'escape'
    outside.mkdir()
    with pytest.raises(ValueError, match='вне disposable sandbox'):
        DesktopService(
            root / 'state-bad',
            [outside],
            lambda p: (FixtureProvider(p, 'coordinator', 0.01), FixtureProvider(p, 'cursor', 0.01)),
            hello_command(),
            chrome_session_id='pin-test',
            sandbox_root=root,
            is_fixture=False,
            allowed_paths=HELLO_ALLOWED_PATHS,
            readiness_probe=ready_probe,
        )


def test_live_factory_blocks_escape(sandbox, tmp_path, monkeypatch):
    root, _ = sandbox
    arm_for_test()

    class FakeChrome:
        def __init__(self, *a, **k):
            self.pin = k.get('pin')

        def stop(self):
            pass

        def send(self, *a, **k):
            return 'sent'

        def execute(self, *a, **k):
            return 'exec'

    class FakeCursor:
        def __init__(self, *a, **k):
            self.workspace = a[0] if a else k.get('workspace')

        def stop(self):
            pass

        def send(self, *a, **k):
            return 'sent'

        def execute(self, *a, **k):
            return 'exec'

    monkeypatch.setattr('cli_dispatcher.desktop_r2.ChromeGptProvider', FakeChrome)
    monkeypatch.setattr('cli_dispatcher.desktop_r2.CursorCliProvider', FakeCursor)
    monkeypatch.setattr(
        'cli_dispatcher.desktop_r2.probe_r2_readiness',
        lambda **kw: ready_probe(),
    )
    factory = live_provider_factory(pin='6ad9065a-8d94-83ed-82dd-f713b472d8df', sandbox_root=root)
    inside = load_or_create_hello(root)
    chrome, cursor = factory(inside)
    assert isinstance(chrome, LiveSendGuardProvider)
    assert chrome.provider.pin.startswith('6ad9065a')
    assert cursor.provider.workspace == inside.resolve()
    outside = tmp_path / 'nope'
    outside.mkdir()
    with pytest.raises(ValueError, match='вне disposable sandbox'):
        factory(outside)


class HelloOfflineProvider:
    """Fixture-like agents that only touch hello_dispatcher.txt (R2 scope)."""

    def __init__(self, project: Path, role: str, delay=0.02, fault=''):
        self.project = project.resolve()
        self.role = role
        self.delay = delay
        self.fault = fault
        self.reply_timeout = 600
        self.cancel = threading.Event()
        self.calls = 0

    def stop(self):
        self.cancel.set()

    def send(self, prompt, session_id=None, should_stop=None, on_event=None, **kwargs):
        import json
        from cli_dispatcher.providers.base import TurnResult

        self.calls += 1
        end = time.monotonic() + self.delay
        while time.monotonic() < end:
            if self.cancel.wait(0.02) or (should_stop and should_stop()):
                return TurnResult('', stopped=True, outcome='stopped')
        if self.fault == 'uncertain':
            return TurnResult('', error='R2 offline SEND_UNCERTAIN — no retry', outcome='uncertain')
        if self.role == 'coordinator':
            action = 'execute' if self.calls == 1 else 'complete'
            text = json.dumps(
                dict(
                    action=action,
                    instruction='Create hello_dispatcher.txt with GPT_CURSOR_BRIDGE_OK',
                    reason='R2 offline hello',
                ),
                ensure_ascii=False,
            )
            return TurnResult(text, session_id=session_id)
        target = self.project / 'hello_dispatcher.txt'
        if target.exists() and (target.is_symlink() or target.resolve().parent != self.project):
            raise ValueError('hello scope mismatch')
        target.write_bytes(b'GPT_CURSOR_BRIDGE_OK')
        return TurnResult('Wrote hello_dispatcher.txt', session_id='r2-cursor')

    def execute(self, prompt, **kwargs):
        return self.send(prompt, **kwargs)


def _r2_service(root, project, factory, **extra):
    return DesktopService(
        root / 'state',
        [project],
        factory,
        hello_command(),
        chrome_session_id='pin-r2-offline',
        sandbox_root=root,
        is_fixture=False,
        allowed_paths=HELLO_ALLOWED_PATHS,
        readiness_probe=ready_probe,
        default_goal=DEFAULT_GOAL,
        **extra,
    )


def test_default_disarmed_refuses_confirm_before_providers(sandbox):
    root, project = sandbox
    factory_calls = []
    runner_calls = []

    def factory(p):
        factory_calls.append(p)
        return (
            HelloOfflineProvider(p, 'coordinator'),
            HelloOfflineProvider(p, 'cursor'),
        )

    class CountingRunner(ProjectLoopRunner):
        def __init__(self, *a, **k):
            runner_calls.append(1)
            super().__init__(*a, **k)

    service = _r2_service(root, project, factory)
    service.runner_factory = CountingRunner
    snap = service.get_snapshot()
    assert snap['fixture'] is False
    assert snap['mode'] == 'real'
    assert snap['live_send_armed'] is False
    assert snap['readiness'] == 'disarmed'
    assert is_live_send_armed() is False

    service.prepare_task(snap['selected'], DEFAULT_GOAL)
    until(lambda: not service.busy)
    pid = service.preview_id
    with pytest.raises(RuntimeError, match='DISARMED'):
        service.confirm_start(pid, 'disarmed-block')
    assert factory_calls == []
    assert runner_calls == []
    assert service.preview_id == pid  # preview kept — confirm refused early
    service.close()


def test_direct_provider_factory_bypass_disarmed(sandbox, monkeypatch):
    root, _ = sandbox

    class FakeChrome:
        def __init__(self, *a, **k):
            self.calls = 0

        def send(self, *a, **k):
            self.calls += 1
            return 'nope'

        def execute(self, *a, **k):
            self.calls += 1
            return 'nope'

        def stop(self):
            pass

    class FakeCursor(FakeChrome):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.workspace = a[0] if a else None

    monkeypatch.setattr('cli_dispatcher.desktop_r2.ChromeGptProvider', FakeChrome)
    monkeypatch.setattr('cli_dispatcher.desktop_r2.CursorCliProvider', FakeCursor)
    monkeypatch.setattr(
        'cli_dispatcher.desktop_r2.probe_r2_readiness',
        lambda **kw: ready_probe(),
    )
    factory = live_provider_factory(pin='pin-x', sandbox_root=root)
    inside = load_or_create_hello(root)
    with pytest.raises(RuntimeError, match='DISARMED'):
        factory(inside)

    arm_for_test()
    chrome, cursor = factory(inside)
    disarm_live_send()
    with pytest.raises(RuntimeError, match='DISARMED'):
        chrome.send('hi', session_id='pin-x')
    with pytest.raises(RuntimeError, match='DISARMED'):
        cursor.execute('hi')
    assert chrome.provider.calls == 0
    assert cursor.provider.calls == 0


def test_readiness_legacy_uncertain_fail_closed(tmp_path, monkeypatch):
    pin = 'pin-legacy'
    sessions = tmp_path / 'sessions.json'
    sessions.write_text(
        json.dumps({'chrome_operations': {pin: {'state': 'uncertain', 'blocked': ['x'], 'digest': 'x'}}}),
        encoding='utf-8',
    )
    arm_for_test()
    monkeypatch.setattr('cli_dispatcher.desktop_r2._cdp_ro_probe', lambda port: {
        'cdp_ok': True, 'listening': True, 'open_pins': [pin], 'titles': {pin: 't'},
    })
    monkeypatch.setattr('cli_dispatcher.desktop_r2.cursor_agent_available', lambda: True)
    monkeypatch.setattr('cli_dispatcher.desktop_r2._probe_chat_readonly', lambda *a: {'ok': True, 'blockers': []})
    clear_readiness_cache()
    snap = probe_r2_readiness(pin=pin, port=9222, use_cache=False, sessions_path=sessions)
    assert snap['status'] == 'blocked'
    assert 'legacy_sessions_blocked' in snap['blockers']
    assert snap['ready'] is False

    bad = tmp_path / 'bad.json'
    bad.write_text('[]', encoding='utf-8')
    g = inspect_legacy_chrome_guard(pin, sessions_path=bad)
    assert g['ok'] is False and g['blocked'] is True


def test_confirm_refuses_when_not_ready_even_if_armed(sandbox):
    root, project = sandbox
    arm_for_test()
    factory_calls = []

    def factory(p):
        factory_calls.append(1)
        return HelloOfflineProvider(p, 'coordinator'), HelloOfflineProvider(p, 'cursor')

    service = DesktopService(
        root / 'state-nr',
        [project],
        factory,
        hello_command(),
        chrome_session_id='pin-r2-offline',
        sandbox_root=root,
        is_fixture=False,
        allowed_paths=HELLO_ALLOWED_PATHS,
        readiness_probe=lambda: {
            'status': 'not_ready',
            'ready': False,
            'blockers': ['cdp_down'],
            'live_send_armed': True,
        },
    )
    service.prepare_task(service.get_snapshot()['selected'], DEFAULT_GOAL)
    until(lambda: not service.busy)
    with pytest.raises(RuntimeError, match='not_ready|cdp_down|отказ'):
        service.confirm_start(service.preview_id, 'not-ready')
    assert factory_calls == []
    service.close()


def test_r2_runner_cycle_stop_and_uncertain(sandbox):
    root, project = sandbox
    providers = []
    arm_for_test()

    def factory(p):
        assert p.resolve() == project.resolve()
        pair = [HelloOfflineProvider(p, 'coordinator'), HelloOfflineProvider(p, 'cursor')]
        providers.extend(pair)
        return pair

    service = _r2_service(root, project, factory)
    snap = service.get_snapshot()
    assert snap['fixture'] is False
    assert snap['sandbox'] is True
    assert snap['live_send_armed'] is True
    assert snap['readiness'] == 'ready'
    assert snap['chrome_session_id'] == 'pin-r2-offline'
    assert snap['default_goal'] == DEFAULT_GOAL

    # Stop in confirm→run gap must survive (same runner).
    entered = threading.Event()
    gate = threading.Event()
    real_factory = service.factory

    def delayed(p):
        entered.set()
        gate.wait(5)
        return real_factory(p)

    service.factory = delayed
    service.prepare_task(snap['selected'], DEFAULT_GOAL)
    until(lambda: not service.busy)
    pid = service.preview_id
    service.confirm_start(pid, 'r2-stop')
    assert entered.wait(10)
    service.stop_task(service.operation)
    gate.set()
    until(lambda: not service.busy)
    assert not any(x.calls for x in providers)
    assert 'complete' not in (service.message or '')

    # Fresh consent + full cycle through EXISTING ProjectLoopRunner.
    providers.clear()
    service.factory = factory
    service.prepare_task(service.get_snapshot()['selected'], DEFAULT_GOAL)
    until(lambda: not service.busy)
    assert service.preview is not None
    assert list(service.preview.allowed_paths) == HELLO_ALLOWED_PATHS
    service.confirm_start(service.preview_id, 'r2-ok')
    until(lambda: not service.busy)
    task = service.get_task(service.current_task)
    assert task['state'] == 'complete', task
    assert (project / 'hello_dispatcher.txt').read_bytes() == b'GPT_CURSOR_BRIDGE_OK'
    assert [p.calls for p in providers] == [2, 1]

    # Uncertain: no auto-retry of payload after restart.
    providers.clear()
    service.factory = lambda p: (
        HelloOfflineProvider(p, 'coordinator', fault='uncertain'),
        HelloOfflineProvider(p, 'cursor'),
    )
    service.prepare_task(service.get_snapshot()['selected'], 'uncertain probe')
    until(lambda: not service.busy)
    service.confirm_start(service.preview_id, 'r2-unc')
    until(lambda: not service.busy)
    unc = service.get_task(service.current_task)
    assert unc['state'] == 'needs_user'
    pin = unc['chrome_session_id']
    assert service.sessions._data['chrome_operations'][pin]['state'] == 'uncertain'
    data = service.store.path.parent
    service.close()

    arm_for_test()
    restored = DesktopService(
        data,
        [project],
        lambda p: (
            HelloOfflineProvider(p, 'coordinator'),
            HelloOfflineProvider(p, 'cursor'),
        ),
        hello_command(),
        chrome_session_id='pin-r2-offline',
        sandbox_root=root,
        is_fixture=False,
        allowed_paths=HELLO_ALLOWED_PATHS,
        readiness_probe=ready_probe,
    )
    assert restored.get_task(unc['id'])['state'] == 'needs_user'
    restored.prepare_task(restored.get_snapshot()['selected'], 'retry blocked')
    until(lambda: not restored.busy)
    with pytest.raises(RuntimeError, match='r2_sessions_blocked'):
        restored.confirm_start(restored.preview_id, 'r2-retry')
    assert not restored.busy
    assert any(r.state == 'needs_user' for r in restored.store.list())
    assert restored.sessions._data['chrome_operations'][pin]['state'] == 'uncertain'
    restored.close()


def test_make_r2_service_uses_same_runner_class(sandbox, monkeypatch):
    root, _ = sandbox
    monkeypatch.setattr(
        'cli_dispatcher.desktop_r2.live_provider_factory',
        lambda **kw: (lambda p: (
            FixtureProvider(p, 'coordinator', 0.01),
            FixtureProvider(p, 'cursor', 0.01),
        )),
    )
    service = make_r2_service(
        root,
        pin='pin-wired',
        readiness_probe=ready_probe,
    )
    assert service.runner_factory is ProjectLoopRunner
    assert service.is_fixture is False
    assert service.sandbox_root == root.resolve()
    assert service.get_snapshot()['readiness'] == 'disarmed'
    service.close()


def test_default_data_dir_shared_with_preflight():
    assert default_r2_data_dir().name == 'Bridge-React-R2-hello'


def test_fixture_mode_still_runs_without_arm(tmp_path):
    """R1 fixture path must not require live_send arm."""
    from cli_dispatcher.desktop_fixture import create_fixture, fixture_command

    project = create_fixture(tmp_path / 'projects')
    providers = []

    def factory(p):
        pair = [FixtureProvider(p, 'coordinator', 0.02), FixtureProvider(p, 'cursor', 0.02)]
        providers.extend(pair)
        return pair

    service = DesktopService(tmp_path / 'state', [project], factory, fixture_command())
    assert service.get_snapshot()['readiness'] == 'fixture'
    assert service.get_snapshot()['live_send_armed'] is False
    service.prepare_task(service.get_snapshot()['selected'], 'fixture goal')
    until(lambda: not service.busy)
    service.confirm_start(service.preview_id, 'fix-ok')
    until(lambda: not service.busy)
    assert service.get_task(service.current_task)['state'] == 'complete'
    assert [p.calls for p in providers] == [2, 1]
    service.close()


def test_original_legacy_payload_stays_blocked_after_manual_check(sandbox, tmp_path, monkeypatch):
    import hashlib
    root, project = sandbox
    payload = 'offline-regression-payload'
    legacy = tmp_path / 'legacy.json'
    legacy.write_text(json.dumps({'chrome_operations': {'test-pin': {
        'state': 'manually_checked', 'blocked': [hashlib.sha256(payload.encode()).hexdigest()]}}}))
    before = legacy.read_bytes()
    arm_for_test()
    monkeypatch.setattr('cli_dispatcher.desktop_r2.probe_r2_readiness', lambda **kw: ready_probe())
    provider = HelloOfflineProvider(project, 'coordinator')
    guarded = LiveSendGuardProvider(provider, readiness_check=ready_probe, pin='test-pin', sessions_path=legacy)
    with pytest.raises(RuntimeError, match='original payload'):
        guarded.send(payload)
    assert provider.calls == 0 and legacy.read_bytes() == before


def test_bypassed_service_runner_cannot_send_after_disarm(sandbox):
    from cli_dispatcher.project_context import prepare_project
    from cli_dispatcher.project_loop_store import ProjectLoopStore
    root, project = sandbox
    raw = [HelloOfflineProvider(project, 'coordinator'), HelloOfflineProvider(project, 'cursor')]
    pair = [LiveSendGuardProvider(p, readiness_check=ready_probe) for p in raw]
    preview = prepare_project(project, DEFAULT_GOAL, 'offline-pin', hello_command(), HELLO_ALLOWED_PATHS)
    disarm_live_send()
    result = ProjectLoopRunner(ProjectLoopStore(root / 'bypass.json'), *pair).run(preview, approved=True)
    assert result.state == 'needs_user'
    assert [p.calls for p in raw] == [0, 0]
    assert not (project / 'hello_dispatcher.txt').exists()


def test_live_arm_does_not_survive_new_process():
    import subprocess
    import sys
    arm_for_test()
    result = subprocess.run([sys.executable, '-c',
        'from cli_dispatcher.live_send_auth import is_live_send_armed; print(is_live_send_armed())'],
        capture_output=True, text=True, check=True)
    assert result.stdout.strip() == 'False'


def test_confirm_uses_fresh_guard_even_when_snapshot_ready(sandbox):
    root, project = sandbox
    arm_for_test()
    calls = []
    service = DesktopService(root / 'fresh-state', [project], lambda p: calls.append(p), hello_command(),
        chrome_session_id='test-pin', sandbox_root=root, is_fixture=False,
        allowed_paths=HELLO_ALLOWED_PATHS, readiness_probe=ready_probe,
        readiness_guard=lambda: {'status': 'not_ready', 'ready': False, 'blockers': ['cdp_down']})
    assert service.get_snapshot()['readiness'] == 'ready'
    service.prepare_task(service.get_snapshot()['selected'], DEFAULT_GOAL)
    until(lambda: not service.busy)
    with pytest.raises(RuntimeError, match='cdp_down'):
        service.confirm_start(service.preview_id, 'fresh-check')
    assert calls == []
    service.close()


@pytest.mark.parametrize('draft,composer,href,login,expected', [
    ('', True, 'https://chatgpt.com/c/offline-pin', False, None),
    ('my draft', True, 'https://chatgpt.com/c/offline-pin', False, 'composer_not_empty'),
    ('', False, 'https://chatgpt.com/c/offline-pin', False, 'draft_unreadable'),
    (None, True, 'https://chatgpt.com/c/offline-pin', False, 'draft_unreadable'),
    ('', True, 'https://chatgpt.com/uc/guest', True, 'chat_not_authorized_or_ready'),
    ('', True, 'https://chatgpt.com/c/other', False, 'chat_not_authorized_or_ready'),
])
def test_chat_probe_blocks_draft_or_unreadable_state(monkeypatch, draft, composer, href, login, expected):
    from cli_dispatcher.desktop_r2 import _probe_chat_readonly
    commands = []
    monkeypatch.setattr('bridge.cdp.client.list_targets', lambda port: [{
        'type': 'page', 'url': 'https://chatgpt.com/c/offline-pin', 'webSocketDebuggerUrl': 'fake'}])
    class ReadOnlyCdp:
        def __init__(self, *a, **k): pass
        def call(self, method, params=None, **kwargs):
            assert method == 'Emulation.setFocusEmulationEnabled'
            return {}
        def evaluate(self, expression, **kw):
            commands.append(expression)
            return dict(href=href, conversationId='offline-pin', isConversation='/c/' in href,
                        hasComposer=composer, draft=draft, loginVisible=login, streaming=False, body='')
        def close(self): pass
    monkeypatch.setattr('bridge.cdp.client.SyncCdp', ReadOnlyCdp)
    result = _probe_chat_readonly('offline-pin', 9222)
    assert result['ok'] is (expected is None)
    assert (expected in result['blockers']) if expected else result['blockers'] == []
    assert commands and not any(x in commands[0] for x in ('insertText(', '.click(', '.focus(', 'execCommand('))
    assert 'draft' not in result  # never return contents


def test_preflight_draft_is_nogo_without_real_providers(tmp_path, monkeypatch, capsys):
    import sys
    from types import SimpleNamespace
    import tools.r2_preflight_ro as tool
    monkeypatch.setattr(sys, 'argv', ['preflight', '--data-dir', str(tmp_path)])
    monkeypatch.setattr(tool, 'ensure_sandbox_root', lambda p: p)
    monkeypatch.setattr(tool, 'load_or_create_hello', lambda p: p)
    monkeypatch.setattr(tool, 'cursor_agent_available', lambda: True)
    monkeypatch.setattr(tool, 'find_agent_cmd', lambda: ['offline'])
    monkeypatch.setattr(tool, 'inspect_legacy_chrome_guard', lambda p: {'ok': True})
    monkeypatch.setattr(tool, 'prepare_project', lambda *a: SimpleNamespace(
        error=None, secrets_detected=False, omissions=[], payload='safe', allowed_paths=HELLO_ALLOWED_PATHS, content_hash='hash'))
    monkeypatch.setattr(tool, 'probe_r2_readiness', lambda **kw: dict(
        status='disarmed', cdp={'cdp_ok': True}, pin_open=True,
        chat={'draft_chars': 4}, blockers=['live_send_disarmed','composer_not_empty'],
        infra_blockers=['composer_not_empty']))
    assert tool.main() == 2
    result = json.loads(capsys.readouterr().out)
    assert result['go'] is False and result['live_send_armed'] is False
    assert 'composer_not_empty' in result['blockers']


def test_readiness_blocks_real_draft_before_factory(tmp_path, monkeypatch):
    arm_for_test()  # isolated offline process only, CDP/provider calls are all replaced
    monkeypatch.setattr('cli_dispatcher.desktop_r2._cdp_ro_probe', lambda port: {
        'cdp_ok': True, 'open_pins': ['offline-pin']})
    monkeypatch.setattr('cli_dispatcher.desktop_r2._probe_chat_readonly', lambda *a: {
        'ok': False, 'draft_chars': 3, 'blockers': ['composer_not_empty']})
    monkeypatch.setattr('cli_dispatcher.desktop_r2.cursor_agent_available', lambda: True)
    snap = probe_r2_readiness(pin='offline-pin', use_cache=False, sessions_path=tmp_path/'absent.json')
    assert snap['ready'] is False and snap['status'] == 'not_ready'
    assert 'composer_not_empty' in snap['infra_blockers']
