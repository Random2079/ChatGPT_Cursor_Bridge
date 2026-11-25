"""P0 main React button -> RPC -> native console. No physical input/CDP/CLI.
Requires explicit owner permission to show the two isolated test windows.
"""
import sys,json,uuid,time
if '--owner-allows-windows' not in sys.argv:
    raise SystemExit('Owner permission required: --owner-allows-windows')
import smoke_transfer_native as base
import win32gui,win32con
OUT=base.ROOT/'work'/('panel-open-native-'+uuid.uuid4().hex[:8]);OUT.mkdir(parents=True);base.OUT=OUT
class Service(base.FakeService):
    def get_auto_transfer_live_state(self):
        return dict(super().get_auto_transfer_live_state(),observer_ready=True,ordering_status='idle')
service=Service();report={'mode':'real React/RPC/WebView2; synthetic backend; NO physical input/CDP/CLI','checks':{}}
def inspect(main):
    if report.get('started'):return
    report['started']=True
    try:
        api=base.apis[0];host=api._window_host
        # Never sample or move the player's pointer during the isolated test.
        main._bridge_window_behavior.timer.Stop()
        base.wait(lambda:main.evaluate_js("[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Автопередача')"))
        time.sleep(.2);before=win32gui.GetForegroundWindow()
        def click():
            return main.evaluate_js("(()=>{const b=[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='Автопередача');if(!b)return {buttons:[...document.querySelectorAll('button')].map(b=>b.textContent)};b.click();return {clicked:true}})()")
        report['click']=click();assert report['click'].get('clicked')
        base.wait(lambda:host.window is not None,seconds=8)
        mini=host.window;hwnd=int(mini.native.Handle.ToInt64())
        base.wait(lambda:mini.events.loaded.is_set())
        def state():
            r=win32gui.GetWindowRect(hwnd)
            return dict(hwnd=hwnd,visible=bool(win32gui.IsWindowVisible(hwnd)),iconic=bool(win32gui.IsIconic(hwnd)),rect=r,collapsed=host.collapsed,owner=win32gui.GetWindow(hwnd,win32con.GW_OWNER),error=host.window_error)
        report['first']=state();report['focus']={'initial':before,'first':win32gui.GetForegroundWindow()}
        assert report['first']['visible'] and not report['first']['iconic'] and not host.collapsed
        base.wait(lambda:mini.evaluate_js("!!document.querySelector('main')"))
        report['checks']['main_react_button_opens_native_panel']=True
        root=int(main.native.Handle.ToInt64())
        def owned_z():
            result=[];h=win32gui.GetTopWindow(0)
            while h:
                if h in (root,hwnd):result.append(h)
                h=win32gui.GetWindow(h,win32con.GW_HWNDNEXT)
            return result
        win32gui.SetWindowPos(hwnd,root,0,0,0,0,win32con.SWP_NOACTIVATE|win32con.SWP_NOMOVE|win32con.SWP_NOSIZE)
        assert owned_z()==[root,hwnd]
        before_open=win32gui.GetForegroundWindow();click();time.sleep(.25)
        report['z_after_open']=owned_z()
        report['foreground_after_open']=win32gui.GetForegroundWindow()
        assert report['z_after_open']==[hwnd,root], 'Panel remains behind the main window'
        assert report['foreground_after_open'] not in (root,hwnd) or report['foreground_after_open']==before_open
        report['checks']['button_raises_existing_panel_without_focus']=True
        report['focus']['raised']=win32gui.GetForegroundWindow()
        main.minimize();time.sleep(.25)
        report['focus']['main_minimized']=win32gui.GetForegroundWindow()
        assert win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)
        report['checks']['main_minimize_keeps_panel']=True
        win32gui.PostMessage(hwnd,win32con.WM_CLOSE,0,0)
        base.wait(lambda:not win32gui.IsWindowVisible(hwnd))
        report['focus']['closed']=win32gui.GetForegroundWindow()
        worker=host.worker;click();base.wait(lambda:win32gui.IsWindowVisible(hwnd))
        assert host.window is mini and host.worker is worker and not host.collapsed
        report['checks']['close_and_reopen_same_hwnd_worker']=True
        report['focus']['reopened']=win32gui.GetForegroundWindow()
        win32gui.ShowWindow(hwnd,win32con.SW_SHOWMINNOACTIVE)
        report['focus']['panel_minimized']=win32gui.GetForegroundWindow()
        assert win32gui.IsIconic(hwnd)
        click();base.wait(lambda:not win32gui.IsIconic(hwnd))
        assert win32gui.IsWindowVisible(hwnd) and not host.collapsed
        report['checks']['iconic_panel_restored_by_main_button']=True
        report['focus']['final']=win32gui.GetForegroundWindow()
        report['own_hwnds']=[root,hwnd]
        report['focus_unchanged']=win32gui.GetForegroundWindow() not in (root,hwnd) or win32gui.GetForegroundWindow()==before
        assert report['focus_unchanged']
        report['checks']['no_focus_capture_no_physical_input']=True
        report['result']='PASS'
    except Exception as exc:
        import traceback
        report.update(result='FAIL',error=repr(exc),traceback=traceback.format_exc())
        try:report['body']=main.evaluate_js('document.body.innerText')
        except Exception:pass
    finally:
        (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False),flush=True);main._bridge_lifetime.finish_exit()
base.launch(service,OUT,ready_callback=inspect,title='Bridge P0 — isolated window test',taskbar_apply=lambda *a,**kw:None)
if report.get('result')!='PASS':raise SystemExit(1)
