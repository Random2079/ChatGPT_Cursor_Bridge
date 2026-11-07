"""Native React/WebView2 smoke with real service/guards, OFFLINE transports only.
No Chrome, Cursor CLI, ARM or network is called. Uses a fresh disposable Git fixture.
"""
import json
import sys
import threading
import time
import uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from cli_dispatcher.desktop_fixture import create_fixture,fixture_command
from cli_dispatcher.desktop_r2 import ensure_sandbox_root,LiveSendGuardProvider
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.live_send_auth import disarm_live_send,is_live_send_armed
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.task_authorization import scoped_readiness
from desktop_fixture_main import launch
import webview

OUT=ROOT/'work'/('launch-consent-ui-'+uuid.uuid4().hex[:8])
OUT.mkdir(parents=True)
sandbox=ensure_sandbox_root(OUT/'sandbox')
p=create_fixture(sandbox/'projects')
report={'model_sends':0,'ui':[],'transport':'OFFLINE fake only; real React/WebView2 and Python service'}
blocked=False

def evidence():
 return dict(status='blocked' if blocked else 'disarmed',ready=False,live_send_armed=False,
  blockers=['live_send_disarmed']+(['legacy_sessions_blocked'] if blocked else []),
  backend_ok=True,cdp={'cdp_ok':True},pin_open=True,chat={'authorized':True},
  cursor_available=True,legacy_guard={'ok':True,'blocked':blocked})

class FakeChrome:
 reply_timeout=10
 def __init__(self):self.calls=0
 def send(self,prompt,**kw):
  self.calls+=1
  return TurnResult(json.dumps(dict(action='execute',instruction='Set result.txt to ready',reason='offline smoke',
   plan=dict(summary='Проверить UI без реальных отправок',steps=['Изменить только тестовый файл','Проверить результат'],
   files=['result.txt'],change_size='large',requires_approval=False))),session_id='offline-pin',outcome='ok')
 def stop(self):pass
class FakeCursor:
 reply_timeout=10
 def __init__(self):self.calls=0
 def execute(self,*a,**kw):
  self.calls+=1
  raise AssertionError('This UI smoke must stop before Cursor even in offline mode')
 def stop(self):pass
chrome,cursor=FakeChrome(),FakeCursor()
grants=[]
def factory(project,*,authorization=None):
 assert authorization is not None and project==p
 grants.append(authorization)
 check=lambda:scoped_readiness(evidence(),authorization,project=p,pin='offline-pin')
 return (LiveSendGuardProvider(chrome,readiness_check=check,pin='offline-pin',project=p,
          authorization=authorization,sessions_path=OUT/'legacy.json'),
         LiveSendGuardProvider(cursor,readiness_check=check,project=p,authorization=authorization))

disarm_live_send()
s=DesktopService(sandbox/'state',[p],factory,fixture_command(),sandbox_root=sandbox,
 is_fixture=False,chrome_session_id='offline-pin',readiness_probe=evidence,readiness_guard=evidence,
 allowed_paths=['result.txt'],default_goal='Проверить согласие на задачу без реальных отправок',supports_task_permissions=True)
original_create=webview.create_window
def minimized_window(*a,**kw):
 kw.update(focus=False,minimized=True)
 return original_create(*a,**kw)
webview.create_window=minimized_window

def wait(test,seconds=15):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  value=test()
  if value:return value
  time.sleep(.08)
 raise AssertionError('UI condition timed out')
def button(window,label):
 return window.evaluate_js("(() => {const b=[...document.querySelectorAll('button')].filter(b=>b.innerText.trim()==="+json.dumps(label)+");return {count:b.length,disabled:b.length===1?b[0].disabled:true}})()")
def click(window,label):
 wait(lambda:button(window,label)==dict(count=1,disabled=False))
 window.evaluate_js("(() => {const b=[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==="+json.dumps(label)+");if(!b||b.disabled)throw Error('unavailable');b.click();})()")
 report['ui'].append({'DOM_click':label})
def drive(window):
 global blocked
 try:
  wait(lambda:button(window,'Подготовить контекст')['count']==1)
  assert window.evaluate_js("document.querySelector('header strong').innerText") == 'Bridge · основной'
  report['main_version_label']=True
  assert s.task_authorization is None and not is_live_send_armed()
  click(window,'Подготовить контекст')
  wait(lambda:button(window,'Разрешить и запустить')==dict(count=1,disabled=False))
  assert chrome.calls==cursor.calls==0 and s.task_authorization is None
  report['preview_disarmed_enabled']=True
  click(window,'Разрешить и запустить')
  wait(lambda:s.get_snapshot()['execution_plan'])
  wait(lambda:button(window,'Одобрить план и запустить')['count']==1)
  assert len(grants)==1 and chrome.calls==1 and cursor.calls==0 and not is_live_send_armed()
  report['separate_plan_approval_visible']=True
  click(window,'Остановить')
  wait(lambda:not s.busy)
  assert grants[0].revoked and s.task_authorization is None and cursor.calls==0
  report['stop_revoked']=True
  blocked=True
  click(window,'Подготовить контекст')
  wait(lambda:button(window,'Разрешить и запустить')==dict(count=1,disabled=True))
  body=window.evaluate_js('document.body.innerText')
  assert 'Результат предыдущей отправки не подтверждён' in body
  assert 'Открыть журнал' in body
  report['additional_blocker_visible']=True
  report['permission_after_stop']=s.get_snapshot()['task_permission']
  report['pass']=True
 except Exception as exc:
  report['pass']=False;report['error']=repr(exc)
 finally:
  if s.busy:
   s.stop_task(s.operation);wait(lambda:not s.busy)
  report['fake_chrome_calls']=chrome.calls;report['fake_cursor_calls']=cursor.calls
  report['process_armed']=is_live_send_armed()
  (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
  window.destroy()

launch(s,sandbox,ready_callback=drive,title='Bridge consent offline UI smoke',taskbar_apply=lambda *a,**kw:None)
print(str(OUT/'result.json'))
print(json.dumps(report,ensure_ascii=False))
raise SystemExit(0 if report.get('pass') else 1)
