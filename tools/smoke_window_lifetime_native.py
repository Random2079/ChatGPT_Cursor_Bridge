"""Own Win32/WebView2 + real NotifyIcon test. No mouse/CDP/CLI/user state."""
import sys,json,time,uuid,threading
if '--owner-allows-windows' not in sys.argv:
 raise SystemExit('Current owner permission required: --owner-allows-windows')
import smoke_transfer_native as base
import win32gui,win32con
from cli_dispatcher.window_behavior import on_ui,pixels,monitor
OUT=base.ROOT/'work'/('window-lifetime-native-'+uuid.uuid4().hex[:8]);OUT.mkdir(parents=True);base.OUT=OUT
class Service(base.FakeService):
 def __init__(self):super().__init__();self.polls=0;self.closes=0
 def get_auto_transfer_live_state(self):
  self.polls+=1
  return dict(super().get_auto_transfer_live_state(),observer_ready=True,ordering_status='idle')
 def close(self):self.closes+=1
service=Service();report={'mode':'real own WebView2/Win32/NotifyIcon; synthetic service; NO mouse/CDP/CLI','checks':{}}
done=threading.Event()

def inspect(main):
 if report.get('started'):return
 report['started']=True
 try:
  base.wait(lambda:main.evaluate_js("[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Автопередача')"))
  main._bridge_window_behavior.timer.Stop()  # Do not react to the player's pointer.
  life=main._bridge_lifetime;api=base.apis[0];host=api._window_host
  root=int(main.native.Handle.ToInt64());foreground=win32gui.GetForegroundWindow()
  def menu(title):on_ui(main,lambda:life.tray.items[title].PerformClick())
  def main_button():main.evaluate_js("[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='Автопередача').click()")
  assert life.tray.icon.Visible
  main_button();base.wait(lambda:host.window is not None)
  mini=host.window;hwnd=int(mini.native.Handle.ToInt64());worker=host.worker
  base.wait(lambda:win32gui.IsWindowVisible(hwnd))
  def close(h):win32gui.PostMessage(h,win32con.WM_CLOSE,0,0)
  close(root);base.wait(lambda:not win32gui.IsWindowVisible(root))
  assert win32gui.IsWindowVisible(hwnd) and win32gui.IsWindow(root) and worker.is_alive() and service.closes==0
  before=service.polls;base.wait(lambda:service.polls>before)
  report['checks']['main_x_hides_only_main_backend_and_worker_continue']=True
  menu('Показать Bridge');base.wait(lambda:win32gui.IsWindowVisible(root))
  close(hwnd);base.wait(lambda:not win32gui.IsWindowVisible(hwnd))
  assert win32gui.IsWindowVisible(root) and win32gui.IsWindow(hwnd) and worker.is_alive()
  main_button();base.wait(lambda:win32gui.IsWindowVisible(hwnd))
  assert host.window is mini and host.worker is worker and len(base.created)==2
  report['checks']['panel_x_hides_only_panel_same_hwnd_reopens']=True
  # Reverse order: panel first, then main; both still reachable from real tray menu.
  close(hwnd);base.wait(lambda:not win32gui.IsWindowVisible(hwnd))
  close(root);base.wait(lambda:not win32gui.IsWindowVisible(root))
  assert life.tray.icon.Visible and not life.exiting.is_set() and service.closes==0
  menu('Автопередача');base.wait(lambda:win32gui.IsWindowVisible(hwnd))
  menu('Показать Bridge');base.wait(lambda:win32gui.IsWindowVisible(root))
  assert host.window is mini and host.worker is worker and len(base.created)==2
  report['checks']['both_close_orders_and_tray_restore_same_views']=True
  main.minimize();time.sleep(.2)
  assert win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)
  menu('Показать Bridge');base.wait(lambda:not win32gui.IsIconic(root))
  win32gui.ShowWindow(hwnd,win32con.SW_SHOWMINNOACTIVE)
  assert win32gui.IsWindowVisible(root) and not win32gui.IsIconic(root)
  menu('Автопередача');base.wait(lambda:not win32gui.IsIconic(hwnd))
  report['checks']['minimize_independent_both_directions']=True
  def move_offscreen():
   r=monitor(hwnd=root)['Work']
   win32gui.SetWindowPos(root,0,r[2]+1000,r[3]+1000,0,0,win32con.SWP_NOACTIVATE|win32con.SWP_NOSIZE|win32con.SWP_NOZORDER)
  on_ui(main,move_offscreen);menu('Показать Bridge')
  def visible_bounds():
   with pixels():
    r=win32gui.GetWindowRect(root);a=monitor(hwnd=root)['Work']
    return a[0]<=r[0]<r[2]<=a[2] and a[1]<=r[1]<r[3]<=a[3]
  base.wait(visible_bounds)
  report['checks']['main_restored_inside_actual_monitor_workarea']=True
  report['foreground_before']=foreground;report['foreground_after']=win32gui.GetForegroundWindow()
  report['own_hwnds']=[root,hwnd]
  assert report['foreground_after'] not in (root,hwnd) or report['foreground_after']==foreground
  report['checks']['no_focus_capture_or_physical_input']=True
  menu('Выход')
  base.wait(lambda:host.closed.is_set() and not win32gui.IsWindow(root))
  assert life.exiting.is_set() and life.tray is None and not win32gui.IsWindow(hwnd)
  report['checks']['tray_exit_disposes_both_windows_and_tray']=True
  report['result']='PASS'
 except Exception as exc:
  import traceback
  report.update(result='FAIL',error=repr(exc),traceback=traceback.format_exc())
 finally:
  done.set()
  if not main._bridge_lifetime.exiting.is_set():main._bridge_lifetime.finish_exit()
base.launch(service,OUT,ready_callback=inspect,title='Bridge lifetime — isolated test',taskbar_apply=lambda *a,**kw:None)
done.wait(5)
report['backend_close_calls']=service.closes
if report.get('result')=='PASS' and service.closes!=1:report.update(result='FAIL',error='Backend closed other than once')
(OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(report,ensure_ascii=False),flush=True)
if report.get('result')!='PASS':raise SystemExit(1)
