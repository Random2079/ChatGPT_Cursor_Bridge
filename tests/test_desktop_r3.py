"""R3: disposable copies of local projects via existing DesktopService. No Live Send."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

from cli_dispatcher.desktop_fixture import FixtureProvider
from cli_dispatcher.desktop_r2 import ensure_sandbox_root, hello_command
from cli_dispatcher.desktop_r3 import (
    R3_KIND_COPY,
    materialize_disposable_copy,
    make_r3_service,
    reject_dangerous_source,
)
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.live_send_auth import disarm_live_send


def until(predicate, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError('timeout')


@pytest.fixture(autouse=True)
def _disarm():
    disarm_live_send()
    yield
    disarm_live_send()


def _make_source(tmp: Path) -> Path:
    src = tmp / 'user_sample'
    src.mkdir(parents=True)
    (src / 'README.md').write_text('# sample\n', encoding='utf-8')
    (src / 'app.py').write_text('VALUE = 1\n', encoding='utf-8')
    (src / 'check_ok.py').write_text('raise SystemExit(0)\n', encoding='utf-8')
    subprocess.run(['git', 'init'], cwd=src, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.email', 't@example.com'], cwd=src, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 't'], cwd=src, check=True, capture_output=True)
    subprocess.run(['git', 'add', '-A'], cwd=src, check=True, capture_output=True)
    subprocess.run(['git', 'commit', '-m', 'init'], cwd=src, check=True, capture_output=True)
    return src


def test_materialize_does_not_touch_original(tmp_path):
    src = _make_source(tmp_path / 'origin')
    before = {p.name: p.read_bytes() for p in src.iterdir() if p.is_file()}
    root = ensure_sandbox_root(tmp_path / 'sandbox')
    copy = materialize_disposable_copy(src, root)
    assert copy.is_relative_to(root)
    assert copy.resolve() != src.resolve()
    (copy / 'README.md').write_text('# mutated copy\n', encoding='utf-8')
    after = {p.name: p.read_bytes() for p in src.iterdir() if p.is_file()}
    assert before == after


def test_reject_home_root(tmp_path):
    with pytest.raises(ValueError):
        reject_dangerous_source(Path.home())


def test_add_local_project_prepare_preview_and_stop(tmp_path):
    src = _make_source(tmp_path / 'origin')
    root = ensure_sandbox_root(tmp_path / 'r3')
    providers = []

    def factory(p):
        pair = [FixtureProvider(p, 'coordinator', 0.01), FixtureProvider(p, 'cursor', 0.01)]
        providers.extend(pair)
        return pair

    # Build service like R3 but with offline factory (still real-mode sandbox flags).
    from cli_dispatcher.desktop_r2 import load_or_create_hello

    hello = load_or_create_hello(root)
    service = DesktopService(
        root / 'state',
        [hello],
        factory,
        hello_command(),
        chrome_session_id='pin-r3-offline',
        sandbox_root=root,
        is_fixture=False,
        allowed_paths=['hello_dispatcher.txt'],
        readiness_probe=lambda: {
            'status': 'disarmed', 'ready': False, 'live_send_armed': False,
            'blockers': ['live_send_disarmed'], 'cursor_available': True,
            'chat': {'authorized': False}, 'cdp': {'cdp_ok': False}, 'pin_open': False,
        },
        default_goal='R3 offline prepare only',
    )
    snap = service.get_snapshot()
    assert snap['can_add_projects'] is True
    assert snap['gpt_status'] in ('disconnected', 'cdp_ok_pin_pending')
    assert snap['cursor_status'] in ('available', 'working', 'needs_attention', 'missing')
    assert any(p['name'].startswith('hello_') for p in snap['projects'])

    service.add_local_project(str(src))
    until(lambda: not service.busy)
    snap = service.get_snapshot()
    copies = [p for p in snap['projects'] if p.get('kind') == R3_KIND_COPY]
    assert len(copies) == 1
    assert copies[0]['source_origin'] == str(src.resolve())
    assert copies[0]['test_cmd']
    assert copies[0]['allowed_paths']
    assert snap['selected'] == copies[0]['id']
    # Original untouched
    assert (src / 'README.md').read_text(encoding='utf-8') == '# sample\n'

    service.prepare_task(copies[0]['id'], 'Describe README only; no send')
    until(lambda: not service.busy)
    assert service.preview is not None
    assert service.preview.project == copies[0]['path']
    assert service.preview.allowed_paths
    assert not providers  # prepare never constructs providers

    # Stop while still on preview clears consent; confirm remains blocked while DISARMED.
    service.stop_task(service.operation)
    assert service.preview is None
    with pytest.raises(ValueError):
        service.confirm_start('missing', 'x')
    service.close()


def test_make_r3_keeps_hello(tmp_path):
    service = make_r3_service(tmp_path / 'r3b', pin='pin-r3')
    snap = service.get_snapshot()
    assert snap['sandbox'] is True
    assert snap['fixture'] is False
    assert snap['live_send_armed'] is False
    assert any(p['name'].startswith('hello_') for p in snap['projects'])
    service.close()


def test_added_copy_and_draft_survive_restart(tmp_path):
    src = _make_source(tmp_path / 'origin')
    root = ensure_sandbox_root(tmp_path / 'r3-restart')
    service = make_r3_service(root, pin='pin-r3-restart')
    service.add_local_project(str(src))
    until(lambda: not service.busy)
    snap = service.get_snapshot()
    copies = [p for p in snap['projects'] if p.get('kind') == R3_KIND_COPY]
    assert len(copies) == 1
    copy_path = copies[0]['path']
    service.add_task(copies[0]['id'], 'R3 restart history draft')
    service.close()

    again = make_r3_service(root, pin='pin-r3-restart')
    snap2 = again.get_snapshot()
    assert any(p['path'] == copy_path for p in snap2['projects'])
    assert snap2['selected'] == copies[0]['id']
    assert 'hello' not in (snap2.get('default_goal') or '').lower()
    assert any(t.get('state') == 'draft' and 'restart history' in (t.get('goal') or '') for t in snap2['tasks'])
    again.close()
    assert (src / 'README.md').read_text(encoding='utf-8') == '# sample\n'


def test_restart_with_cleaned_legacy_hello_preserves_projects_and_history(tmp_path):
    root = tmp_path / 'cleaned-hello'
    service = make_r3_service(root, pin='offline-pin')
    hello = next(p for p in service.projects.values() if p.name.startswith('hello_'))
    src = _make_source(tmp_path / 'original')
    service.add_local_project(str(src))
    until(lambda: not service.busy)
    copy = next(p for p in service.get_snapshot()['projects'] if p.get('kind') == R3_KIND_COPY)
    service.add_task(copy['id'], 'Preserve this draft')
    service.close()
    (hello / 'check_result.py').unlink()
    (hello / 'README.md').unlink()
    index_before = (root / 'projects.json').read_bytes()

    again = make_r3_service(root, pin='offline-pin')
    try:
        snap = again.get_snapshot()
        assert snap['live_send_armed'] is False
        assert snap['selected'] == copy['id']
        assert any(t.get('goal') == 'Preserve this draft' for t in snap['tasks'])
        assert (root / 'projects.json').read_bytes() == index_before
        assert not (hello / 'check_result.py').exists()
        assert not (hello / 'README.md').exists()
        from cli_dispatcher.desktop_r2 import load_or_create_hello
        with pytest.raises(ValueError, match='incomplete'):
            load_or_create_hello(root)
    finally:
        again.close()
