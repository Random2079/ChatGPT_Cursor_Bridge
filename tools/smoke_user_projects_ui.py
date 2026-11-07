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
from cli_dispatcher.desktop_r3 import make_r3_service
import hashlib
from cli_dispatcher.live_send_auth import disarm_live_send,is_live_send_armed
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.task_authorization import scoped_readiness
from desktop_fixture_main import launch
import webview

OUT=ROOT/'work'/('user-projects-ui-'+uuid.uuid4().hex[:8])
OUT.mkdir(parents=True)
sandbox=ensure_sandbox_root(OUT/'sandbox')
original=create_fixture(OUT/'originals')
(original/'AGENTS.md').write_text('Preserve existing behaviour. Run local checks.',encoding='utf-8')
original_bytes={f.name:f.read_bytes() for f in original.iterdir() if f.is_file()}
p=None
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
s=make_r3_service(sandbox,pin='offline-pin',provider_factory=factory,readiness_probe=evidence)
s.supports_task_permissions=True  # Only the transport is fake; production service/guards/gates.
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
def fill(window,selector,value):
 window.evaluate_js("(() => {const e=document.querySelector("+json.dumps(selector)+");if(!e)throw Error('Missing input');const proto=e.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(e,"+json.dumps(value)+");e.dispatchEvent(new Event('input',{bubbles:true}));})()")

def drive(window):
 global p
 try:
  wait(lambda:button(window,'Добавить копию')['count']==1)
  assert not s.get_snapshot()['selected']
  assert window.evaluate_js("document.querySelector('#goal')===null")
  assert button(window,'+ Новая задача')['disabled']
  report['no_implicit_demo']=True
  fill(window,'#add-path',str(original))
  click(window,'Добавить копию')
  wait(lambda:not s.busy and bool(s.get_snapshot()['selected']))
  pid=s.get_snapshot()['selected'];p=s.projects[pid]
  wait(lambda:window.evaluate_js("document.querySelector('main h1')?.innerText")==original.name)
  assert s.catalog.binding_for(str(p)).source_origin==str(original)
  report['project_registered_as_copy']=True
  click(window,'+ Новая задача')
  wait(lambda:s.operation is None)
  wait(lambda:window.evaluate_js("!!document.querySelector('#goal')&&!document.querySelector('#goal').disabled"))
  assert window.evaluate_js("document.querySelector('#goal').value")==''
  fill(window,'#goal','Изменить только выбранный проект и проверить результат')
  click(window,'Сохранить черновик')
  wait(lambda:button(window,'Подготовить запуск')['count']==1)
  click(window,'Подготовить запуск')
  wait(lambda:button(window,'Разрешить и запустить')==dict(count=1,disabled=False))
  assert s.preview.project==str(p) and 'AGENTS.md' in s.preview.payload
  assert window.evaluate_js("document.querySelector('.preview-project h2').innerText")==original.name
  report['named_preview_and_instructions']=True
  click(window,'Разрешить и запустить')
  wait(lambda:s.get_snapshot()['execution_plan'])
  wait(lambda:button(window,'Одобрить план и запустить')['count']==1)
  assert chrome.calls==1 and cursor.calls==0 and not is_live_send_armed()
  click(window,'Остановить');wait(lambda:not s.busy)
  task_id=s.current_task
  assert s.task_authorization is None and grants[0].revoked
  click(window,'В архив');wait(lambda:s.store.get(task_id).archived)
  click(window,'Убрать проект в архив')
  wait(lambda:not s.get_snapshot()['selected'])
  wait(lambda:window.evaluate_js("[...document.querySelectorAll('summary')].some(e=>e.textContent.startsWith('Архив проектов'))"))
  window.evaluate_js("(() => {const e=[...document.querySelectorAll('summary')].find(e=>e.textContent.startsWith('Архив проектов'));if(!e)throw Error('archive not visible');e.click();})()")
  click(window,'Восстановить проект')
  wait(lambda:not s.catalog.binding_for(str(p)).archived)
  wait(lambda:window.evaluate_js("[...document.querySelectorAll('button.project b')].some(e=>e.innerText==="+json.dumps(original.name)+")"))
  window.evaluate_js("(() => {const b=[...document.querySelectorAll('button.project')].find(b=>b.querySelector('b')?.innerText==="+json.dumps(original.name)+");if(!b)throw Error('project not visible');b.click();})()")
  wait(lambda:s.get_snapshot()['selected']==pid)
  assert s.store.get(task_id).archived and p.is_dir()
  assert {f.name:f.read_bytes() for f in original.iterdir() if f.is_file()}==original_bytes
  report.update(archive_restore=True,source_unchanged=True,selected=pid,task_id=task_id,copy_path=str(p))
  report['pass']=True
 except Exception as exc:
  report['pass']=False;report['error']=repr(exc)
  report['ui_body']=window.evaluate_js('document.body.innerText')
 finally:
  if s.busy:s.stop_task(s.operation);wait(lambda:not s.busy)
  report['fake_chrome_calls']=chrome.calls;report['fake_cursor_calls']=cursor.calls
  report['process_armed']=is_live_send_armed()
  (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
  window.destroy()

launch(s,sandbox,ready_callback=drive,title='Bridge — проекты и задачи (offline UI smoke)',taskbar_apply=lambda *a,**kw:None)
if report.get('pass'):
 reopened=make_r3_service(sandbox,pin='offline-pin',provider_factory=factory,readiness_probe=evidence)
 try:
  report['restart_preserved']=(reopened.get_snapshot()['selected']==report['selected'] and reopened.store.get(report['task_id']).archived)
  report['pass']=report['restart_preserved']
 finally:reopened.close()
 (OUT/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(str(OUT/'result.json'))
print(json.dumps(report,ensure_ascii=False))
raise SystemExit(0 if report.get('pass') else 1)
