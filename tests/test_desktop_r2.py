"""R2 wiring: disposable sandbox + same ProjectLoopRunner. No live CDP/send."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from cli_dispatcher.desktop_fixture import FixtureProvider
from cli_dispatcher.desktop_r2 import (
    DEFAULT_GOAL,
    HELLO_ALLOWED_PATHS,
    SANDBOX_MARKER,
    assert_in_sandbox,
    create_hello_project,
    ensure_sandbox_root,
    hello_command,
    live_provider_factory,
    load_or_create_hello,
    make_r2_service,
)
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.project_loop import ProjectLoopRunner


def until(predicate, timeout=20):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError('timeout')


@pytest.fixture
def sandbox(tmp_path):
    root = ensure_sandbox_root(tmp_path / 'r2')
    project = load_or_create_hello(root)
    yield root, project


def test_sandbox_marker_and_path_guard(tmp_path):
    foreign = tmp_path / 'real-project'
    foreign.mkdir()
    (foreign / 'x.txt').write_text('nope', encoding='utf-8')
    with pytest.raises(RuntimeError, match='BRIDGE_R2_SANDBOX'):
        ensure_sandbox_root(foreign)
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
        )


def test_live_factory_blocks_escape(sandbox, tmp_path, monkeypatch):
    root, _ = sandbox
    # Do not construct real CDP/CLI — stub provider classes.
    class FakeChrome:
        def __init__(self, *a, **k):
            self.pin = k.get('pin')

        def stop(self):
            pass

    class FakeCursor:
        def __init__(self, *a, **k):
            self.workspace = a[0] if a else k.get('workspace')

        def stop(self):
            pass

    monkeypatch.setattr('cli_dispatcher.desktop_r2.ChromeGptProvider', FakeChrome)
    monkeypatch.setattr('cli_dispatcher.desktop_r2.CursorCliProvider', FakeCursor)
    factory = live_provider_factory(pin='6ad9065a-8d94-83ed-82dd-f713b472d8df', sandbox_root=root)
    inside = load_or_create_hello(root)
    chrome, cursor = factory(inside)
    assert chrome.pin.startswith('6ad9065a')
    assert cursor.workspace == inside.resolve()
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


def test_r2_runner_cycle_stop_and_uncertain(sandbox):
    root, project = sandbox
    providers = []

    def factory(p):
        assert p.resolve() == project.resolve()
        pair = [HelloOfflineProvider(p, 'coordinator'), HelloOfflineProvider(p, 'cursor')]
        providers.extend(pair)
        return pair

    service = DesktopService(
        root / 'state',
        [project],
        factory,
        hello_command(),
        chrome_session_id='pin-r2-offline',
        sandbox_root=root,
        is_fixture=False,
        allowed_paths=HELLO_ALLOWED_PATHS,
    )
    snap = service.get_snapshot()
    assert snap['fixture'] is False
    assert snap['sandbox'] is True
    assert snap['live_send_armed'] is False
    assert snap['chrome_session_id'] == 'pin-r2-offline'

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
    )
    assert restored.get_task(unc['id'])['state'] == 'needs_user'
    restored.prepare_task(restored.get_snapshot()['selected'], 'retry blocked')
    until(lambda: not restored.busy)
    restored.confirm_start(restored.preview_id, 'r2-retry')
    until(lambda: not restored.busy)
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
    service = make_r2_service(root, pin='pin-wired')
    assert service.runner_factory is ProjectLoopRunner
    assert service.is_fixture is False
    assert service.sandbox_root == root.resolve()
    service.close()
