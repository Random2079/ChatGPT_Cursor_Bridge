"""Native WebView2 -> production RPC -> disposable local Tk app; no agents/CDP.

The completed task is seeded, not a claim of a new model E2E. Only our own test
windows are opened/closed. No desktop capture or personal application control.
"""
import hashlib
import json
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.live_send_auth import disarm_live_send, is_live_send_armed
from desktop_fixture_main import launch
import webview

OUT = ROOT / 'work' / ('result-app-smoke-' + uuid.uuid4().hex[:8])
project = OUT / 'projects' / 'copy_app'
original = OUT / 'original'
project.mkdir(parents=True); original.mkdir()
script = '''import tkinter as tk
from pathlib import Path
app=tk.Tk()
app.title('Bridge — disposable application review')
tk.Label(app,text='Review copy opened through Bridge').pack(padx=24,pady=24)
app.after(150,lambda:Path('window_ready.txt').write_text('LOCAL_GUI_READY'))
app.after(1800,app.destroy)
app.mainloop()
'''
for p in (project, original):
    (p / 'main.py').write_text(script, encoding='utf-8')
before = hashlib.sha256((original / 'main.py').read_bytes()).hexdigest()
def forbidden(*a, **kw):
    raise AssertionError('No model calls in local review smoke')
disarm_live_send()
s = DesktopService(OUT / 'state', [project], forbidden, 'python check.py',
    sandbox_root=OUT, chrome_session_id='offline-review-pin', is_fixture=False,
    readiness_probe=lambda: dict(status='disarmed', ready=False, blockers=['live_send_disarmed']))
s.user_projects_only = True
t = s.store.create(project=str(project), goal='Local application review smoke',
    chrome_session_id='offline-review-pin', test_cmd='python check.py', allowed_paths=['main.py'])
t.state = t.phase = 'complete'; s.store.update(t)
s.current_task = t.id
s.catalog.update_binding(str(project), source_origin=str(original), kind='disposable_copy', last_task_id=t.id)
report = dict(task_seeded=True, live_sends=0, passed=False)
create = webview.create_window
def without_focus(*a, **kw):
    kw['focus'] = False
    return create(*a, **kw)
webview.create_window = without_focus

def wait(check, seconds=25):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value: return value
        time.sleep(.1)
    raise AssertionError('Local UI smoke timed out')

def test(window):
    try:
        query = "[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='Открыть результат')"
        wait(lambda: window.evaluate_js(f'!!({query}) && !({query}).disabled'))
        report['no_auto_launch'] = not s.result_apps.running
        window.evaluate_js(f'({query}).click()')
        wait(lambda: (project / 'window_ready.txt').is_file())
        proc = s.result_apps.running[t.id]['process']
        assert proc.wait(timeout=15) == 0
        assert len(s.result_apps.running) == 1
        assert (project / 'window_ready.txt').read_text() == 'LOCAL_GUI_READY'
        assert hashlib.sha256((original / 'main.py').read_bytes()).hexdigest() == before
        assert list(original.iterdir()) == [original / 'main.py']
        assert not is_live_send_armed() and s.task_authorization is None
        wait(lambda: window.evaluate_js("document.body.innerText.includes('Приложение закрыто. Можно открыть снова.')"))
        report.update(passed=True, native_react_rpc=True, local_gui_callback=True,
            original_unchanged=True, disarmed=True, close_status_visible=True)
    except Exception as exc:
        report['error'] = repr(exc)
    finally:
        for run in s.result_apps.running.values():
            if run['process'].poll() is None:
                run['process'].terminate(); run['process'].wait(timeout=10)
        (OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'report': str(OUT / 'report.json'), **report}, ensure_ascii=False), flush=True)
        window.destroy()

launch(s, OUT, ready_callback=test, title='Bridge — local result review smoke')
raise SystemExit(0 if report['passed'] else 1)
