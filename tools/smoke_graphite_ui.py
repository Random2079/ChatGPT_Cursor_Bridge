"""Native React/WebView2 smoke for the Graphite UI, OFFLINE transports only.

Real WebView2 window + production DesktopService/guards in a fresh disposable sandbox.
Fake GPT returns a plan that needs approval; fake Cursor must never be reached.
No Chrome, Cursor CLI, process ARM or network. Saves window screenshots via PrintWindow.
"""
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cli_dispatcher.desktop_r2 import ensure_sandbox_root, LiveSendGuardProvider
from cli_dispatcher.desktop_r3 import make_r3_service
from cli_dispatcher.live_send_auth import disarm_live_send, is_live_send_armed
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.task_authorization import scoped_readiness
from desktop_fixture_main import launch
import webview

TITLE = 'Bridge — graphite UI smoke (offline)'
OUT = ROOT / 'work' / ('graphite-ui-' + uuid.uuid4().hex[:8])
OUT.mkdir(parents=True)
sandbox = ensure_sandbox_root(OUT / 'sandbox')


def make_project(name, files):
    p = OUT / 'originals' / name
    p.mkdir(parents=True)
    for rel, text in files.items():
        (p / rel).parent.mkdir(parents=True, exist_ok=True)
        (p / rel).write_text(text, encoding='utf-8')
    for args in [('init',), ('add', '.'), ('-c', 'user.name=Fixture', '-c', 'user.email=t@localhost', 'commit', '-m', 'baseline')]:
        subprocess.run(['git', *args], cwd=p, check=True, capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return p


news = make_project('Portfolio_News', {'README.md': '# Portfolio News digest\n', 'digest/filters.py': 'def by_ticker(items, t):\n    return items\n',
                                      'check_ok.py': "print('OK')\n", 'AGENTS.md': 'Preserve existing behaviour. Run local checks.'})
yt = make_project('YouTube_Translator', {'README.md': '# YouTube Translator\n', 'subs.py': 'def merge(a, b):\n    return a + b\n', 'check_ok.py': "print('OK')\n"})
originals = {p: {f.relative_to(p).as_posix(): f.read_bytes() for f in p.rglob('*') if f.is_file() and '.git' not in f.parts} for p in (news, yt)}
report = {'transport': 'OFFLINE fake GPT/Cursor; real WebView2 + Python service', 'checks': {}, 'screens': []}
selected_path = {'p': None}


def evidence():
    return dict(status='disarmed', ready=False, live_send_armed=False, blockers=['live_send_disarmed'], backend_ok=True,
                cdp={'cdp_ok': True}, pin_open=True, chat={'authorized': True}, cursor_available=True,
                legacy_guard={'ok': True, 'blocked': False})


class FakeChrome:
    reply_timeout = 10

    def __init__(self):
        self.calls = 0

    def send(self, prompt, **kw):
        self.calls += 1
        return TurnResult(json.dumps(dict(action='execute', instruction='Add ticker filter', reason='offline smoke',
                          plan=dict(summary='Добавить фильтр по тикеру', steps=['Изменить digest/filters.py', 'Проверить'],
                                    files=['digest/filters.py'], change_size='large', requires_approval=False))),
                          session_id='offline-pin', outcome='ok')

    def stop(self):
        pass


class FakeCursor:
    reply_timeout = 10

    def __init__(self):
        self.calls = 0

    def execute(self, *a, **kw):
        self.calls += 1
        raise AssertionError('Graphite UI smoke must stop before Cursor')

    def stop(self):
        pass


chrome, cursor = FakeChrome(), FakeCursor()
grants = []


def factory(project, *, authorization=None):
    assert authorization is not None
    grants.append(authorization)
    check = lambda: scoped_readiness(evidence(), authorization, project=project, pin='offline-pin')
    return (LiveSendGuardProvider(chrome, readiness_check=check, pin='offline-pin', project=project,
                                  authorization=authorization, sessions_path=OUT / 'legacy.json'),
            LiveSendGuardProvider(cursor, readiness_check=check, project=project, authorization=authorization))


disarm_live_send()
s = make_r3_service(sandbox, pin='offline-pin', provider_factory=factory, readiness_probe=evidence)
s.supports_task_permissions = True
original_create = webview.create_window


def visible_window(*a, **kw):
    kw.update(focus=False, width=1280, height=760, x=40, y=40)
    return original_create(*a, **kw)


webview.create_window = visible_window


def wait(test, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = test()
        if value:
            return value
        time.sleep(.08)
    raise AssertionError('UI condition timed out')


def js(window, code):
    return window.evaluate_js(code)


def button(window, label, scope='document'):
    return js(window, f"(() => {{const b=[...{scope}.querySelectorAll('button')].filter(b=>b.innerText.trim()==={json.dumps(label)});"
                      "return {count:b.length,disabled:b.length===1?b[0].disabled:true}})()")


def click(window, label, scope='document'):
    wait(lambda: button(window, label, scope) == dict(count=1, disabled=False))
    js(window, f"(() => {{const b=[...{scope}.querySelectorAll('button')].find(b=>b.innerText.trim()==={json.dumps(label)});b.click();}})()")
    report.setdefault('clicks', []).append(label)


def fill(window, selector, value):
    js(window, "(() => {const e=document.querySelector(" + json.dumps(selector) + ");const proto=e.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;"
       "Object.getOwnPropertyDescriptor(proto,'value').set.call(e," + json.dumps(value) + ");e.dispatchEvent(new Event('input',{bubbles:true}));})()")


def hwnd():
    import win32gui
    return win32gui.FindWindow(None, TITLE)


def shot(name):
    import win32gui
    import win32ui
    from ctypes import windll
    from PIL import Image
    time.sleep(.6)
    h = hwnd()
    left, top, right, bottom = win32gui.GetWindowRect(h)
    w, hgt = right - left, bottom - top
    wdc = win32gui.GetWindowDC(h)
    src = win32ui.CreateDCFromHandle(wdc)
    mem = src.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src, w, hgt)
    mem.SelectObject(bmp)
    ok = windll.user32.PrintWindow(h, mem.GetSafeHdc(), 2)
    info = bmp.GetInfo()
    img = Image.frombuffer('RGB', (info['bmWidth'], info['bmHeight']), bmp.GetBitmapBits(True), 'raw', 'BGRX', 0, 1)
    win32gui.DeleteObject(bmp.GetHandle())
    mem.DeleteDC()
    src.DeleteDC()
    win32gui.ReleaseDC(h, wdc)
    img.save(OUT / name)
    report['screens'].append({'file': str(OUT / name), 'size': [w, hgt], 'printwindow_ok': bool(ok),
                              'dpi': windll.user32.GetDpiForWindow(h)})


def layout_ok(window):
    return js(window, "(() => {const m=document.querySelector('main');return {doc:document.documentElement.scrollWidth<=innerWidth,"
                      "main:m.scrollWidth<=m.clientWidth+1,width:innerWidth,bg:getComputedStyle(document.body).backgroundColor}})()")


def add_by_path(window, path):
    js(window, "(() => {const d=[...document.querySelectorAll('aside details')].find(d=>d.querySelector('summary')?.textContent==='Указать путь вручную');d.open=true;})()")
    fill(window, '#add-path', str(path))
    click(window, 'Добавить по пути')
    wait(lambda: not s.busy and any(x.get('source_origin') == str(path.resolve()) for x in s.get_snapshot()['projects']))
    wait(lambda: js(window, "document.querySelector('main h1')?.innerText") == path.name)
    wait(lambda: 'подключён и выбран' in (js(window, "document.querySelector('.add-status')?.innerText") or ''))


def drive(window):
    checks = report['checks']
    try:
        wait(lambda: js(window, "document.querySelectorAll('button.add-main').length") == 1)
        checks['empty_state_two_add_buttons'] = js(window, "[...document.querySelectorAll('button')].filter(b=>b.innerText.trim()==='+ Добавить проект').length") == 2
        checks['new_task_disabled_without_project'] = button(window, '+ Новая задача')['disabled']
        checks['dark_layout_1280'] = layout_ok(window)
        shot('01-empty-1280.png')

        add_by_path(window, news)
        add_by_path(window, yt)
        checks['two_projects_added'] = True
        news_row = next(x for x in s.get_snapshot()['projects'] if x.get('source_origin') == str(news.resolve()))
        js(window, "(() => {const b=[...document.querySelectorAll('button.project')].find(b=>b.querySelector('b')?.innerText==='Portfolio_News');b.click();})()")
        wait(lambda: s.get_snapshot()['selected'] == news_row['id'])
        wait(lambda: js(window, "document.querySelector('main h1')?.innerText") == 'Portfolio_News')
        checks['switch_project'] = js(window, "(() => {const h=document.querySelector('.project-head');return {hue:h.style.getPropertyValue('--hue'),avatar:!!h.querySelector('.avatar'),"
                                              "selected:document.querySelector('button.project.selected b')?.innerText}})()")

        click(window, '+ Новая задача')
        wait(lambda: js(window, "!!document.querySelector('#goal')&&!document.querySelector('#goal').disabled"))
        fill(window, '#goal', 'Добавить фильтр новостей по тикеру в дайджест')
        click(window, 'Сохранить черновик')
        click(window, 'Подготовить запуск')
        wait(lambda: button(window, 'Разрешить и запустить') == dict(count=1, disabled=False))
        checks['preview_names_project'] = js(window, "document.querySelector('.preview-project h2').innerText") == 'Portfolio_News'
        checks['add_blocked_with_reason'] = js(window, "(() => ({disabled:document.querySelector('button.add-main').disabled,"
                                                       "reason:document.querySelector('aside .reason')?.innerText||''}))()")
        shot('02-permission-1280.png')

        click(window, 'Разрешить и запустить')
        wait(lambda: button(window, 'Одобрить план и запустить')['count'] == 1)
        checks['plan_shown_no_cursor'] = chrome.calls == 1 and cursor.calls == 0 and not is_live_send_armed()
        shot('03-plan-busy-1280.png')
        click(window, 'Остановить')
        wait(lambda: not s.busy)
        checks['stop_revoked_grant'] = s.task_authorization is None and all(g.revoked for g in grants)
        wait(lambda: button(window, 'Остановить')['count'] == 0)

        wait(lambda: js(window, "[...document.querySelectorAll('button')].some(b=>b.innerText.startsWith('История задач'))"))
        js(window, "[...document.querySelectorAll('button')].find(b=>b.innerText.startsWith('История задач')).click()")
        wait(lambda: js(window, "!!document.querySelector('dialog.drawer[open] .history')"))
        checks['history_drawer'] = js(window, "document.querySelectorAll('dialog.drawer .history').length")
        shot('04-history-1280.png')
        click(window, 'Закрыть', "document.querySelector('dialog.drawer')")
        wait(lambda: js(window, "!document.querySelector('dialog')"))
        click(window, 'Логи')
        wait(lambda: js(window, "!!document.querySelector('dialog[aria-label=\"Технические логи\"]')"))
        click(window, 'Закрыть', "document.querySelector('dialog')")
        wait(lambda: js(window, "!document.querySelector('dialog')"))
        checks['logs_dialog'] = True

        window.resize(780, 640)
        wait(lambda: js(window, "innerWidth<=800"))
        time.sleep(.4)
        checks['narrow_layout'] = layout_ok(window)
        checks['narrow_sidebar_hidden'] = js(window, "getComputedStyle(document.querySelector('aside')).display==='none'")
        shot('05-narrow-780.png')
        click(window, 'Проекты')
        wait(lambda: js(window, "document.querySelector('aside').classList.contains('open')"))
        shot('06-narrow-menu-780.png')
        click(window, 'Проекты')
        window.resize(1280, 760)

        for p, before in originals.items():
            assert {f.relative_to(p).as_posix(): f.read_bytes() for f in p.rglob('*') if f.is_file() and '.git' not in f.parts} == before
        checks['originals_unchanged'] = True
        report['pass'] = (all(bool(v) for v in checks.values())
                          and checks['add_blocked_with_reason']['disabled'] and bool(checks['add_blocked_with_reason']['reason'])
                          and all(checks[k]['doc'] and checks[k]['main'] for k in ('dark_layout_1280', 'narrow_layout'))
                          and checks['switch_project']['avatar'] and checks['switch_project']['selected'] == 'Portfolio_News')
    except Exception as exc:
        report['pass'] = False
        report['error'] = repr(exc)
        try:
            report['ui_body'] = js(window, 'document.body.innerText')[:3000]
            shot('99-failure.png')
        except Exception:
            pass
    finally:
        if s.busy:
            s.stop_task(s.operation)
            wait(lambda: not s.busy)
        report.update(fake_chrome_calls=chrome.calls, fake_cursor_calls=cursor.calls, process_armed=is_live_send_armed())
        (OUT / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        window.destroy()


launch(s, sandbox, ready_callback=drive, title=TITLE, taskbar_apply=lambda *a, **kw: None)
print(str(OUT / 'result.json'))
print(json.dumps(report, ensure_ascii=False))
raise SystemExit(0 if report.get('pass') else 1)
