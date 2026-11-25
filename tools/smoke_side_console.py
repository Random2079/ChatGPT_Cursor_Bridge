"""Actual sidebar WebView2/Win32 acceptance. Synthetic chats; no Chrome/agents."""
import json,time,uuid
from pathlib import Path
import smoke_transfer_native as base
import win32gui,win32con

OUT=base.ROOT/'work'/('side-console-native-'+uuid.uuid4().hex[:8]);OUT.mkdir(parents=True)
base.OUT=OUT
class Service(base.FakeService):
    def get_auto_transfer_live_state(self):
        return dict(super().get_auto_transfer_live_state(),observer_ready=True,ordering_status='idle')
service=Service();report={'mode':'native WebView2/Win32; synthetic backend/chats, no Chrome/CLI','checks':{}}

def inspect(main):
    if report.get('started'):return
    report['started']=True
    try:
        api=base.apis[0];assert api.open_transfer_window()['ok']
        host=api._window_host;mini=host.window
        base.wait(lambda:mini.events.loaded.is_set())
        base.wait(lambda:mini.evaluate_js('document.body.innerText.includes("Main")'))
        hwnd=int(mini.native.Handle.ToInt64());root=int(main.native.Handle.ToInt64())
        style=win32gui.GetWindowLong(hwnd,win32con.GWL_STYLE);ex=win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)
        report['native']=dict(hwnd=hwnd,owner=win32gui.GetWindow(hwnd,win32con.GW_OWNER),style=style,exstyle=ex)
        assert not style&win32con.WS_CHILD and not style&win32con.WS_CAPTION
        assert not ex&win32con.WS_EX_APPWINDOW and ex&win32con.WS_EX_TOOLWINDOW
        assert report['native']['owner']!=root
        report['checks']['independent_toolwindow_no_taskbar_no_system_caption']=True
        def work():
            from System.Windows.Forms import Screen
            return Screen.FromHandle(mini.native.Handle).WorkingArea
        rect=win32gui.GetWindowRect(hwnd);assert abs(rect[2]-work().Right)<=2
        report['checks']['docked_right']=True
        main.minimize();main.hide();time.sleep(.3)
        assert win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)
        report['checks']['survives_main_minimize_hide']=True
        base.click(mini,'📌');base.wait(lambda:win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)&win32con.WS_EX_TOPMOST)
        base.wait(lambda:host.preferences.is_file())
        assert json.loads(host.preferences.read_text())['topmost'] is True
        base.wait(lambda:mini.evaluate_js("document.querySelector('button[aria-pressed]').getAttribute('aria-pressed')==='true'"))
        base.click(mini,'📌');base.wait(lambda:not win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)&win32con.WS_EX_TOPMOST)
        report['checks']['pin_on_off_persisted']=True
        base.wait(lambda:mini.evaluate_js("!document.querySelector('button[aria-label=\"Край экрана\"]').disabled"))
        base.click(mini,'⇄');base.wait(lambda:abs(win32gui.GetWindowRect(hwnd)[0]-work().Left)<=2)
        report['checks']['docked_left']=True
        base.wait(lambda:mini.evaluate_js("!!document.querySelector('select[aria-label=\"Чат GPT в пульте\"]')"))
        mini.evaluate_js("""(()=>{const e=document.querySelector('select');e.value='gpt:second:target-second';e.dispatchEvent(new Event('change',{bubbles:true}));})()""")
        base.wait(lambda:service.pin=='second')
        base.wait(lambda:mini.evaluate_js("document.querySelector('.mini-agents b')?.textContent==='Second'"))
        base.wait(lambda:mini.evaluate_js("!document.body.innerText.includes('Подключаю выбранный чат')"))
        assert not win32gui.IsWindowVisible(root) and service.connect_calls==['gpt:second:target-second']
        report['checks']['local_dropdown_without_main_or_duplicate_connect']=True
        base.screenshot(mini);(OUT/'mini.png').replace(OUT/'panel.png')
        base.click(mini,'›');base.wait(lambda:mini.evaluate_js("!!document.querySelector('button.side-tab')"))
        rect=win32gui.GetWindowRect(hwnd);scale=mini.native._scale
        assert rect[2]-rect[0]<=30*scale and not win32gui.IsIconic(hwnd)
        base.screenshot(mini);(OUT/'mini.png').replace(OUT/'tab.png')
        before=win32gui.GetForegroundWindow();service.completed=True;host.poll_once();time.sleep(.4)
        assert host.collapsed and win32gui.GetForegroundWindow()==before
        assert not mini.evaluate_js("!!document.querySelector('main')")
        report['checks']['tab_stays_folded_on_completion_no_focus']=True
        base.click(mini,'Bridge');base.wait(lambda:not host.collapsed)
        base.wait(lambda:mini.evaluate_js("!!document.querySelector('main')"))
        assert host.window is mini
        report['checks']['expand_same_hwnd_single_worker']=bool(host.worker.is_alive() and len(base.created)==2)
        win32gui.PostMessage(hwnd,win32con.WM_CLOSE,0,0);base.wait(lambda:not win32gui.IsWindowVisible(hwnd))
        api.open_transfer_window();base.wait(lambda:win32gui.IsWindowVisible(hwnd))
        assert host.window is mini
        report['checks']['close_hide_restore_no_restart']=True
        report['result']='PASS'
    except Exception as exc:
        report.update(result='FAIL',error=repr(exc))
        try:report['body']=mini.evaluate_js('document.body.innerText')
        except Exception:pass
    finally:
        (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False),flush=True);main._bridge_lifetime.finish_exit()

base.launch(service,OUT,ready_callback=inspect,title='Bridge side console — OFFLINE',taskbar_apply=lambda *a,**kw:None)
if report.get('result')!='PASS':raise SystemExit(1)
