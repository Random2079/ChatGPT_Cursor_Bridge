"""Physical input in explicitly permitted own test windows; no CDP/CLI/user state."""
import sys,json,time,uuid,ctypes
if '--owner-allows-input' not in sys.argv:raise SystemExit('Current owner permission required')
import smoke_transfer_native as base
import win32api,win32gui,win32con
from cli_dispatcher.window_behavior import on_ui,monitor,dock_rect,PANEL_HIDE_DELAY_SECONDS,HANDLE_HIDE_DELAY_SECONDS
OUT=base.ROOT/'work'/('physical-hide-native-'+uuid.uuid4().hex[:8]);OUT.mkdir(parents=True);base.OUT=OUT
class Service(base.FakeService):
 def get_auto_transfer_live_state(self):return dict(super().get_auto_transfer_live_state(),observer_ready=True,ordering_status='idle')
service=Service();report={'mode':'real own WebView2/Win32 + physical Windows cursor/buttons; fake backend; no CDP/CLI','checks':{}}
def inspect(main):
 if report.get('started'):return
 report['started']=True
 ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4));previous=win32api.GetCursorPos()
 try:
  api=base.apis[0];host=api._window_host
  api.open_transfer_window();mini=host.window;hwnd=int(mini.native.Handle.ToInt64())
  base.wait(lambda:mini.evaluate_js("document.querySelector('.mini-agents b')?.textContent==='Main'"))
  area=monitor(hwnd=hwnd)['Work'];bounds=monitor(hwnd=hwnd)['Monitor']
  far=(area[0]+30,area[3]-30)
  def move(point):
   win32api.SetCursorPos(point);time.sleep(.08)
   actual=win32api.GetCursorPos()
   assert max(abs(actual[0]-point[0]),abs(actual[1]-point[1]))<=6,repr({'expected_pointer':point,'actual_pointer':actual,'reason':'Pointer moved beyond target tolerance: abort'})
  def click(selector):
   base.wait(lambda:mini.evaluate_js('!!document.querySelector('+json.dumps(selector)+')'))
   r=mini.evaluate_js('(()=>{const r=document.querySelector('+json.dumps(selector)+').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2,w:innerWidth}})()')
   scale=win32gui.GetClientRect(hwnd)[2]/r['w'];point=win32gui.ClientToScreen(hwnd,(int(r['x']*scale),int(r['y']*scale)))
   move(point);point=win32api.GetCursorPos();hit=win32gui.WindowFromPoint(point)
   assert hit==hwnd or win32gui.IsChild(hwnd,hit),'Own test window is occluded: abort before click'
   win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN,0,0)
   try:time.sleep(.08)
   finally:win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP,0,0)
  # Buttons first, without any artificial DOM click.
  for docked in (False,True):
   for label in ('Свернуть','Скрыть мини-окно'):
    if '--remaining' in sys.argv and (not docked or label=='Свернуть'):continue
    host.docked=docked;host.side='right';host.position=(area[0]+80,area[1]+80);api.open_transfer_window()
    base.wait(lambda:mini.evaluate_js("!!document.querySelector('main')"))
    click('button[aria-label='+json.dumps(label,ensure_ascii=False)+']')
    base.wait(lambda:not win32gui.IsWindowVisible(hwnd),seconds=4)
    move(far);time.sleep(HANDLE_HIDE_DELAY_SECONDS+.3)
    assert not win32gui.IsWindowVisible(hwnd) and host.mode=='hidden'
    report['checks'][('docked_' if docked else 'floating_')+label+'_physical_click_hides_all']=True
  for side in ('top','left','right'):
   move(far);host.side=side;host.docked=True;host.position=(area[0]+300,area[1]+130);api.open_transfer_window()
   base.wait(lambda:mini.evaluate_js("!!document.querySelector('main')"))
   r=win32gui.GetWindowRect(hwnd);move(((r[0]+r[2])//2,(r[1]+r[3])//2));time.sleep(.3)
   move(far);base.wait(lambda:not win32gui.IsWindowVisible(hwnd),seconds=5)
   assert host.mode=='hidden'
   saved=host.preferences.read_bytes()
   x,y,w,h=dock_rect(area,host.position,side,mini.native._scale,True)
   near=(x+w//2,bounds[1]) if side=='top' else (bounds[0],y+h//2) if side=='left' else (bounds[2]-1,y+h//2)
   move(near);base.wait(lambda:win32gui.IsWindowVisible(hwnd),seconds=4)
   base.wait(lambda:mini.evaluate_js("!!document.querySelector('.top-edge-tab')"))
   assert host.collapsed and host.preferences.read_bytes()==saved
   move(far);base.wait(lambda:not win32gui.IsWindowVisible(hwnd),seconds=4)
   move(near);base.wait(lambda:win32gui.IsWindowVisible(hwnd))
   click('.top-edge-tab');base.wait(lambda:not host.collapsed)
   report['checks'][side+'_physical_leave_hide_edge_reveal_leave_hide_click_expand']=True
  report['result']='PASS'
 except Exception as exc:
  import traceback
  report.update(result='FAIL',error=repr(exc),traceback=traceback.format_exc())
  try:report['state']={'host':host.snapshot(),'visible':bool(win32gui.IsWindowVisible(hwnd)),'rect':win32gui.GetWindowRect(hwnd)}
  except Exception:pass
 finally:
  win32api.SetCursorPos(previous)
  (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
  print(json.dumps(report,ensure_ascii=False),flush=True);main._bridge_lifetime.finish_exit()
base.launch(service,OUT,ready_callback=inspect,title='Bridge physical hide — isolated test',taskbar_apply=lambda *a,**kw:None)
if report.get('result')!='PASS':raise SystemExit(1)
