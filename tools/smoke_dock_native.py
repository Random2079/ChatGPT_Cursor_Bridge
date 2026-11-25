"""Three-edge console acceptance on own HWNDs; optional explicitly permitted drag."""
import sys,json,uuid,time,ctypes
if '--owner-allows-windows' not in sys.argv:raise SystemExit('Current owner permission required')
import smoke_transfer_native as base
import win32api,win32gui,win32con
from cli_dispatcher.window_behavior import on_ui,monitor
from cli_dispatcher.transfer_window import TransferWindowHost
restoring='--restore-root' in sys.argv
OUT=__import__('pathlib').Path(sys.argv[sys.argv.index('--restore-root')+1]) if restoring else base.ROOT/'work'/('dock-native-'+uuid.uuid4().hex[:8])
OUT.mkdir(parents=True,exist_ok=True);base.OUT=OUT
class Service(base.FakeService):
 def get_auto_transfer_live_state(self):return dict(super().get_auto_transfer_live_state(),observer_ready=True,ordering_status='idle')
service=Service();report={'mode':'real own WebView2/Win32/NotifyIcon; synthetic service; no CDP/CLI','checks':{}}
def inspect(main):
 if report.get('started'):return
 report['started']=True
 ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
 try:
  main._bridge_window_behavior.timer.Stop()
  api=base.apis[0];host=api._window_host
  foreground=win32gui.GetForegroundWindow();root=int(main.native.Handle.ToInt64())
  if restoring:
   base.wait(lambda:host.window is not None)
   mini=host.window;hwnd=int(mini.native.Handle.ToInt64())
   base.wait(lambda:win32gui.IsWindowVisible(hwnd))
   base.wait(lambda:mini.events.loaded.is_set())
   base.wait(lambda:mini.evaluate_js("!!document.querySelector('.top-edge-tab.edge-right')"))
   assert host.side=='right' and host.mode=='tab' and host.collapsed and host.docked
   assert host.worker.is_alive() and len(base.created)==2
   report['checks']['actual_process_restart_restores_right_tab_position_state']=True
  else:
   assert api.open_transfer_window()['ok'];mini=host.window;hwnd=int(mini.native.Handle.ToInt64())
   base.wait(lambda:mini.evaluate_js("document.querySelector('.mini-agents b')?.textContent==='Main'"))
   worker=host.worker
   with __import__('cli_dispatcher.window_behavior',fromlist=['pixels']).pixels():area=monitor(hwnd=hwnd)['Work']
   for side in ('top','left','right'):
    assert api.open_transfer_window()['ok']
    rect=win32gui.GetWindowRect(hwnd);w=rect[2]-rect[0];h=rect[3]-rect[1]
    x=area[0]+80 if side!='right' else area[2]-w-5
    y=area[1]+5 if side=='top' else area[1]+100
    if side=='left':x=area[0]+5
    on_ui(mini,lambda:win32gui.SetWindowPos(hwnd,0,x,y,w,h,win32con.SWP_NOACTIVATE|win32con.SWP_NOZORDER))
    host._finish_drag()  # Production end-of-drag path without reading/holding player's buttons.
    assert host.side==side and host.docked
    assert api.collapse_transfer_window(True)['ok']
    base.wait(lambda:mini.evaluate_js("!!document.querySelector('.top-edge-tab')"))
    first=win32gui.GetWindowRect(hwnd)
    host.release_tab();time.sleep(.75)
    assert win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowRect(hwnd)==first
    assert not win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)&win32con.WS_EX_TOPMOST
    mini.evaluate_js("document.querySelector('.top-edge-tab').click()")
    base.wait(lambda:not host.collapsed);base.wait(lambda:mini.evaluate_js("!!document.querySelector('main')"))
    r=win32gui.GetWindowRect(hwnd)
    assert (r[1]==area[1] if side=='top' else r[0]==area[0] if side=='left' else r[2]==area[2])
    assert host.worker is worker and len(base.created)==2
    report['checks'][side+'_snap_tab_stable_click_expand_toward_center']=True
   main.minimize();time.sleep(.2);assert win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)
   win32gui.PostMessage(root,win32con.WM_CLOSE,0,0);base.wait(lambda:not win32gui.IsWindowVisible(root))
   assert win32gui.IsWindowVisible(hwnd) and host.worker is worker
   report['checks']['independent_main_close_minimize']=True
   report['foreground_before']=foreground;report['foreground_after']=win32gui.GetForegroundWindow()
   report['focus_unchanged_without_input']=report['foreground_after'] not in (root,hwnd) or report['foreground_after']==foreground
   assert report['focus_unchanged_without_input']
   flags=win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)
   assert flags&win32con.WS_EX_TOOLWINDOW and not flags&win32con.WS_EX_APPWINDOW
   assert not mini.evaluate_js("!!document.querySelector('button[aria-label=\"Поверх всех окон\"]')")
   report['checks']['no_taskbar_no_pin_no_duplicate_backend']=True
   if '--owner-allows-mouse' in sys.argv:
    previous=win32api.GetCursorPos()
    try:
     host.docked=False;host.position=(area[0]+90,area[1]+90);api.open_transfer_window();time.sleep(.3)
     r=mini.evaluate_js("(()=>{const r=document.querySelector('.mini-label').getBoundingClientRect();return {x:r.x+20,y:r.y+r.height/2,w:innerWidth}})()")
     scale=win32gui.GetClientRect(hwnd)[2]/r['w'];x,y=win32gui.ClientToScreen(hwnd,(int(r['x']*scale),int(r['y']*scale)))
     old=win32gui.GetWindowRect(hwnd);win32api.SetCursorPos((x,y));time.sleep(.1)
     assert win32api.GetCursorPos()==(x,y)
     hit=win32gui.WindowFromPoint((x,y));assert hit==hwnd or win32gui.IsChild(hwnd,hit)
     win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN,0,0)
     try:
      time.sleep(.25)
      for i in range(1,11):win32api.SetCursorPos((x+8*i,y+5*i));time.sleep(.05)
     finally:win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP,0,0)
     base.wait(lambda:win32gui.GetWindowRect(hwnd)[:2]!=old[:2])
     base.wait(lambda:host.position==win32gui.GetWindowRect(hwnd)[:2])
     report['checks']['physical_free_body_drag_and_position_saved']=True
    finally:win32api.SetCursorPos(previous)
   host.set_side('right');api.collapse_transfer_window(True)
   saved=TransferWindowHost(service,lambda:None,preferences=host.preferences)
   assert (saved.side,saved.mode,saved.position)==(host.side,'tab',host.position)
   report['checks']['prefs_ready_for_separate_process_restart']=True
  report['result']='PASS'
 except Exception as exc:
  import traceback
  report.update(result='FAIL',error=repr(exc),traceback=traceback.format_exc())
  try:report['view']={'url':mini.real_url,'body':mini.evaluate_js('document.body.innerText'),'host':host.snapshot()}
  except Exception:pass
 finally:
  (OUT/('restart-report.json' if restoring else 'report.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
  print(json.dumps(report,ensure_ascii=False),flush=True);main._bridge_lifetime.finish_exit()
base.launch(service,OUT,ready_callback=inspect,title='Bridge dock — isolated test',taskbar_apply=lambda *a,**kw:None)
if report.get('result')!='PASS':raise SystemExit(1)
