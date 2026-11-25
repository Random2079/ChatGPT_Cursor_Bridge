"""Saved chat labels. Auto-transfer does not attach to service Chrome."""
from copy import deepcopy
import json
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit

from bridge.adapters.cdp_cursor import CURSOR_RECIPIENTS_JS
from cli_dispatcher.atomic_state import write_state

CURSOR_LIST_JS = r"""(()=>{""" + CURSOR_RECIPIENTS_JS + r"""
 const visible=e=>{if(!e.getClientRects().length)return false;for(let n=e;n;n=n.parentElement){const s=getComputedStyle(n);if(n.hidden||n.hasAttribute('data-keep-alive-hidden')||n.hasAttribute('inert')||n.getAttribute('aria-hidden')==='true'||s.display==='none'||s.visibility==='hidden'||s.opacity==='0')return false;}return true;};
 const side='[data-chat-surface="side"],[data-chat-type="side"],[data-testid="side-chat"],[aria-label="Side Chat"],.side-chat,.sidechat';
 const shells=[...document.querySelectorAll('.agent-panel-conversation-shell[data-glass-agent-id]')].filter(e=>!e.closest(side));
 const active=cursorRecipients().map(owner=>owner.pin);
 const cached=shells.filter(e=>e.closest('[data-keep-alive-hidden]')).map(e=>e.getAttribute('data-glass-agent-id'));
 const rows=[...document.querySelectorAll('[data-sidebar-file-drop-agent-id]')].filter(visible).map(e=>({
   pin:e.getAttribute('data-sidebar-file-drop-agent-id'),title:(e.getAttribute('aria-label')||e.innerText||'').trim().split('\n')[0].slice(0,120)}));
 return {rows,active,cached};})()"""


class ChatUnavailable(ValueError):
    def __init__(self, state, message):
        self.state = state
        super().__init__(message)


def chat_link(value):
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError('Вставьте ссылку https://chatgpt.com/c/ID')
    raw = value.strip()
    if any(ord(c) < 33 or ord(c) == 127 for c in raw):
        raise ValueError('Ссылка содержит управляющие символы/пробелы')
    url = urlsplit(raw)
    if (url.scheme != 'https' or url.netloc not in ('chatgpt.com', 'chat.openai.com')
            or url.query or url.fragment or not re.fullmatch(r'/c/[A-Za-z0-9_-]{1,128}/?', url.path)):
        raise ValueError('Нужна HTTPS-ссылка ChatGPT /c/ID без параметров; share/API/чужие сайты не поддержаны')
    pin = url.path.strip('/').split('/')[1]
    return pin, 'https://chatgpt.com/c/' + pin


_REMOVED = 'Чат GPT для автопередачи выбирается расширением в обычном Chrome.'


class AutoChatCatalog:
    def __init__(self, path: Path, *, sessions_paths=()):
        self.path, self.sessions_paths = path, tuple(sessions_paths)
        self.lock = threading.RLock()
        self.data = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else dict(version=1, chats={}, open_receipts={})
        if (self.data.get('version') != 1 or not isinstance(self.data.get('chats'), dict)
                or not isinstance(self.data.get('open_receipts'), dict)):
            raise ValueError('Повреждён список чатов. Автоматический сброс запрещён.')
        self.data.setdefault('selection', {})
        owned = self.data.get('service_tab')
        if owned is not None and (not isinstance(owned, dict) or owned.get('state') not in ('owned', 'unconfirmed')
                or owned.get('target_id') is not None and not isinstance(owned.get('target_id'), str)):
            raise ValueError('Повреждено владение служебной вкладкой; сброс запрещён')
        if not isinstance(self.data['selection'], dict) or any(not isinstance(v, str) for v in self.data['selection'].values()):
            raise ValueError('Повреждён сохранённый выбор чатов')
        for pin, item in self.data['chats'].items():
            if not isinstance(item, dict) or chat_link(item.get('url'))[0] != pin or not isinstance(item.get('title'), str):
                raise ValueError('Повреждена сохранённая ссылка чата')
        self.opened = []
        self.cursor = []
        self.errors = []
        self.chrome_available = False
        self._owned_browser_ws = None
        self.chat_states = {}

    def _save(self):
        write_state(self.path, json.dumps(self.data, ensure_ascii=False, indent=2))

    def remember(self, url, title=''):
        with self.lock:
            pin, url = chat_link(url)
            if not isinstance(title, str) or len(title) > 200:
                raise ValueError('Название слишком длинное')
            old = self.data['chats'].get(pin, {})
            name = ' '.join(title.split())[:120] or old.get('title') or 'Чат ' + pin[:12]
            self.data['chats'][pin] = dict(old, pin=pin, url=url, title=name, owner_named=bool(title.strip()) or old.get('owner_named', False))
            if self.data['selection'].get('gpt_pin') != pin:
                self.data['selection'].pop('gpt_target_id', None)
            self.data['selection'].update(gpt_pin=pin)
            self._save()
            return pin

    def view(self):
        with self.lock:
            gpt = []
            owned = self.data.get('service_tab') or {}
            for pin, item in self.data['chats'].items():
                if item.get('picker_hidden') is True:
                    continue
                tabs = [t for t in self.opened if chat_link(t.url)[0] == pin]
                tab = next((t for t in tabs if t.target_id == owned.get('target_id') and owned.get('browser_ws') == self._owned_browser_ws), None)
                gpt.append(dict(item, key='gpt:' + pin + (':' + tab.target_id if tab else ''), target_id=tab.target_id if tab else None,
                    status='Сохранён', available=False, state='disconnected'))
                if tab and tab.target_id in self.chat_states:
                    gpt[-1].update(self.chat_states[tab.target_id])
            selection = self.data['selection']
            cursor = deepcopy(self.cursor)
            def restore(choices, pin, target_id):
                matches = [c for c in choices if c['pin'] == pin]
                exact = [c for c in matches if c.get('target_id') == target_id]
                return exact[0]['key'] if len(exact) == 1 else matches[0]['key'] if len(matches) == 1 else ''
            cursor_pin = selection.get('cursor_pin')
            if cursor_pin and not any(c['pin'] == cursor_pin for c in cursor):
                target = selection.get('cursor_target_id', '')
                cursor.append(dict(key='cursor-chat:' + target + ':' + cursor_pin, pin=cursor_pin, target_id=target,
                    title=selection.get('cursor_title') or cursor_pin, status='Сохранён', available=False))
            chosen = dict(gpt_key=restore(gpt, selection.get('gpt_pin'), selection.get('gpt_target_id')),
                        cursor_key=restore(cursor, cursor_pin, selection.get('cursor_target_id')))
            return dict(gpt=gpt, cursor=cursor, selected=chosen, errors=list(self.errors), chrome_available=False)

    def ensure_profile(self):
        raise ValueError(_REMOVED)

    def refresh_auto(self, *, include_cursor=True):
        raise ValueError(_REMOVED)

    def refresh(self, *, include_cursor=True):
        raise ValueError(_REMOVED)

    def open_gpt(self, key, *, seconds=15, auto_start=False, allow_loading_history=False):
        raise ValueError(_REMOVED)

    def recover_missing_service_tab(self, *, consent=False):
        raise ValueError(_REMOVED)

    def choose_cursor(self, key, *, seconds=8):
        raise ValueError(_REMOVED)
