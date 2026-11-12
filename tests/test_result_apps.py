"""Local review boundary: no GPT, Cursor, shell or original execution."""
import time
from pathlib import Path

import pytest

from cli_dispatcher.desktop_service import DesktopService, DesktopApi
from cli_dispatcher.result_launch import ResultApps, app_recipe


@pytest.fixture
def review(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp('ra')
    root = tmp_path / 'sandbox'
    copy = root / 'projects' / 'copy_app'
    copy.mkdir(parents=True)
    original = tmp_path / 'original'
    original.mkdir()
    (original / 'main.py').write_text('original untouched', encoding='utf-8')
    (copy / 'main.py').write_text('import tkinter\nprint("review")\n', encoding='utf-8')
    def forbidden(*a, **kw):
        raise AssertionError('Model provider must never be called')
    service = DesktopService(root / 'state', [copy], forbidden, 'python check.py',
        sandbox_root=root, chrome_session_id='test-pin', is_fixture=False,
        readiness_probe=lambda: dict(status='disarmed', blockers=['live_send_disarmed']))
    service.catalog.update_binding(str(copy), source_origin=str(original), kind='disposable_copy')
    task = service.store.create(project=str(copy), goal='Review app', chrome_session_id='test-pin',
        test_cmd='python check.py', allowed_paths=['main.py'])
    task.state = task.phase = 'complete'
    service.store.update(task)
    yield service, task, copy, original
    service.close()


def test_rpc_launch_exact_task_copy_once_without_send_or_selection_dependency(review, monkeypatch):
    service, task, copy, original = review
    calls = []
    class Process:
        def poll(self): return None
    def spawn(command, **kwargs):
        calls.append((command, kwargs))
        return Process()
    monkeypatch.setattr('cli_dispatcher.result_launch.subprocess.Popen', spawn)
    old = service.store.create(project=str(copy.parent / 'other'), goal='Other',
        chrome_session_id='test-pin', test_cmd='python check.py', allowed_paths=['main.py'])
    service.catalog.set_selected(str(copy.parent / 'other'))
    before = (original / 'main.py').read_bytes()
    journals = {n: (service.store.path.parent / n).read_bytes() for n in ['sessions.json']
                if (service.store.path.parent / n).exists()}
    api = DesktopApi(service)
    status = api.get_task(task.id)['data']['result_app']
    assert status['available'] and status['project'] == str(copy)
    assert api.open_result_app(task.id, status['token'])['ok']
    assert api.open_result_app(task.id, status['token'])['ok']
    assert len(calls) == 1
    command, options = calls[0]
    assert str(copy) in command and str(original) not in command
    assert options['cwd'] == copy and options['shell'] is False
    assert Path(options['env']['USERPROFILE']).is_relative_to(service.result_apps.root)
    assert not service.task_authorization
    assert (original / 'main.py').read_bytes() == before
    for n, data in journals.items(): assert (service.store.path.parent / n).read_bytes() == data


def test_changed_token_and_newer_task_cannot_open_old_result(review, monkeypatch):
    s, t, copy, _ = review
    monkeypatch.setattr('cli_dispatcher.result_launch.subprocess.Popen', lambda *a, **kw: pytest.fail('No spawn'))
    token = s.get_task(t.id)['result_app']['token']
    (copy / 'main.py').write_text('import tkinter\nprint("changed")', encoding='utf-8')
    with pytest.raises(ValueError, match='изменился'): s.open_result_app(t.id, token)
    newer = s.store.create(project=str(copy), goal='Newer', chrome_session_id='test-pin',
        test_cmd='python check.py', allowed_paths=['main.py'])
    newer.state = 'failed'; newer.created_at = '9999-01-01'; s.store.update(newer)
    assert not s.get_task(t.id)['result_app']['available']
    with pytest.raises(ValueError, match='новая задача'): s.open_result_app(t.id, token)


def test_original_outside_sandbox_and_pending_task_rejected(review):
    s, t, copy, original = review
    t.state = 'needs_user'; s.store.update(t)
    assert not s.get_task(t.id)['result_app']['available']
    t.state = 'complete'; t.project = str(original); s.store.update(t)
    with pytest.raises(ValueError): s.open_result_app(t.id, 'anything')
    t.project = str(copy); s.store.update(t)
    s.catalog.update_binding(str(copy), source_origin=str(copy), kind='disposable_copy')
    with pytest.raises(ValueError, match='Оригинал'): s.open_result_app(t.id, 'anything')


def test_prepared_or_busy_blocks_review(review):
    s, t, _, _ = review
    token = s.get_task(t.id)['result_app']['token']
    s.preview = object()
    with pytest.raises(ValueError): s.open_result_app(t.id, token)
    s.preview = None; s.busy = True
    try:
        with pytest.raises(ValueError): s.open_result_app(t.id, token)
    finally: s.busy = False


def test_manifest_tamper_blocks_review(review, monkeypatch):
    s, t, _, _ = review
    s.store.merge_artifact(t.id, {'result_manifest': 'not-current'})
    monkeypatch.setattr('cli_dispatcher.project_versions.workspace_manifest', lambda p: {'main.py': 'changed'})
    with pytest.raises(ValueError, match='изменилась'):
        s.open_result_app(t.id, s.get_task(t.id)['result_app']['token'])


def test_no_arbitrary_commands_singletons_or_ambiguous_entry(tmp_path):
    (tmp_path / 'main.py').write_text('import tkinter\nCreateMutex()\n', encoding='utf-8')
    with pytest.raises(ValueError, match='одного экземпляра'): app_recipe(tmp_path)
    (tmp_path / 'main.py').write_text('import tkinter\n', encoding='utf-8')
    (tmp_path / 'app.py').write_text('import tkinter\n', encoding='utf-8')
    with pytest.raises(ValueError, match='несколько'): app_recipe(tmp_path)
    (tmp_path / 'main.py').unlink(); (tmp_path / 'app.py').unlink()
    (tmp_path / 'launch.cmd').write_text('echo never run', encoding='utf-8')
    with pytest.raises(ValueError): app_recipe(tmp_path)
    (tmp_path / 'package.json').write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='сайт'): app_recipe(tmp_path)


def test_real_local_child_failure_is_reported_with_traceback(review):
    s, t, copy, original = review
    (copy / 'main.py').write_text('import tkinter\nraise RuntimeError("REVIEW_FIXTURE_ERROR")\n', encoding='utf-8')
    token = s.get_task(t.id)['result_app']['token']
    s.open_result_app(t.id, token)
    end = time.monotonic() + 15
    while time.monotonic() < end:
        status = s.get_task(t.id)['result_app']
        if status['status'] == 'error': break
        time.sleep(.05)
    assert status['status'] == 'error'
    assert 'REVIEW_FIXTURE_ERROR' in status['log']
    assert 'REVIEW_FIXTURE_ERROR' in s.export_text('report', t.id)['text']
    assert (original / 'main.py').read_text() == 'original untouched'


def test_overlay_opens_without_full_app_singleton(tmp_path):
    (tmp_path / 'overlay_player.py').write_text('def open_overlay_player(): pass\n', encoding='utf-8')
    (tmp_path / 'Subtitle_App.py').write_text('raise RuntimeError("Never open original shell")', encoding='utf-8')
    assert app_recipe(tmp_path)['kind'] == 'overlay'


def test_real_child_success_and_restart_cannot_duplicate_window(review):
    s, t, copy, original = review
    (copy / 'main.py').write_text('import tkinter, time\nfrom pathlib import Path\n'
        'p=Path("review_count.txt")\np.write_text(p.read_text()+"x" if p.exists() else "x")\n'
        'print("LOCAL_REVIEW_STARTED", flush=True)\ntime.sleep(2)\n', encoding='utf-8')
    state = s.get_task(t.id)['result_app']
    s.open_result_app(t.id, state['token'])
    proc = s.result_apps.running[t.id]['process']
    try:
        end = time.monotonic()+10
        while time.monotonic()<end and 'LOCAL_REVIEW_STARTED' not in s.get_task(t.id)['result_app']['log']:
            time.sleep(.03)
        assert proc.poll() is None
        # A new backend manager has no in-memory handle but the child keeps its lock.
        restarted = ResultApps(s.result_apps.root.parent)
        restarted.start(t.id, copy, restarted.describe(t.id, copy)['token'])
        duplicate = restarted.running[t.id]['process']
        assert duplicate.wait(timeout=10) != 0
        assert 'Копия уже открыта' in restarted.describe(t.id, copy)['log']
        assert (copy / 'review_count.txt').read_text() == 'x'
        assert proc.wait(timeout=10) == 0
        assert s.get_task(t.id)['result_app']['status'] == 'closed'
        assert (original / 'main.py').read_text() == 'original untouched'
    finally:
        if proc.poll() is None:
            proc.terminate(); proc.wait(timeout=10)


def test_symlink_entry_outside_copy_is_blocked(review):
    s, t, copy, original = review
    (copy / 'main.py').unlink()
    try:
        (copy / 'main.py').symlink_to(original / 'main.py')
    except OSError:
        pytest.skip('Symlink privilege unavailable')
    with pytest.raises(ValueError, match='копию'):
        s.open_result_app(t.id, 'anything')
