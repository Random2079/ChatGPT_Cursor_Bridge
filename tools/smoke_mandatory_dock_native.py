"""Real OS mouse drag in own isolated console. No CDP/CLI/user state."""
import sys,json,time,uuid,ctypes
if '--owner-allows-input' not in sys.argv:raise SystemExit('Current owner permission required')
import smoke_transfer_native as base
import win32api,win32gui,win32con
from cli_dispatcher.window_behavior import monitor
OUT=base.ROOT/'work'/('mandatory-dock-native-'+uuid.uuid4().hex[:8]);OUT.mkdir(parents=True);base.OUT=OUT
class Service(base.FakeService):
 def get_auto_transfer_live_state(self):return dict(super().get_auto_transfer_live_state(),observer_ready=True,ordering_status='idle')
report={'mode':'real own WebView2 + Windows mouse drag; fake backend; NO CDP/CLI','checks':{}};service=Service()
def inspect(main):
 if report.get('started'):return
 report['started']=True
 ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4));previous=win32api.GetCursorPos()
 try:
  host=base.apis[0]._window_host;host.open();mini=host.window;hwnd=int(mini.native.Handle.ToInt64())
  base.wait(lambda:mini.evaluate_js("document.querySelector('.mini-agents b')?.textContent==='Main'"))
  assert not mini.evaluate_js("!!document.querySelector('button[aria-label=\"Свернуть\"]')")
  report['checks']['no_return_arrow']=True
  area=monitor(hwnd=hwnd)['Work'];worker=host.worker
  for side in (('left','top','right') if '--complete-flow' in sys.argv else ('left','top','right','centre')):
   host.dragging=True  # Hold auto-hide only during test input preparation.
   host.open();base.wait(lambda:mini.evaluate_js("!!document.querySelector('main')"))
   r=mini.evaluate_js("(()=>{const r=document.querySelector('.mini-label').getBoundingClientRect();return {x:r.x+20,y:r.y+r.height/2,w:innerWidth}})()")
   scale=win32gui.GetClientRect(hwnd)[2]/r['w'];offset=(int(r['x']*scale),int(r['y']*scale))
   x,y=win32gui.ClientToScreen(hwnd,offset);rect=win32gui.GetWindowRect(hwnd);w,h=rect[2]-rect[0],rect[3]-rect[1]
   target={'left':(area[0]+4,area[1]+150),'top':(area[0]+500,area[1]+4),'right':(area[2]-w-4,area[1]+200),'centre':(area[0]+(area[2]-area[0]-w)//2,area[1]+(area[3]-area[1]-h)//2)}[side]
   end=(target[0]+offset[0],target[1]+offset[1])
   win32api.SetCursorPos((x,y));time.sleep(.1)
   actual=win32api.GetCursorPos();assert max(abs(actual[0]-x),abs(actual[1]-y))<=6,'Pointer moved externally: abort'
   hit=win32gui.WindowFromPoint(actual);assert hit==hwnd or win32gui.IsChild(hwnd,hit),repr({'reason':'No owned input target: abort','visible':bool(win32gui.IsWindowVisible(hwnd)),'collapsed':host.collapsed,'hwnd':hwnd,'hit':hit,'point':actual,'rect':win32gui.GetWindowRect(hwnd)})
   win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN,0,0)
   try:
    time.sleep(.25)
    for step in range(1,11):
     win32api.SetCursorPos((x+int((end[0]-x)*step/10),y+int((end[1]-y)*step/10)));time.sleep(.05)
   finally:win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP,0,0)
   expected='top' if side=='centre' else side
   base.wait(lambda:host.side==expected and host.docked and not host.dragging)
   def snapped():
    r=win32gui.GetWindowRect(hwnd)
    return (r[0]==area[0] if expected=='left' else r[1]==area[1] if expected=='top' else r[2]==area[2]) and host.position==r[:2]
   base.wait(snapped)
   assert host.worker is worker and len(base.created)==2
   report['checks'][side+'_physical_drop_snaps_and_saves']=True
   if '--complete-flow' in sys.argv:
    assert host.collapsed and not win32gui.IsWindowVisible(hwnd),'Drop must hide the expanded console'
    far=(area[0]+(area[2]-area[0])//2,area[3]-30);win32api.SetCursorPos(far);time.sleep(.7)
    assert not win32gui.IsWindowVisible(hwnd)
    bounds=monitor(hwnd=hwnd)['Monitor']
    near=(area[0]+(area[2]-area[0])*3//4,bounds[1]) if expected=='top' else (bounds[0],area[1]+(area[3]-area[1])*3//4) if expected=='left' else (bounds[2]-1,area[1]+(area[3]-area[1])*3//4)
    foreground=win32gui.GetForegroundWindow();win32api.SetCursorPos(near)
    base.wait(lambda:win32gui.IsWindowVisible(hwnd))
    base.wait(lambda:mini.evaluate_js("!!document.querySelector('.top-edge-tab')"))
    assert host.collapsed and win32gui.GetForegroundWindow()==foreground
    tr=mini.evaluate_js("(()=>{const r=document.querySelector('.top-edge-tab').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2,w:innerWidth}})()")
    ts=win32gui.GetClientRect(hwnd)[2]/tr['w'];tp=win32gui.ClientToScreen(hwnd,(int(tr['x']*ts),int(tr['y']*ts)))
    win32api.SetCursorPos(tp);time.sleep(.1)
    hit=win32gui.WindowFromPoint(tp);assert hit==hwnd or win32gui.IsChild(hwnd,hit)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN,0,0);time.sleep(.08);win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP,0,0)
    base.wait(lambda:not host.collapsed);base.wait(lambda:mini.evaluate_js("!!document.querySelector('main')"))
    win32api.SetCursorPos(far)
    base.wait(lambda:host.collapsed and not win32gui.IsWindowVisible(hwnd),seconds=5)
    report['checks'][side+'_drop_hides_edge_click_reopens_leave_hides']=True
  report['result']='PASS'
 except Exception as exc:
  import traceback
  report.update(result='FAIL',error=repr(exc),traceback=traceback.format_exc())
 finally:
  win32api.SetCursorPos(previous)
  (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
  print(json.dumps(report,ensure_ascii=False),flush=True);main._bridge_lifetime.finish_exit()
base.launch(service,OUT,ready_callback=inspect,title='Bridge mandatory dock — isolated test',taskbar_apply=lambda *a,**kw:None)
if report.get('result')!='PASS':raise SystemExit(1)
