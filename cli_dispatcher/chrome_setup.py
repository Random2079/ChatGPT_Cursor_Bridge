"""First-run ChatGPT setup: create a separate tab, observe a MANUAL first turn.

No submit/input APIs. The marker and exact target are persisted before polling;
restart never sends a message. A different tab or existing personal conversation
cannot complete setup. Bridge's send journal is not opened by this module.
"""
from __future__ import annotations

import json
import re
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlparse

from cli_dispatcher.session_store import default_data_dir


class SetupError(RuntimeError):
    pass


def conversation_id(url: str) -> str | None:
    parsed = urlparse(url)
    if parsed.scheme != 'https' or parsed.hostname != 'chatgpt.com':
        return None
    match = re.fullmatch(r'/c/([a-zA-Z0-9-]+)(?:/)?', parsed.path)
    return match.group(1) if match else None


def create_tab(port: int, url: str, *, minimized: bool = False) -> dict:
    # Fresh target in the background; never activate/navigate a user's tab/window.
    from bridge.cdp.client import SyncCdp, browser_ws_url
    cdp = SyncCdp(browser_ws_url(port), enable_runtime=False)
    try:
        params = {'url': url, 'background': True}
        if minimized:
            params.update(focus=False, newWindow=True, windowState='minimized')
        result = cdp.call('Target.createTarget', params, timeout=8)
    finally:
        cdp.close()
    if not isinstance(result, dict) or not result.get('targetId'):
        raise SetupError('Не удалось получить новое окно. Сообщения не отправлялись.')
    return {'id': result['targetId'], 'url': url}


class ChromeSetup:
    def __init__(self, path: Path | None = None, *, port: int = 9222):
        self.path = path or default_data_dir() / 'chrome_setup.json'
        self.port = int(port)
        self.record: dict = {}
        if self.path.exists():
            try:
                self.record = json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(self.record, dict):
                    raise ValueError('not an object')
            except (ValueError, OSError) as exc:
                raise SetupError('Не удалось прочитать сохранённое подключение. Выберите чат вручную в дополнительных настройках.') from exc

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.json.tmp')
        temp.write_text(json.dumps(self.record, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(self.path)

    @property
    def seed(self) -> str:
        return str(self.record.get('seed') or '')

    def prepare(self) -> str:
        from bridge.cdp.client import list_targets
        if self.record:
            if self.record.get('port') != self.port:
                raise SetupError('Подключение относится к другому браузеру. Выберите нужный чат в дополнительных настройках.')
            if not self.record.get('target_id'):
                raise SetupError('Создание окна не подтвердилось. Сообщения не отправлялись. Откройте «Выбрать существующий чат»; повторной отправки не будет.')
            targets = list_targets(self.port)
            if any(t.get('id') == self.record['target_id'] for t in targets):
                return self.seed
            cid = self.record.get('conversation_id')
            if not cid:
                raise SetupError('Окно подготовки закрыто. Если вы уже отправили текст, выберите этот чат через «Выбрать существующий чат». Не отправляйте текст повторно.')
            target = create_tab(self.port, 'https://chatgpt.com/c/' + cid)
            self.record['target_id'] = target['id']
            self._save()
            return self.seed
        seed = 'Это отдельный тестовый чат Dispatcher. Ответь: подключение готово. Код: ' + uuid.uuid4().hex[:12]
        self.record = {'port': self.port, 'seed': seed, 'state': 'opening'}
        self._save()
        target = create_tab(self.port, 'https://chatgpt.com/')
        self.record.update(target_id=target['id'], state='waiting')
        self._save()
        return seed

    def check(self) -> str | None:
        from bridge.cdp.client import list_targets, SyncCdp
        targets = [t for t in list_targets(self.port) if t.get('id') == self.record.get('target_id')]
        if len(targets) != 1:
            raise SetupError('Окно подключения закрыто. Откройте его снова или выберите созданный чат в дополнительных настройках. Повторять сообщение не нужно.')
        target = targets[0]
        cid = conversation_id(str(target.get('url') or ''))
        if not cid:
            return None  # Login / new-chat screen: never read credentials or act on it.
        expected = self.record.get('conversation_id')
        if expected and cid != expected:
            raise SetupError('В окне открыт другой чат. Вернитесь в тестовый чат; чужой разговор не подключён.')
        cdp = SyncCdp(target['webSocketDebuggerUrl'])
        try:
            # Read only, exact first user turn, not sidebar text or assistant content.
            from bridge.adapters.chatgpt_turns import USER_TURNS_JS
            expression = "(() => ({href: location.href, firstUser: (" + USER_TURNS_JS + ")[0] || ''}))()"
            snapshot = cdp.evaluate(expression, await_promise=False, timeout=5)
        finally:
            cdp.close()
        if not isinstance(snapshot, dict) or conversation_id(snapshot.get('href', '')) != cid:
            return None
        if not str(snapshot.get('firstUser') or '').strip():
            return None  # DOM may still be rendering after navigation.
        if str(snapshot.get('firstUser') or '').strip() != self.seed:
            raise SetupError('Код находится не в новом пустом чате. Диспетчер ничего не отправлял. Чтобы использовать этот разговор, откройте «Выбрать существующий чат», обновите список и явно выберите его. Повторять код не нужно.')
        self.record.update(conversation_id=cid, state='connected')
        self._save()
        return cid
