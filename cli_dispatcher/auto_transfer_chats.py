"""Saved links + public CDP targets/DOM only. Never account/internal HTTP APIs."""
from copy import deepcopy
from contextlib import contextmanager, ExitStack
import json
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit

from bridge.cdp.client import SyncCdp, browser_ws_url, list_targets
from bridge.cdp.background import background_page
from bridge.cdp.discover import ChatTarget, discover_chatgpt_sidebar, list_chatgpt_chats, list_cursor_workbenches
from bridge.cdp.launch import BRIDGE_CHROME_PROFILE, owns_bridge_chrome_endpoint, start_bridge_chrome
from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.auto_transfer_dom import snapshot_js


class ChatUnavailable(ValueError):
    def __init__(self,state,message):
        self.state=state
        super().__init__(message)


def chat_link(value):
    if not isinstance(value,str) or len(value)>500:
        raise ValueError('Вставьте ссылку https://chatgpt.com/c/ID')
    raw=value.strip()
    if any(ord(c)<33 or ord(c)==127 for c in raw):
        raise ValueError('Ссылка содержит управляющие символы/пробелы')
    url=urlsplit(raw)
    if (url.scheme!='https' or url.netloc not in ('chatgpt.com','chat.openai.com')
            or url.query or url.fragment or not re.fullmatch(r'/c/[A-Za-z0-9_-]{1,128}/?',url.path)):
        raise ValueError('Нужна HTTPS-ссылка ChatGPT /c/ID без параметров; share/API/чужие сайты не поддержаны')
    pin=url.path.strip('/').split('/')[1]
    return pin,'https://chatgpt.com/c/'+pin


CURSOR_LIST_JS=r"""(()=>{
 const visible=e=>{if(!e.getClientRects().length)return false;for(let n=e;n;n=n.parentElement){const s=getComputedStyle(n);if(n.hidden||n.hasAttribute('data-keep-alive-hidden')||n.hasAttribute('inert')||n.getAttribute('aria-hidden')==='true'||s.display==='none'||s.visibility==='hidden'||s.opacity==='0')return false;}return true;};
 const side='[data-chat-surface="side"],[data-chat-type="side"],[data-testid="side-chat"],[aria-label="Side Chat"],.side-chat,.sidechat';
 const shells=[...document.querySelectorAll('.agent-panel-conversation-shell[data-glass-agent-id]')].filter(e=>!e.closest(side));
 const active=shells.filter(visible).map(e=>e.getAttribute('data-glass-agent-id'));
 const cached=shells.filter(e=>e.closest('[data-keep-alive-hidden]')).map(e=>e.getAttribute('data-glass-agent-id'));
 const rows=[...document.querySelectorAll('[data-sidebar-file-drop-agent-id]')].filter(visible).map(e=>({
   pin:e.getAttribute('data-sidebar-file-drop-agent-id'),title:(e.getAttribute('aria-label')||e.innerText||'').trim().split('\n')[0].slice(0,120)}));
 return {rows,active,cached};})()"""


class AutoChatCatalog:
    def __init__(self,path:Path,*,sessions_paths=()):
        self.path,self.sessions_paths=path,tuple(sessions_paths)
        self.lock=threading.RLock()
        self.data=json.loads(path.read_text(encoding='utf-8')) if path.is_file() else dict(version=1,chats={},open_receipts={})
        if (self.data.get('version')!=1 or not isinstance(self.data.get('chats'),dict)
                or not isinstance(self.data.get('open_receipts'),dict)):
            raise ValueError('Повреждён список чатов. Автоматический сброс запрещён.')
        self.data.setdefault('selection',{})
        owned=self.data.get('service_tab')
        if owned is not None and (not isinstance(owned,dict) or owned.get('state') not in ('owned','unconfirmed')
                or owned.get('target_id') is not None and not isinstance(owned.get('target_id'),str)):
            raise ValueError('Повреждено владение служебной вкладкой; сброс запрещён')
        if not isinstance(self.data['selection'],dict) or any(not isinstance(v,str) for v in self.data['selection'].values()):
            raise ValueError('Повреждён сохранённый выбор чатов')
        for pin,item in self.data['chats'].items():
            if not isinstance(item,dict) or chat_link(item.get('url'))[0]!=pin or not isinstance(item.get('title'),str):
                raise ValueError('Повреждена сохранённая ссылка чата')
        self.opened=[]
        self.cursor=[]
        self.errors=[]
        self.chrome_available=False
        self._owned_browser_ws=None
        self._last_refresh=0.0
        self._refresh_guard=threading.Lock()
        self._last_browser_start=-1000.0
        self.chat_states={}
        self._read_stack=None
        self._read_clients={}

    @contextmanager
    def _read_scope(self):
        """One operation, one page connection/lease; never cache DOM or grants."""
        if self._read_stack is not None:
            yield
            return
        with ExitStack() as stack:
            self._read_stack=stack
            self._read_clients={}
            try:yield
            finally:
                self._read_stack=None
                self._read_clients={}

    def _scope_client(self,target):
        if self._read_stack is None:return None
        key=(self._owned_browser_ws,target.target_id,target.ws_url)
        if key not in self._read_clients:
            client=SyncCdp(target.ws_url,enable_runtime=False)
            self._read_stack.callback(client.close)
            self._read_stack.enter_context(background_page(client))
            self._read_clients[key]=client
        return self._read_clients[key]

    def _read_target(self,target):
        client=self._scope_client(target)
        return self._probe(target,client=client) if client is not None else self._probe(target)

    def ensure_profile(self):
        try:ws=browser_ws_url(9222)
        except Exception as exc:raise ChatUnavailable('disconnected','Chrome Bridge :9222 отключён') from exc
        if ws!=self._owned_browser_ws:
            if not owns_bridge_chrome_endpoint(9222,BRIDGE_CHROME_PROFILE):
                raise ChatUnavailable('error','CDP :9222 принадлежит другому профилю. Его чаты не читались.')
            self._owned_browser_ws=ws

    def refresh_auto(self, *, include_cursor=True):
        if time.monotonic()-self._last_refresh<5 or not self._refresh_guard.acquire(blocking=False):
            return self.view()
        try:return self.refresh(include_cursor=include_cursor)
        finally:
            self._last_refresh=time.monotonic()
            self._refresh_guard.release()

    def _save(self):
        write_state(self.path,json.dumps(self.data,ensure_ascii=False,indent=2))

    def remember(self,url,title=''):
        with self.lock:
            pin,url=chat_link(url)
            if not isinstance(title,str) or len(title)>200:
                raise ValueError('Название слишком длинное')
            old=self.data['chats'].get(pin,{})
            name=' '.join(title.split())[:120] or old.get('title') or 'Чат '+pin[:12]
            self.data['chats'][pin]=dict(old,pin=pin,url=url,title=name,owner_named=bool(title.strip()) or old.get('owner_named',False))
            if self.data['selection'].get('gpt_pin')!=pin:
                self.data['selection'].pop('gpt_target_id',None)
            self.data['selection'].update(gpt_pin=pin)
            # A remembered link is a UI preference, never permission or auto-connect.
            self._save()
            return pin

    def view(self):
        with self.lock:
            gpt=[]
            owned=self.data.get('service_tab') or {}
            for pin,item in self.data['chats'].items():
                if item.get('picker_hidden') is True:continue
                tabs=[t for t in self.opened if chat_link(t.url)[0]==pin]
                tab=next((t for t in tabs if t.target_id==owned.get('target_id') and owned.get('browser_ws')==self._owned_browser_ws),None)
                gpt.append(dict(item,key='gpt:'+pin+(':'+tab.target_id if tab else ''),target_id=tab.target_id if tab else None,
                    status='Служебная вкладка' if tab else 'Доступен' if self.chrome_available else 'Сохранён · CDP недоступен',
                    available=self.chrome_available,state='available' if tab else 'closed' if self.chrome_available else 'disconnected'))
                if tab and tab.target_id in self.chat_states:gpt[-1].update(self.chat_states[tab.target_id])
            selection=self.data['selection'];cursor=deepcopy(self.cursor)
            def restore(choices,pin,target_id):
                matches=[c for c in choices if c['pin']==pin]
                exact=[c for c in matches if c.get('target_id')==target_id]
                return exact[0]['key'] if len(exact)==1 else matches[0]['key'] if len(matches)==1 else ''
            cursor_pin=selection.get('cursor_pin')
            if cursor_pin and not any(c['pin']==cursor_pin for c in cursor):
                target=selection.get('cursor_target_id','')
                cursor.append(dict(key='cursor-chat:'+target+':'+cursor_pin,pin=cursor_pin,target_id=target,
                    title=selection.get('cursor_title') or cursor_pin,status='Сохранён · CDP/чат недоступен',available=False))
            chosen=dict(gpt_key=restore(gpt,selection.get('gpt_pin'),selection.get('gpt_target_id')),
                        cursor_key=restore(cursor,cursor_pin,selection.get('cursor_target_id')))
            return dict(gpt=gpt,cursor=cursor,selected=chosen,errors=list(self.errors),chrome_available=self.chrome_available)

    def refresh(self, *, include_cursor=True):
        with self.lock:
            before=json.dumps(self.data,sort_keys=True)
            self.errors=[];self.opened=[];self.cursor=[];self.chrome_available=False
            refs=[]
            for path in self.sessions_paths:
                if not Path(path).is_file():continue
                try:
                    raw=json.loads(Path(path).read_text(encoding='utf-8'))
                    for c in raw.get('chats',[]):
                        if c.get('provider')=='Chrome GPT' or c.get('key')=='Chrome GPT':
                            pin=c.get('session_id')
                            if isinstance(pin,str):refs.append(('https://chatgpt.com/c/'+pin,c.get('title','')))
                except (ValueError,TypeError,AttributeError,OSError):self.errors.append('Не удалось прочитать сохранённые названия из '+str(path))
            try:
                self.ensure_profile()
                self.opened=list_chatgpt_chats(9222);self.chrome_available=True
                refs.extend((t.url,t.title) for t in self.opened)
                sidebar=discover_chatgpt_sidebar(9222)
                if sidebar.get('ok'):
                    refs.extend((c['url'],c['title']) for c in sidebar['chats'])
                else:self.errors.append('Боковая панель GPT недоступна; сохранённые ссылки остаются доступны')
            except Exception as exc:self.errors.append(str(exc) if isinstance(exc,ChatUnavailable) else 'Chrome CDP :9222 недоступен: '+type(exc).__name__)
            for url,title in refs:
                try:
                    pin,canonical=chat_link(url)
                    # Explicit owner names win over changing browser page titles.
                    if pin not in self.data['chats']:
                        self.data['chats'][pin]=dict(pin=pin,url=canonical,title=' '.join(str(title).split())[:120] or 'Чат '+pin[:12])
                    else:
                        old=self.data['chats'][pin];name=' '.join(str(title).split())[:120]
                        if not old.get('owner_named') and (old['title']=='ChatGPT' or old['title'].startswith('Чат ')) and name and name!='ChatGPT':
                            old['title']=name
                except ValueError:continue
            if json.dumps(self.data,sort_keys=True)!=before:self._save()
            try:
                for t in (list_cursor_workbenches(9226) if include_cursor else []):
                    client=SyncCdp(t.ws_url)
                    try:raw=client.evaluate(CURSOR_LIST_JS,await_promise=False,timeout=4)
                    finally:client.close()
                    if not isinstance(raw,dict) or not isinstance(raw.get('rows'),list):
                        raise ValueError('Неизвестная разметка списка Cursor')
                    seen=set()
                    for row in raw['rows']:
                        pin=row.get('pin');title=row.get('title')
                        if not isinstance(pin,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',pin) or pin in seen:continue
                        seen.add(pin)
                        cloud=pin.startswith('bc-')
                        status='Облачный чат · не поддержан' if cloud else 'Открыт' if pin in raw.get('active',[]) else 'Читается в фоне' if pin in raw.get('cached',[]) else 'Доступен в Cursor'
                        self.cursor.append(dict(key='cursor-chat:'+t.target_id+':'+pin,pin=pin,target_id=t.target_id,
                            title=str(title or pin)[:120],available=not cloud,status=status))
            except Exception as exc:self.errors.append('Cursor CDP :9226 / список чатов недоступен: '+type(exc).__name__)
            # Only the selected GPT target is probed, not all account conversations.
            selected=self.data['selection'];matches=[t for t in self.opened if chat_link(t.url)[0]==selected.get('gpt_pin')]
            preferred=[t for t in matches if t.target_id==selected.get('gpt_target_id')]
            target=preferred[0] if len(preferred)==1 else matches[0] if len(matches)==1 else None
            if target:
                try:
                    snap=self._probe(target)
                    state='needs_login' if snap.get('auth_required') else 'loading' if not snap.get('ok') or snap.get('streaming') else 'draft' if snap.get('draft') else 'available'
                    if snap.get('ok') and snap.get('pin')!=selected['gpt_pin']:state='error'
                    self.chat_states[target.target_id]=dict(state=state,status={'needs_login':'Требует авторизации','loading':'Загружается','draft':'Есть черновик','available':'Доступен','error':'Ошибка pin'}[state])
                except Exception:self.chat_states[target.target_id]=dict(state='disconnected',status='Отключён')
            self._last_refresh=time.monotonic()
            return self.view()

    @staticmethod
    def _probe(target,*,client=None):
        # Runtime.enable during construction can wait forever on a background
        # renderer. Take the existing renderer-local lease before evaluating.
        own=client is None
        if own:client=SyncCdp(target.ws_url,enable_runtime=False)
        script='(()=>{const snap='+snapshot_js('chatgpt')+''';const login=[...document.querySelectorAll('button,a')].some(e=>e.getClientRects().length&&/^(Log in|Sign in|Войти|Зарегистрироваться|Sign up)$/i.test((e.innerText||'').trim()));const unavailable=[...document.querySelectorAll('[role="alert"],[data-testid="conversation-error"],main h1,main h2,main p')].some(e=>e.getClientRects().length&&!e.closest('[data-message-id],[data-turn-key],[data-markdown-copy-content],[data-chatgpt-selection-message-id]')&&/^(Conversation not found|Unable to load conversation|This conversation (?:is|was) (?:not|unavailable)|Переписка не найдена|Чат недоступен|Не удалось загрузить (?:чат|переписку|разговор))/i.test((e.innerText||'').trim()));const visible=e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';const roots=[...document.querySelectorAll('main')].filter(visible);const busy=roots.length!==1||[...roots[0].querySelectorAll('[data-is-streaming="true"],[aria-busy="true"],[data-testid="stop-button"]')].some(visible)||[...roots[0].querySelectorAll('button')].some(e=>visible(e)&&!e.disabled&&/^(stop|остановить)/i.test(e.getAttribute('aria-label')||''));return {...snap,auth_required:login,unavailable,navigation_idle:snap.ok===true&&!snap.draft&&!busy};})()'''
        try:
            with background_page(client):
                return client.evaluate(script,await_promise=False,timeout=3)
        finally:
            if own:client.close()

    def _service_target(self):
        owned=self.data.get('service_tab') or {}
        if owned.get('browser_ws')!=self._owned_browser_ws:return None
        rows=[r for r in list_targets(9222) if r.get('type')=='page' and r.get('id')==owned.get('target_id')]
        if len(rows)!=1:return None
        row=rows[0]
        return ChatTarget(9222,row['id'],row.get('title',''),row.get('url',''),row['webSocketDebuggerUrl'],'chatgpt')

    @staticmethod
    def _idle_home(target):
        """Only an owned, fully loaded, empty ChatGPT home can recover a failed redirect."""
        if target.url not in ('https://chatgpt.com/','https://chat.openai.com/'):return False
        client=SyncCdp(target.ws_url,enable_runtime=False)
        try:
            with background_page(client):
                return client.evaluate('''(()=>{const visible=e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
                const editors=[...document.querySelectorAll('#prompt-textarea,#mobile-composer-prompt,.ProseMirror[contenteditable="true"][role="textbox"]')].filter(visible);
                const p=editors[0];const busy=[...document.querySelectorAll('[data-testid="stop-button"],button[aria-label]')].some(e=>visible(e)&&!e.disabled&&(/^(stop|остановить)/i.test(e.getAttribute('aria-label')||'')||e.getAttribute('data-testid')==='stop-button'));
                return location.pathname==='/'&&document.readyState==='complete'&&editors.length===1&&!busy&&!(p.matches('textarea,input')?p.value:p.textContent);})()''',await_promise=False,timeout=3) is True
        finally:client.close()

    def open_gpt(self,key,*,seconds=15,auto_start=False):
        with self.lock, self._read_scope():
            return self._open_gpt(key,seconds=seconds,auto_start=auto_start)

    def _open_gpt(self,key,*,seconds,auto_start):
        with self.lock:
            parts=key.split(':') if isinstance(key,str) else []
            if len(parts) not in (2,3) or parts[0]!='gpt' or parts[1] not in self.data['chats']:
                raise ValueError('Выберите сохранённый GPT-чат')
            pin=parts[1];url=self.data['chats'][pin]['url']
            if self.data['chats'][pin].get('picker_hidden') is True:
                raise ValueError('Запись скрыта из выбора чатов: '+self.data['chats'][pin].get('picker_hidden_reason','устаревшая запись'))
            try:self.ensure_profile()
            except ChatUnavailable as exc:
                if not auto_start or exc.state!='disconnected':raise
                if time.monotonic()-self._last_browser_start<30:
                    raise ChatUnavailable('disconnected','Chrome Bridge ещё запускается или недоступен; повтор запуска ограничен')
                self._last_browser_start=time.monotonic()
                previous=self.data.get('service_tab')
                self.data['service_tab']=dict(state='unconfirmed',target_id=None,browser_ws=None);self._save()
                started=start_bridge_chrome(port=9222,profile=BRIDGE_CHROME_PROFILE,url=url,background=True,windowless=True)
                if started.get('error'):raise ChatUnavailable('error',started['error'])
                self.ensure_profile()
                if started.get('background_target'):
                    self.data['service_tab']=dict(state='owned',target_id=started['background_target'],browser_ws=self._owned_browser_ws,
                        navigation=dict(pin=pin,url=url,state='acknowledged'))
                elif started.get('started'):
                    raise ChatUnavailable('error','Запуск Chrome не подтвердил служебный target; повтор запрещён')
                elif started.get('already'):
                    if previous is None:self.data.pop('service_tab',None)
                    else:self.data['service_tab']=previous
                else:raise ChatUnavailable('error','Результат запуска Chrome неизвестен; повтор запрещён')
                self._save()
            owned=self.data.get('service_tab') or {}
            target=self._service_target()
            if target is None:
                if owned.get('state')=='unconfirmed' or any(r.get('state')=='unconfirmed' and not r.get('target_id') for r in self.data['open_receipts'].values()):
                    raise ValueError('Результат предыдущего открытия неизвестен; повтор создания запрещён')
                owned=dict(browser_ws=self._owned_browser_ws,target_id=None,state='unconfirmed')
                self.data['service_tab']=owned;self._save()
                client=SyncCdp(self._owned_browser_ws,enable_runtime=False)
                try:
                    result=client.call('Target.createTarget',dict(url=url,background=True,focus=False),timeout=6)
                    target_id=result.get('targetId')
                    if not isinstance(target_id,str) or not target_id:raise ValueError('CDP не подтвердил служебную вкладку')
                    owned.update(target_id=target_id,state='owned',navigation=dict(pin=pin,url=url,state='acknowledged'));self._save()
                finally:client.close()
            else:
                # No user target is ever adopted from the picker/old selection/receipts.
                # Only an ID recorded from THIS catalog's create response can navigate.
                if owned.get('state')!='owned':raise ValueError('Владение служебной вкладкой не подтверждено')
                pending=owned.get('navigation') or {}
                if pending.get('state')=='unconfirmed':
                    snap=self._read_target(target)
                    if self._idle_home(target):
                        pending.update(state='failed',observed_url=target.url,previous_state='unconfirmed');self._save()
                    elif target.url!=pending.get('url') or not (snap.get('unavailable') or snap.get('ok') and snap.get('pin')==pending.get('pin')):
                        raise ChatUnavailable('error','Предыдущий переход не подтверждён; повтор навигации запрещён')
                    else:pending['state']='observed';self._save()
                if target.url!=url:
                    home=self._idle_home(target)
                    if not home:
                        try:chat_link(target.url)
                        except ValueError:raise ChatUnavailable('error','Служебная вкладка ушла на другой сайт; перенаправление запрещено')
                        before=self._read_target(target)
                        if before.get('draft') or before.get('streaming') and before.get('navigation_idle') is not True:
                            current_pin=chat_link(target.url)[0]
                            current_title=self.data['chats'].get(current_pin,{}).get('title',current_pin)
                            raise ChatUnavailable('error','В служебном чате «'+current_title+'» черновик или незавершённый ответ; переход запрещён')
                        if not before.get('ok') and not before.get('unavailable'):
                            raise ChatUnavailable('error','Текущий служебный чат не подтверждён: '+str(before.get('reason')))
                    owned['navigation']=dict(pin=pin,url=url,state='unconfirmed');self._save()
                    client=self._scope_client(target)
                    with background_page(client):
                        result=client.call('Page.navigate',dict(url=url),timeout=6)
                    if result.get('errorText'):raise ChatUnavailable('error','Переход: '+result['errorText'])
                    owned['navigation']['state']='acknowledged';self._save()
            deadline=time.monotonic()+seconds;last_reason='DOM ещё загружается'
            while time.monotonic()<deadline:
                target=self._service_target()
                if target and target.url==url:
                    try:snap=self._read_target(target)
                    except (TimeoutError,ConnectionError,OSError) as exc:
                        last_reason=type(exc).__name__;time.sleep(.2);continue
                    last_reason=snap.get('reason') or ('черновик' if snap.get('draft') else 'ответ ещё не завершён')
                    if snap.get('auth_required'):raise ChatUnavailable('needs_login','Выбранный GPT-чат требует входа в профиле Bridge')
                    if snap.get('unavailable'):
                        owned.setdefault('navigation',{}).update(state='failed');self._save()
                        raise ChatUnavailable('error','ChatGPT сообщает: переписка недоступна или не найдена ('+pin+')')
                    if snap.get('ok') and snap.get('pin')!=pin:
                        raise ValueError('Вкладка сменила выбранный pin: expected='+pin+'; actual='+str(snap.get('pin')))
                    if snap.get('ok') and not snap.get('streaming') and not snap.get('draft'):
                        owned.setdefault('navigation',{}).update(state='verified',pin=pin,url=url)
                        self.data['selection'].update(gpt_pin=pin,gpt_target_id=target.target_id)
                        self.opened=[t for t in self.opened if t.target_id!=target.target_id]+[target]
                        self.chat_states.pop(target.target_id,None);self.chrome_available=True;self._save()
                        return 'chatgpt:'+target.target_id,pin
                time.sleep(.2)
            if target and target.url!=url:
                owned.setdefault('navigation',{}).update(state='failed',observed_url=target.url);self._save()
                raise ChatUnavailable('error','ChatGPT перенаправил выбранный чат '+pin+' на '+target.url+'; нужный chat ID не подтверждён')
            raise ChatUnavailable('loading','Чат '+pin+' не подтвердил URL/composer/pin: '+str(last_reason)+'. Повторной навигации/создания нет.')

    def choose_cursor(self,key,*,seconds=8):
        with self.lock:
            row=next((c for c in self.cursor if c['key']==key),None)
            if not row or not row['available']:raise ValueError('Выберите поддерживаемый локальный Agent Chat Cursor')
            targets=[t for t in list_cursor_workbenches(9226) if t.target_id==row['target_id']]
            if len(targets)!=1:raise ValueError('Выбранное окно Cursor недоступно')
            client=SyncCdp(targets[0].ws_url)
            try:
                # The explicitly selected native panel may be open alongside others.
                exact=client.evaluate(snapshot_js('cursor',row['pin']),await_promise=False,timeout=3)
                if exact.get('ok') and exact.get('pin')==row['pin']:
                    self._remember_cursor_choice(row)
                    return 'cursor:'+row['target_id'],row['pin']
                raise ValueError('Не удалось безопасно проверить выбранный Cursor-чат: '+str(exact.get('reason') or 'cursor_main_chat_missing')+'; pin='+row['pin']+'. Я не переключаю видимый чат. Откройте этот Agent Chat один раз и оставьте его: после перехода на другой чат я смогу читать его в фоне, пока Cursor держит панель.')
            finally:client.close()

    def _remember_cursor_choice(self,row):
        self.data['selection'].update(cursor_pin=row['pin'],cursor_target_id=row['target_id'],cursor_title=row['title'])
        self._save()
