"""Real WinForms/WebView2 window acceptance; synthetic chats, no CDP or agents.

Uses production launcher/window host/React and Win32 observations. Never attaches
to a running Bridge, browser, user state, clipboard, journal or working projects.
"""
import json
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'work'/('mini-native-'+uuid.uuid4().hex[:8]);OUT.mkdir(parents=True)
import webview
import win32gui, win32con
from desktop_fixture_main import launch
from cli_dispatcher.transfer_window import TransferWindowHost
import bridge.cdp.launch
bridge.cdp.launch.stop_owned_bridge_chrome=lambda **_:None

class FakeService:
    is_fixture=False;busy=False;acp_pair=None;auto_transfer_live=None;operation='';_connection_trace=None
    def __init__(self):
        self.data_dir=OUT/'state';self.pin='main';self.completed=False;self.connect_calls=[];self.events=SimpleNamespace(append=lambda *a,**kw:None)
        self.auto_chat_catalog=SimpleNamespace(data={'chats':{'main':{'title':'Main'},'second':{'title':'Second'}}})
        self.auto_transfer_binding={}
    def get_snapshot(self):return dict(backend_ok=True,fixture=False,mode='real',projects=[],tasks=[],selected='',busy=False,readiness='disarmed')
    def get_events(self,*_):return []
    def _resolve_acp_project(self):return 'C:/disposable-copy'
    def get_auto_transfer_live_state(self):
        return dict(state='complete' if self.completed else 'observing',return_text='SYNTHETIC SAVED ANSWER' if self.completed else '',cursor_transport='acp',gpt_pin=self.pin,confirmed_gpt_pin=self.pin,
            opened_gpt_target_id='target-'+self.pin,gpt_target_id='target-'+self.pin,observing=True,source_ready=True,
            baseline_required=False,preview=None,selected_gpt_key='gpt:'+self.pin+':target-'+self.pin,selected_cursor_key='')
    def list_auto_transfer_chats(self,*_):
        return dict(gpt=[dict(key='gpt:'+p+':target-'+p,pin=p,title=t,target_id='target-'+p,available=True,state='available')
            for p,t in [('main','Main'),('second','Second')]],cursor=[],errors=[],selected=dict(gpt_key='gpt:'+self.pin+':target-'+self.pin,cursor_key=''))
    def auto_connect_auto_transfer_chats(self,key,*_):
        assert key in ('gpt:main:target-main','gpt:second:target-second')
        self.connect_calls.append(key);self.pin=key.split(':')[1]
        return self.get_auto_transfer_live_state()
    def close(self):pass
    def __getattr__(self,name):raise AssertionError('Forbidden offline service call: '+name)

service=FakeService();created=[];apis=[];real_create=webview.create_window
def create(title,*args,**kwargs):
    if not created:kwargs.update(focus=False,x=20,y=20)
    w=real_create(title,*args,**kwargs);created.append(w);apis.append(kwargs['js_api']);return w
webview.create_window=create
report={'mode':'real WebView2, synthetic backend/chats, NO Live','checks':{}}
import threading
inspect_once=threading.Event()

def wait(fn,seconds=25):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        value=fn()
        if value:return value
        time.sleep(.1)
    raise AssertionError('Timed out waiting for native UI condition')

def click(window,label):
    code='(()=>{const b=[...document.querySelectorAll("button")].find(x=>x.textContent.trim()==='+json.dumps(label)+');if(!b||b.disabled)return false;b.click();return true})()'
    wait(lambda:window.evaluate_js(code))

def screenshot(window):
    import win32ui
    import ctypes
    from PIL import Image
    hwnd=int(window.native.Handle.ToInt64());left,top,right,bottom=win32gui.GetWindowRect(hwnd)
    dc=win32gui.GetWindowDC(hwnd);src=win32ui.CreateDCFromHandle(dc);mem=src.CreateCompatibleDC()
    bmp=win32ui.CreateBitmap();bmp.CreateCompatibleBitmap(src,right-left,bottom-top);mem.SelectObject(bmp)
    ok=ctypes.windll.user32.PrintWindow(hwnd,mem.GetSafeHdc(),2)
    image=Image.frombuffer('RGB',(right-left,bottom-top),bmp.GetBitmapBits(True),'raw','BGRX',0,1)
    image.save(OUT/'mini.png')
    win32gui.DeleteObject(bmp.GetHandle());mem.DeleteDC();src.DeleteDC();win32gui.ReleaseDC(hwnd,dc)
    report['screenshot']=dict(path=str(OUT/'mini.png'),PrintWindow=bool(ok))

def inspect(main):
    if inspect_once.is_set():return
    inspect_once.set()
    try:
        api=apis[0];host=api._window_host
        before=win32gui.GetForegroundWindow()
        assert api.open_transfer_window()['ok']
        mini=host.window
        report['step']='loading mini'
        wait(lambda:mini.events.loaded.is_set())
        report['step']='read Main title'
        wait(lambda:mini.evaluate_js('document.body.innerText.includes("Main")'))
        hwnd=int(mini.native.Handle.ToInt64())
        style=win32gui.GetWindowLong(hwnd,win32con.GWL_STYLE)
        report['native']=dict(hwnd=hwnd,owner=win32gui.GetWindow(hwnd,win32con.GW_OWNER),style=style,
            exstyle=win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE))
        assert report['native']['owner']==0 and not style & win32con.WS_CHILD
        from win32com.propsys import propsys, pscon
        store=propsys.SHGetPropertyStoreForWindow(hwnd,propsys.IID_IPropertyStore)
        appid=store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue()
        report['native']['taskbar_id_read']=str(appid)
        assert appid=='Yan.DS.BridgeMain.TransferMini'
        report['native']['taskbar_id']=appid
        assert not style & win32con.WS_CAPTION
        report['checks']['top_level_no_caption']=True
        counts=mini.evaluate_js('Object.fromEntries(["Поверх всех окон","Свернуть","Скрыть мини-окно"].map(n=>[n,document.querySelectorAll(`button[aria-label="${n}"]`).length]))')
        assert all(v==1 for v in counts.values());report['checks']['one_control_set']=counts
        main.minimize();time.sleep(.6)
        assert win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd)
        main.hide();time.sleep(.3)
        assert win32gui.IsWindowVisible(hwnd)
        report['checks']['survives_main_minimize_hide']=True
        assert not win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)&win32con.WS_EX_TOPMOST
        click(mini,'📌');wait(lambda:win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)&win32con.WS_EX_TOPMOST)
        wait(lambda:host.preferences.is_file())
        assert json.loads(host.preferences.read_text())['topmost'] is True
        assert TransferWindowHost(service,lambda:None,preferences=host.preferences).topmost
        report['checks']['pin_on_native_persisted']=True
        wait(lambda:mini.evaluate_js("document.querySelector('button[aria-pressed]').getAttribute('aria-pressed')==='true'"))
        click(mini,'📌');wait(lambda:not win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)&win32con.WS_EX_TOPMOST)
        report['checks']['pin_off_native']=True
        pos=win32gui.GetWindowRect(hwnd)
        mini.evaluate_js('document.querySelector(".mini-drag").dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowRight",bubbles:true}))')
        wait(lambda:win32gui.GetWindowRect(hwnd)[0]!=pos[0]);report['checks']['keyboard_move_native']=True
        pos=win32gui.GetWindowRect(hwnd)
        mini.evaluate_js('(()=>{const h=document.querySelector(".mini-drag");h.dispatchEvent(new MouseEvent("mousedown",{clientX:20,clientY:15,screenX:600,screenY:300,bubbles:true}));window.dispatchEvent(new MouseEvent("mousemove",{screenX:700,screenY:400,bubbles:true}));window.dispatchEvent(new MouseEvent("mouseup",{bubbles:true}));})()')
        wait(lambda:win32gui.GetWindowRect(hwnd)!=pos);report['checks']['drag_handler_moves_native']=True
        mini.minimize();wait(lambda:win32gui.IsIconic(hwnd));main.hide()
        api.open_transfer_window();wait(lambda:not win32gui.IsIconic(hwnd))
        assert host.window is mini;report['checks']['independent_minimize_restore']=True
        click(mini,'×')
        wait(lambda:not win32gui.IsWindowVisible(hwnd));api.open_transfer_window()
        wait(lambda:win32gui.IsWindowVisible(hwnd));assert host.window is mini
        report['checks']['hide_reopen_same_hwnd']=True
        win32gui.PostMessage(hwnd,win32con.WM_CLOSE,0,0)
        wait(lambda:not win32gui.IsWindowVisible(hwnd));api.open_transfer_window()
        wait(lambda:win32gui.IsWindowVisible(hwnd));assert host.window is mini
        report['checks']['native_close_hides_without_destroy']=True
        report['foreground_explicit_actions']=dict(before=before,after=win32gui.GetForegroundWindow())
        # Explicit show/restore is a user action; test idle/completion separately.
        before=win32gui.GetForegroundWindow();service.completed=True;host.poll_once();time.sleep(.5)
        report['checks']['no_unrequested_foreground_change']=win32gui.GetForegroundWindow()==before
        assert report['checks']['no_unrequested_foreground_change']
        wait(lambda:mini.evaluate_js('document.body.innerText.includes("Завершено")'))
        visible=mini.evaluate_js("""(()=>{const names=['Ответ агента','Скопировать отчёт'];return names.every(n=>{const b=[...document.querySelectorAll('button')].find(x=>x.textContent.trim()===n);const r=b.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight})})()""")
        assert visible;report['checks']['actions_visible_without_scroll']=True
        screenshot(mini)
        click(mini,'Сменить чат')
        wait(lambda:main.evaluate_js("!!document.querySelector('dialog select')"))
        main_hwnd=int(main.native.Handle.ToInt64())
        wait(lambda:win32gui.GetForegroundWindow()==main_hwnd)
        before_idle=win32gui.GetForegroundWindow();host.poll_once();time.sleep(.4)
        assert win32gui.GetForegroundWindow()==before_idle
        report['checks']['background_poll_does_not_activate_mini']=True
        main.evaluate_js("""(()=>{const e=document.querySelector('dialog select');e.value='gpt:second:target-second';e.dispatchEvent(new Event('change',{bubbles:true}));})()""")
        wait(lambda:service.pin=='second');wait(lambda:mini.evaluate_js('document.body.innerText.includes("Second")'))
        assert len(created)==2 and host.worker.is_alive()
        report['checks']['real_webview_picker_synthetic_chats']=True
        report['connect_calls']=service.connect_calls
        report['result']='PASS'
    except Exception as exc:
        report['result']='FAIL';report['error']=repr(exc)
        try:report['view']=dict(url=mini.real_url,body=mini.evaluate_js('document.body.innerText'),state=host.snapshot())
        except Exception:pass
    finally:
        (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False),flush=True)
        main._bridge_lifetime.finish_exit()

if __name__=='__main__':
    launch(service,OUT,ready_callback=inspect,title='Bridge native smoke — OFFLINE',taskbar_apply=lambda *a,**kw:None)
    if report.get('result')!='PASS':raise SystemExit(1)
