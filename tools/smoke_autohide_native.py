"""Own Windows/WebView2 acceptance; synthetic service, no CDP or agents.
Moves pointer briefly with owner's explicit permission; always restores position.
"""
import json,time,uuid,sys
if '--owner-allows-input' not in sys.argv:
    raise SystemExit('Requires explicit current owner permission: --owner-allows-input')
import smoke_transfer_native as base
import win32gui,win32con,win32api
OUT=base.ROOT/'work'/('autohide-native-'+uuid.uuid4().hex[:8]);OUT.mkdir(parents=True);base.OUT=OUT
class Service(base.FakeService):
    def get_auto_transfer_live_state(self):
        return dict(super().get_auto_transfer_live_state(),observer_ready=True,ordering_status='idle')
service=Service();report={'mode':'real Windows/WebView2; synthetic service; no CDP/CLI/Send','checks':{}}

def mouse(window,selector,drag_to=None):
    # Resolve coordinates from this test's DOM and HWND, never another app.
    r=window.evaluate_js('(()=>{const e=document.querySelector('+json.dumps(selector)+');const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2,w:innerWidth}})()')
    hwnd=int(window.native.Handle.ToInt64());rect=win32gui.GetClientRect(hwnd);scale=rect[2]/r['w']
    x,y=win32gui.ClientToScreen(hwnd,(round(r['x']*scale),round(r['y']*scale)))
    win32api.SetCursorPos((x,y));time.sleep(.15)
    hit=win32gui.WindowFromPoint((x,y))
    assert hit==hwnd or win32gui.IsChild(hwnd,hit),repr(dict(point=(x,y),hwnd=hwnd,hit=hit,rect=win32gui.GetWindowRect(hwnd),client=rect,dom=r,visible=bool(win32gui.IsWindowVisible(hwnd))))
    assert win32api.GetCursorPos()==(x,y),'Pointer moved by owner/game: abort before input'
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN,0,0)
    try:
        time.sleep(.35)
        if drag_to:
            for step in range(1,11):
                win32api.SetCursorPos((x+int(drag_to[0]*step/10),y+int(drag_to[1]*step/10)));time.sleep(.07)
    finally:win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP,0,0)
    return x,y


def inspect(main):
    if report.get('started'):return
    import ctypes
    ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    report['started']=True;previous=win32api.GetCursorPos()
    try:
        from System.Windows.Forms import Screen
        from cli_dispatcher.transfer_window import TransferWindowHost
        api=base.apis[0];host=api._window_host;root=int(main.native.Handle.ToInt64())
        main.hide();area=Screen.FromHandle(main.native.Handle).WorkingArea;bounds=Screen.FromHandle(main.native.Handle).Bounds
        time.sleep(.5);foreground=win32gui.GetForegroundWindow()
        win32api.SetCursorPos((area.Left+area.Width//2,bounds.Top+15));time.sleep(.3)
        win32api.SetCursorPos((area.Left+area.Width//2,bounds.Top))
        base.wait(lambda:host.window is not None)
        mini=host.window;hwnd=int(mini.native.Handle.ToInt64())
        base.wait(lambda:win32gui.IsWindowVisible(hwnd));base.wait(lambda:mini.evaluate_js("!!document.querySelector('.top-edge-tab')"))
        assert host.collapsed and win32gui.GetForegroundWindow()==foreground,repr(dict(collapsed=host.collapsed,before=foreground,after=win32gui.GetForegroundWindow(),root=root,mini=hwnd))
        assert win32gui.GetWindowRect(hwnd)[3]-win32gui.GetWindowRect(hwnd)[1]<60
        time.sleep(.6);assert host.collapsed
        report['checks']['physical_top_edge_reveals_tab_only_no_focus']=True
        mouse(mini,'.top-edge-tab')
        base.wait(lambda:not host.collapsed);base.wait(lambda:mini.evaluate_js("!!document.querySelector('main')"))
        assert not win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)&win32con.WS_EX_TOPMOST
        assert not mini.evaluate_js("!!document.querySelector('button[aria-label=\"Поверх всех окон\"]')")
        report['checks']['physical_click_expands_no_pinned_panel']=True
        style=win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)
        assert style&win32con.WS_EX_TOOLWINDOW and not style&win32con.WS_EX_APPWINDOW
        assert win32gui.GetWindow(hwnd,win32con.GW_OWNER)==0
        main.show();main.minimize();time.sleep(.5);main.hide()
        assert win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)
        report['checks']['main_minimize_hide_independent_owner_zero_no_taskbar']=True
        old=win32gui.GetWindowRect(hwnd)
        # Keep the test's panel well within this monitor before drag.
        host.remember_position(area.Left+90,area.Top+90);api.open_transfer_window();time.sleep(.5)
        old=win32gui.GetWindowRect(hwnd);mouse(mini,'.mini-label',(110,80))
        base.wait(lambda:win32gui.GetWindowRect(hwnd)[:2]!=old[:2])
        new=win32gui.GetWindowRect(hwnd);base.wait(lambda:host.position==new[:2])
        restored=TransferWindowHost(service,lambda:None,preferences=host.preferences)
        assert restored.position==new[:2]
        report['checks']['physical_body_drag_position_persisted']=True
        base.screenshot(mini);(OUT/'mini.png').replace(OUT/'panel.png')
        worker=host.worker;mouse(mini,'button[aria-label="Свернуть"]')
        base.wait(lambda:host.collapsed and not win32gui.IsWindowVisible(hwnd))
        before=win32gui.GetForegroundWindow();service.completed=True;host.poll_once();time.sleep(.3)
        assert not win32gui.IsWindowVisible(hwnd) and win32gui.GetForegroundWindow()==before and host.worker is worker
        report['checks']['collapse_hides_completion_does_not_show_or_stop']=True
        win32api.SetCursorPos((area.Left+area.Width//2,bounds.Top+15));time.sleep(.3)
        win32api.SetCursorPos((area.Left+area.Width//2,bounds.Top))
        base.wait(lambda:win32gui.IsWindowVisible(hwnd));assert host.window is mini and host.collapsed
        mouse(mini,'.top-edge-tab');base.wait(lambda:not host.collapsed)
        assert host.window is mini and host.worker is worker and len(base.created)==2
        report['checks']['recall_same_hwnd_backend_worker']=True
        # Simulate saved offscreen geometry and resize, without changing displays.
        main.restore();main.show()
        def offscreen():main.native.SetBounds(area.Right+500,area.Bottom+500,area.Width+500,area.Height+500)
        from cli_dispatcher.window_behavior import on_ui
        on_ui(main,offscreen)
        base.wait(lambda:(lambda r:r[0]>=area.Left and r[1]>=area.Top and r[2]<=area.Right and r[3]<=area.Bottom)(win32gui.GetWindowRect(root)))
        def resize():main.native.SetBounds(area.Left+20,area.Top+20,min(900,area.Width-40),min(650,area.Height-40))
        on_ui(main,resize);time.sleep(.5)
        r=win32gui.GetWindowRect(root);assert r[0]>=area.Left and r[2]<=area.Right and r[3]<=area.Bottom
        report['checks']['main_offscreen_oversize_recovered_resize_real_workarea_dpi']=True
        report['dpi']=int(main.native._scale*96)
        win32gui.PostMessage(hwnd,win32con.WM_CLOSE,0,0);base.wait(lambda:not win32gui.IsWindowVisible(hwnd))
        assert host.worker is worker and worker.is_alive()
        report['checks']['close_keeps_worker_no_cli']=True
        report['result']='PASS'
    except Exception as exc:
        import traceback
        report.update(result='FAIL',error=repr(exc),traceback=traceback.format_exc())
    finally:
        win32api.SetCursorPos(previous)
        (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False),flush=True);main._bridge_lifetime.finish_exit()
base.launch(service,OUT,ready_callback=inspect,title='Bridge auto-hide — OFFLINE',taskbar_apply=lambda *a,**kw:None)
if report.get('result')!='PASS':raise SystemExit(1)
