"""Own HWNDs + production hover timer with simulated cursor positions; no mouse/agents."""
import sys,json,uuid,time,ctypes
if '--owner-allows-windows' not in sys.argv:raise SystemExit('Current owner permission required')
import smoke_transfer_native as base
import win32gui,win32con,win32api
from cli_dispatcher.window_behavior import on_ui,monitor,dock_rect,HANDLE_HIDE_DELAY_SECONDS
restore='--restore-root' in sys.argv
OUT=__import__('pathlib').Path(sys.argv[sys.argv.index('--restore-root')+1]) if restore else base.ROOT/'work'/('hidden-edge-native-'+uuid.uuid4().hex[:8])
OUT.mkdir(parents=True,exist_ok=True);base.OUT=OUT
class Service(base.FakeService):
 def get_auto_transfer_live_state(self):return dict(super().get_auto_transfer_live_state(),observer_ready=True,ordering_status='idle')
service=Service();report={'mode':'real own WebView2/Win32; simulated pointer; no physical input/CDP/CLI','checks':{}}
def inspect(main):
 if report.get('started'):return
 report['started']=True
 ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
 original=win32api.GetCursorPos;point=[original()]
 try:
  policy=main._bridge_window_behavior;policy.timer.Stop()
  win32api.GetCursorPos=lambda:point[0]  # Process-local input only; system pointer untouched.
  api=base.apis[0];host=api._window_host;root=int(main.native.Handle.ToInt64());fg=win32gui.GetForegroundWindow()
  def tick():on_ui(main,policy._tick)
  if restore:
   assert host.mode=='hidden' and host.collapsed and host.window is None
   report['checks']['restart_hidden_has_no_persistent_window_or_handle']=True
   point[0]=(10000,10000);tick()
   assert host.window is None
   from cli_dispatcher.window_behavior import pixels
   with pixels():a=monitor(point=host.position)
   area,bounds=a['Work'],a['Monitor'];scale=main.native._scale
   x,y,w,h=dock_rect(area,host.position,host.side,scale,True)
   point[0]=(x+w//2,bounds[1]) if host.side=='top' else (bounds[0],y+h//2) if host.side=='left' else (bounds[2]-1,y+h//2)
   before=host.preferences.read_bytes();tick();base.wait(lambda:host.window is not None)
   mini=host.window;hwnd=int(mini.native.Handle.ToInt64())
   base.wait(lambda:mini.evaluate_js("!!document.querySelector('.edge-right')"))
   assert win32gui.IsWindowVisible(hwnd) and host.preferences.read_bytes()==before
   report['checks']['restart_hover_restores_exact_saved_dock_without_writing_prefs']=True
  else:
   api.open_transfer_window();mini=host.window;hwnd=int(mini.native.Handle.ToInt64());worker=host.worker
   base.wait(lambda:mini.evaluate_js("document.querySelector('.mini-agents b')?.textContent==='Main'"))
   from cli_dispatcher.window_behavior import pixels
   with pixels():m=monitor(hwnd=hwnd)
   area,bounds=m['Work'],m['Monitor']
   for side in ('top','left','right'):
    api.open_transfer_window();r=win32gui.GetWindowRect(hwnd);w,h=r[2]-r[0],r[3]-r[1]
    x=area[0]+300 if side!='right' else area[2]-w-3;y=area[1]+3 if side=='top' else area[1]+180
    if side=='left':x=area[0]+3
    on_ui(mini,lambda:win32gui.SetWindowPos(hwnd,0,x,y,w,h,win32con.SWP_NOACTIVATE|win32con.SWP_NOZORDER))
    host._finish_drag();assert host.docked and host.side==side
    api.collapse_transfer_window(True);assert not win32gui.IsWindowVisible(hwnd)
    policy.tab=False;policy.leave_since=None
    x,y,w,h=dock_rect(area,host.position,side,mini.native._scale,True)
    near=(x+w//2,bounds[1]) if side=='top' else (bounds[0],y+h//2) if side=='left' else (bounds[2]-1,y+h//2)
    far=(bounds[2]-1,bounds[1]) if side=='top' else (near[0],bounds[3]-1)
    point[0]=far;tick();assert not win32gui.IsWindowVisible(hwnd)
    saved=host.preferences.read_bytes();point[0]=near;tick()
    base.wait(lambda:win32gui.IsWindowVisible(hwnd));base.wait(lambda:mini.evaluate_js("!!document.querySelector('.edge-"+side+"')"))
    point[0]=(x+w//2,y+h//2);tick();time.sleep(HANDLE_HIDE_DELAY_SECONDS+.1);tick()
    assert win32gui.IsWindowVisible(hwnd)
    point[0]=far;tick();assert win32gui.IsWindowVisible(hwnd)
    time.sleep(HANDLE_HIDE_DELAY_SECONDS+.1);tick();base.wait(lambda:not win32gui.IsWindowVisible(hwnd))
    assert host.preferences.read_bytes()==saved and host.mode=='hidden'
    point[0]=near;tick();base.wait(lambda:win32gui.IsWindowVisible(hwnd))
    mini.evaluate_js("document.querySelector('.top-edge-tab').click()")
    base.wait(lambda:not host.collapsed);base.wait(lambda:mini.evaluate_js("!!document.querySelector('main')"))
    assert host.worker is worker and len(base.created)==2
    report['checks'][side+'_saved_hotspot_retention_delayed_hide_click_restore']=True
   main.minimize();time.sleep(.1);assert win32gui.IsWindowVisible(hwnd)
   win32gui.PostMessage(root,win32con.WM_CLOSE,0,0);base.wait(lambda:not win32gui.IsWindowVisible(root))
   assert win32gui.IsWindowVisible(hwnd) and host.worker is worker
   report['checks']['main_x_minimize_independent']=True
   api.hide_transfer_window();assert not win32gui.IsWindowVisible(hwnd)
  report['foreground_before']=fg;report['foreground_after']=win32gui.GetForegroundWindow()
  assert report['foreground_after'] not in (root,hwnd) or report['foreground_after']==fg
  report['result']='PASS'
 except Exception as exc:
  import traceback
  report.update(result='FAIL',error=repr(exc),traceback=traceback.format_exc())
 finally:
  win32api.GetCursorPos=original
  (OUT/('restart-report.json' if restore else 'report.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
  print(json.dumps(report,ensure_ascii=False),flush=True);main._bridge_lifetime.finish_exit()
base.launch(service,OUT,ready_callback=inspect,title='Bridge hidden edge — isolated test',taskbar_apply=lambda *a,**kw:None)
if report.get('result')!='PASS':raise SystemExit(1)
