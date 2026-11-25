"""Owner-operated isolated acceptance. This script NEVER moves/clicks the mouse."""
import sys,time,json,uuid
if '--owner-manual-test' not in sys.argv:raise SystemExit('Current owner consent required')
import smoke_transfer_native as base
import win32gui
from cli_dispatcher.window_behavior import on_ui,monitor,handle_zone,pixels
from cli_dispatcher.desktop_service import DesktopApi
from cli_dispatcher.transfer_window import TransferWindowHost
OUT=base.ROOT/'work'/('manual-hide-'+uuid.uuid4().hex[:8]);OUT.mkdir(parents=True);base.OUT=OUT
events=[]
def watch(cls,name):
 original=getattr(cls,name)
 def call(self,*args,**kw):
  result=original(self,*args,**kw);events.append((name,time.monotonic()));return result
 setattr(cls,name,call)
for method in ('collapse_transfer_window','hide_transfer_window'):watch(DesktopApi,method)
watch(TransferWindowHost,'auto_hide')
class Service(base.FakeService):
 def get_auto_transfer_live_state(self):return dict(super().get_auto_transfer_live_state(),observer_ready=True,ordering_status='idle')
service=Service();report={'mode':'OWNER physical mouse only; passive window observation; fake backend; no injected input/CDP/CLI','checks':{}}
def inspect(main):
 if report.get('started'):return
 report['started']=True
 try:
  import win32api
  host=base.apis[0]._window_host
  with pixels():a=monitor(hwnd=int(main.native.Handle.ToInt64()))['Work'];scale=main.native._scale
  host.docked=True;host.side='right';host.position=(a[2]-int(330*scale),a[1]+(a[3]-a[1]-int(420*scale))//2)
  host.open();mini=host.window;hwnd=int(mini.native.Handle.ToInt64())
  base.wait(lambda:mini.evaluate_js("document.querySelector('.mini-agents b')?.textContent==='Main'"))
  mini.evaluate_js("document.querySelector('.mini-label').firstChild.textContent='Bridge · ТЕСТ';document.querySelector('.mini-project code').textContent='Ручная проверка, без отправок'")
  main.hide();end=time.monotonic()+90
  print('MANUAL TEST READY: right edge centre. Fold -> move away -> edge -> click -> move away -> edge -> click X.',flush=True)
  while time.monotonic()<end:
   with pixels():
    pos=win32api.GetCursorPos();m=monitor(hwnd=hwnd)
    near=handle_zone(pos,m['Monitor'],m['Work'],host.position,host.side,mini.native._scale)
    visible=bool(win32gui.IsWindowVisible(hwnd));collapsed=host.collapsed
   if collapsed and not visible and not near:
    report['checks']['owner_hidden_far_no_panel_no_handle']=True
    if report['checks'].get('owner_hover_reveals_handle'):report['checks']['owner_handle_leave_hidden']=True
   if collapsed and visible and near:report['checks']['owner_hover_reveals_handle']=True
   if report['checks'].get('owner_hover_reveals_handle') and visible and not collapsed:report['checks']['owner_click_reopens_panel']=True
   for method,label in [('collapse_transfer_window','owner_fold_button'),('hide_transfer_window','owner_close_button'),('auto_hide','owner_panel_leave_auto_hide')]:
    if any(e[0]==method for e in events):report['checks'][label]=True
   if len(report['checks'])>=7:report['result']='PASS';break
   time.sleep(.1)
  else:report['result']='NOT_COMPLETED'
 except Exception as exc:
  import traceback
  report.update(result='FAIL',error=repr(exc),traceback=traceback.format_exc())
 finally:
  report['events']=[x[0] for x in events]
  (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
  print(json.dumps(report,ensure_ascii=False),flush=True);main._bridge_lifetime.finish_exit()
base.launch(service,OUT,ready_callback=inspect,title='Bridge manual acceptance — ТЕСТ',taskbar_apply=lambda *a,**kw:None)
